"""WL tabs: water leak incident files -> readings, /api/wl/upload, and the analysis on them."""
import io

import pandas as pd
import pytest

from app import create_app
from app.config import Config
from app.services import water_leak as wl
from app.services.data_loader import DataLoadError

COLUMNS = ["FileName", "Customer", "Address", "Location", "Incident - Description", "Incident - Start",
           "Incident - End", "Status - Sensor Groups", "Status - Sensors"]


def incident_file(path, rows):
    template = ["Test leaks", "Acme", "1 Main St", "Tower", None, "MM/DD/YYYY hh:mm:ss", "MM/DD/YYYY hh:mm:ss",
                "[name] (comma-separated)", "[name: triggered] (comma-separated)"]
    data = [template] + [["Test leaks", "Acme", "1 Main St", "Tower", f"Detected leak event from sensor group {g}",
                          pd.Timestamp(s), pd.Timestamp(e) if e else None, g, sensors] for s, e, g, sensors in rows]
    pd.DataFrame(data, columns=COLUMNS).to_excel(path, index=False)
    return path


ROWS = [
    ("2025-01-01 10:00", "2025-01-01 11:30", "Floor 1", "101-bath: false"),                 # 90 min
    ("2025-01-02 23:00", "2025-01-03 01:00", "Floor 1", "101-bath: false, 102-kitchen: false"),  # over midnight
    ("2025-01-05 08:00", None, "Floor 2", "201-washer: true"),                               # still open
    ("2025-01-06 12:00", "2025-01-06 12:30", "Floor 1", "102-kitchen: false"),
]


def test_parse_sensors():
    assert wl.parse_sensors("a-1: false, b 2: true", "G") == [("a-1", False), ("b 2", True)]
    assert wl.parse_sensors(None, "Floor 3") == [("Floor 3", False)]
    assert wl.parse_sensors("x, y", "G") == [("x", False), ("y", False)]


def test_incidents_to_daily_readings(tmp_path):
    inc, info = wl.read_incidents(incident_file(tmp_path / "leaks.xlsx", ROWS))
    assert info["incidents"] == 4 and info["skipped_rows"] == 1          # the template's format row
    assert info["sensors"] == 3 and info["sensor_groups"] == 2 and info["open_incidents"] == 1
    r = wl.to_readings(inc, "day")
    assert list(r.columns) == ["Customer", "Address", "Site", "Sensor group", "Sensor name", wl.TIME_COLUMN] + wl.VALUE_COLUMNS
    assert r.groupby("Sensor name").size().nunique() == 1                 # every sensor: every day
    bath = r[r["Sensor name"] == "101-bath"].set_index(wl.TIME_COLUMN)
    assert bath.loc[pd.Timestamp("2025-01-01"), "Leak minutes"] == 90
    assert bath.loc[pd.Timestamp("2025-01-02"), "Leak minutes"] == 60     # 23:00-24:00
    assert bath.loc[pd.Timestamp("2025-01-03"), "Leak minutes"] == 60     # 00:00-01:00
    assert bath.loc[pd.Timestamp("2025-01-02"), "Leak incidents"] == 1
    assert bath.loc[pd.Timestamp("2025-01-03"), "Leak incidents"] == 0
    assert bath.loc[pd.Timestamp("2025-01-02"), "Longest leak (min)"] == 120
    assert bath.loc[pd.Timestamp("2025-01-04"), "Leak minutes"] == 0
    washer = r[r["Sensor name"] == "201-washer"]
    assert washer["Open leaks"].sum() == 1 and washer["Leak minutes"].max() <= 1440
    assert r["Leak minutes"].sum() == pytest.approx(inc["minutes"].sum())


def test_weekly_and_too_many_steps(tmp_path):
    inc, _ = wl.read_incidents(incident_file(tmp_path / "leaks.xlsx", ROWS))
    week = wl.to_readings(inc, "week")
    assert (pd.to_datetime(week[wl.TIME_COLUMN]).dt.dayofweek == 0).all()     # weeks start on Monday
    assert week["Leak minutes"].sum() == pytest.approx(inc["minutes"].sum())
    with pytest.raises(DataLoadError):
        wl.to_readings(inc, "month")


def test_not_a_leak_file(tmp_path):
    p = tmp_path / "readings.csv"
    pd.DataFrame({"Timestamp": ["2025-01-01"], "Value": [1]}).to_csv(p, index=False)
    with pytest.raises(DataLoadError):
        wl.read_incidents(p)


def test_upload_analyze_report(tmp_path, monkeypatch):
    monkeypatch.setattr(Config, "UPLOAD_DIR", tmp_path)
    app = create_app()
    c = app.test_client()
    assert c.get("/wl").status_code == 200
    src = incident_file(tmp_path / "src.xlsx", ROWS * 3)
    with open(src, "rb") as f:
        r = c.post("/api/wl/upload", data={"file": (io.BytesIO(f.read()), "leaks.xlsx"), "step": "day"})
    d = r.get_json()
    assert r.status_code == 200, d
    assert d["filename"] == "leaks.xlsx" and d["wl"]["sensors"] == 3
    assert {g["column"] for g in d["groups"]} >= {"Site", "Sensor group", "Sensor name"}
    body = {"token": d["token"], "timestamp_column": "DateTime", "value_column": "Leak minutes",
            "filters": {"Sensor group": "Floor 1", "Sensor name": "101-bath"}}
    a = c.post("/api/analyze", json=body).get_json()
    assert a["summary"]["row_count"] == 6 and len(a["rows"]) == 6
    allsens = c.post("/api/analyze", json=dict(body, filters={"Sensor group": "__all__", "Sensor name": "__all__"})).get_json()
    assert allsens["summary"]["row_count"] == 18
    rep = c.post("/api/report", json=body).get_json()
    assert rep["chart_png_base64"] and "Leak minutes" in rep["markdown"]
    bad = c.post("/api/wl/upload", data={"file": (io.BytesIO(b"a,b\n1,2\n"), "x.csv")})
    assert bad.status_code == 400 and "water leak" in bad.get_json()["error"]


def test_save_all_sensors_stores_the_file_once(tmp_path, monkeypatch):
    """Save to history with All sensors: one run per sensor, the file's bytes stored only once."""
    import json
    import sys
    sys.path.insert(0, str(__import__("pathlib").Path(__file__).parent))
    from history_fakes import FakeDb
    from app.services import history_writer as hw
    from app.services.history_db import HistorySettings
    for k in ("APP_MODE", "APP_PASSWORD", "APP_SECRET_KEY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("APP_CONFIG_LOCAL", str(tmp_path / "none.ini"))
    monkeypatch.setattr(Config, "UPLOAD_DIR", tmp_path)
    fake = FakeDb()
    settings = HistorySettings(enabled=True, server="localhost", background=True, auto_save=False)
    monkeypatch.setattr(hw, "_settings", lambda: settings)
    monkeypatch.setattr(hw, "_connect", fake.connect)
    c = create_app().test_client()
    src = incident_file(tmp_path / "src.xlsx", ROWS)
    with open(src, "rb") as f:
        d = c.post("/api/wl/upload", data={"file": (io.BytesIO(f.read()), "leaks.xlsx")}).get_json()
    body = {"token": d["token"], "timestamp_column": "DateTime", "value_column": "Leak minutes",
            "filters": {"Sensor group": "__all__", "Sensor name": "__all__"}}
    r = c.post("/api/history/save-analysis", json=body)
    hw.wait(30)
    h = r.get_json()["history"]
    assert r.status_code == 200 and len(h["run_ids"]) == 3, h
    files = fake.rows("ta.SourceFile")
    assert len(files) == 3
    assert sum(1 for f in files if f["FileContent"]) == 1
    others = [json.loads(f["HeaderJson"]) for f in files if not f["FileContent"]]
    assert all(o["file_content_in"] == files[0]["SourceFileId"] for o in others)
    assert all(f["FileSizeBytes"] == files[0]["FileSizeBytes"] for f in files)
    assert len(fake.rows("ta.AnalysisResult")) == 3 * 6


def test_constant_series_gives_valid_json_with_na(tmp_path, monkeypatch):
    """Open leaks is 0 every day for a sensor: Max |Z| is NaN - the answers must still be valid
    JSON (null, shown as NA), not 'NaN' that the browser refuses."""
    import json
    monkeypatch.setattr(Config, "UPLOAD_DIR", tmp_path)
    c = create_app().test_client()
    with open(incident_file(tmp_path / "src.xlsx", ROWS), "rb") as f:
        d = c.post("/api/wl/upload", data={"file": (io.BytesIO(f.read()), "leaks.xlsx")}).get_json()
    body = {"token": d["token"], "timestamp_column": "DateTime", "value_column": "Open leaks",
            "filters": {"Sensor name": "101-bath"}}
    for url in ("/api/analyze", "/api/report"):
        r = c.post(url, json=body)
        assert r.status_code == 200
        x = json.loads(r.get_data(as_text=True), parse_constant=lambda name: pytest.fail(f"{url}: {name} in JSON"))
    a = c.post("/api/analyze", json=body).get_json()
    assert a["summary"]["max_abs_zscore"] is None
    assert "| Max Abs Zscore | NA |" in x["markdown"]


def test_history_lists_wl_and_ts_runs_apart(monkeypatch):
    """WL History asks for kind=wl (value Leak minutes ...), TS History for kind=ts (all others)."""
    from app.services import history_reader as hr
    seen = []
    monkeypatch.setattr(hr, "_query", lambda sql, *p: seen.append((sql, p)) or [])
    monkeypatch.setattr(hr, "schema_v12", lambda: True)
    c = create_app().test_client()
    assert c.get("/api/history/filters?kind=wl").status_code == 200
    sql, p = seen[-1]
    assert "ar.ValueColumn IN (?, ?, ?, ?)" in sql and p == hr.WL_VALUE_COLUMNS and "se.SensorExternalId" in sql
    assert c.get("/api/history/runs?period=all&kind=wl&sensor_id=1703-bathroom1-leaksensor").status_code == 200
    sql, p = seen[-1]
    assert "ar.ValueColumn IN (?, ?, ?, ?)" in sql and p[-4:] == hr.WL_VALUE_COLUMNS
    assert "1703-bathroom1-leaksensor" in p and "se.SensorExternalId = ?" in sql
    c.get("/api/history/runs?period=all&kind=ts")
    assert "ar.ValueColumn NOT IN (?, ?, ?, ?)" in seen[-1][0]
    c.get("/api/history/runs?period=all")                          # no kind: every run, as before
    assert "ValueColumn IN" not in seen[-1][0] and "ValueColumn NOT IN" not in seen[-1][0]
    assert tuple(hr.WL_VALUE_COLUMNS) == tuple(wl.VALUE_COLUMNS)
    page = c.get("/wl?view=history").get_data(as_text=True)
    assert 'data-view="history"' in page


def test_costs_water_leak_and_files(tmp_path, monkeypatch):
    """Cost and savings for a WL run: water + incident cost per sensor, ranked repairs, Word / Excel."""
    monkeypatch.setattr(Config, "UPLOAD_DIR", tmp_path)
    c = create_app().test_client()
    with open(incident_file(tmp_path / "src.xlsx", ROWS * 2), "rb") as f:
        d = c.post("/api/wl/upload", data={"file": (io.BytesIO(f.read()), "leaks.xlsx")}).get_json()
    body = {"token": d["token"], "timestamp_column": "DateTime", "value_column": "Leak minutes",
            "filters": {"Sensor group": "__all__", "Sensor name": "__all__"},
            "rates": {"leak_flow_gpm": 1, "water_price_per_kgal": 10, "incident_cost": 100, "repeat_incidents": 2}}
    r = c.post("/api/costs", json=body).get_json()
    assert r["kind"] == "wl", r
    t = r["totals"]
    assert t["incidents"] == 10 and t["gallons"] == pytest.approx(t["leak_minutes"])          # 1 gal/min
    assert t["water_cost"] == pytest.approx(t["gallons"] / 1000 * 10, abs=0.01)
    assert t["incident_cost"] == 1000 and t["total"] == pytest.approx(t["water_cost"] + 1000, abs=0.01)
    recs = r["recommendations"]
    assert recs and recs[0]["priority"] == 1
    assert [x["saving_per_year"] for x in recs] == sorted([x["saving_per_year"] for x in recs], reverse=True)
    assert any("Check now" in x["title"] for x in recs)                                     # the open leak
    files = c.post("/api/costs/files", json=dict(body, format="both")).get_json()
    assert {x["kind"] for x in files["reports"]} == {"docx", "xlsx"} and all(x["size"] > 5000 for x in files["reports"])


def test_costs_time_series():
    import numpy as np
    from app.services import cost_savings as cs
    ts = pd.date_range("2025-01-01", periods=48, freq="h")
    t = pd.DataFrame({"Timestamp": ts, "Value": np.arange(48.0), "ExtremeFlag": [0] * 40 + [1] * 8,
                      "State": ["Normal"] * 40 + ["Persistent"] * 8})
    r = cs.ts_costs(t, "AHU", cs.CostRates(equipment_kw=10, energy_price_kwh=0.2, waste_share=0.5))
    assert r["totals"]["abnormal_hours"] == pytest.approx(8)           # the last reading counts one step
    assert r["totals"]["kwh"] == pytest.approx(40) and r["totals"]["total"] == pytest.approx(8)
    assert r["recommendations"][0]["title"].startswith("Inspect the equipment")


def test_converter_groups_rows_into_incidents(tmp_path):
    """WL Utility: an upstream export with one row per sensor -> one template row per incident."""
    from app.services import file_converter as fc
    src = tmp_path / "up.xlsx"
    pd.DataFrame({"Alarm": [1, 1, 2], "Floor": ["F1", "F1", "F2"], "Device": ["a", "b", "c"], "Wet": ["FALSE", "TRUE", "FALSE"],
                  "Start": ["2025-01-01 10:00:00"] * 2 + ["2025-01-02 08:00:00"],
                  "End": ["2025-01-01 11:00:00"] * 2 + ["2025-01-02 09:00:00"]}).to_excel(src, index=False)
    tpl = "app/static/templates/water_leak_template.xlsx"
    m = {"Location": {"mode": "fixed", "value": "Tower"},
         "Incident - Description": {"mode": "pattern", "text": "Detected leak event from sensor group {Floor}"},
         "Incident - Start": {"mode": "source", "column": "Start"}, "Incident - End": {"mode": "source", "column": "End"},
         "Status - Sensor Groups": {"mode": "source", "column": "Floor"},
         "Status - Sensors": {"mode": "sensor_list", "column": "Device", "triggered_column": "Wet"}, "__group": ["Alarm"]}
    res = fc.convert(src, tpl, m)
    cols = res["columns"]
    assert len(res["rows"]) == 2 and res["grouped"]["result_rows"] == 2
    row = dict(zip(cols, res["rows"][0]))
    assert row["Status - Sensors"] == "a: false, b: true"
    assert row["Incident - Description"] == "Detected leak event from sensor group F1"
    assert res["units"][cols.index("Incident - Start")] == "MM/DD/YYYY hh:mm:ss"      # the template's format row is kept
    out = fc.write_xlsx(res, tmp_path / "out.xlsx", tpl)
    inc, info = wl.read_incidents(out)
    assert info["incidents"] == 2 and info["sensors"] == 3 and info["open_incidents"] == 1


def test_history_costs_for_saved_runs(monkeypatch):
    """TS History / WL History: Cost and savings of a saved run - WL from the run's saved readings file,
    TS from the saved results."""
    import json
    import numpy as np
    from app.services import history_reader as hr
    readings = pd.DataFrame({"Customer": "Acme", "Address": "", "Site": "Tower", "Sensor group": "Floor 1",
                             "Sensor name": ["101-bath"] * 4 + ["102-kitchen"] * 4,
                             "DateTime": list(pd.date_range("2025-01-01", periods=4, freq="D")) * 2,
                             "Leak minutes": [0, 60, 0, 30, 10, 0, 0, 0], "Leak incidents": [0, 1, 0, 1, 1, 0, 0, 0],
                             "Longest leak (min)": [0, 60, 0, 30, 10, 0, 0, 0], "Open leaks": 0})
    csv = readings.to_csv(index=False, date_format="%Y-%m-%d %H:%M:%S").encode()
    info = {"ValueColumn": "Leak minutes", "SiteName": "Tower", "SensorExternalId": "101-bath",
            "SensorCategory": "Floor 1", "FileName": "leaks.xlsx", "FiltersJson": {}, "ChannelName": "Leak minutes"}
    monkeypatch.setattr(hr, "schema_v12", lambda: True)
    monkeypatch.setattr(hr, "run_info", lambda run_id, v12=None: dict(info))

    def q(sql, *p):
        if "sf.FileContent" in sql:
            return [{"SourceFileId": 1, "FileName": "leaks.xlsx", "FileContent": csv, "HeaderJson": "{}"}]
        raise AssertionError(sql)
    monkeypatch.setattr(hr, "_query", q)
    r = hr.cost_analysis(5, rates={"leak_flow_gpm": 1, "water_price_per_kgal": 1000, "incident_cost": 10})
    assert r["kind"] == "wl" and r["totals"]["incidents"] == 2 and r["totals"]["leak_minutes"] == 90   # 101-bath only
    assert r["totals"]["total"] == pytest.approx(90 + 20) and r["history_run_id"] == 5

    ts = pd.date_range("2025-01-01", periods=48, freq="h")
    table = pd.DataFrame({"Timestamp": ts, "Value": np.arange(48.0), "ExtremeFlag": [False] * 40 + [True] * 8,
                          "State": ["Normal"] * 40 + ["Persistent"] * 8})
    monkeypatch.setattr(hr, "run_info", lambda run_id, v12=None: dict(info, ValueColumn="AHU 1", SensorExternalId=None))
    monkeypatch.setattr(hr, "load_table", lambda run_id, start=None, end=None, outside=False: table.copy())
    r = hr.cost_analysis(6, rates={"equipment_kw": 10, "energy_price_kwh": 0.2, "waste_share": 0.5})
    assert r["kind"] == "ts" and r["totals"]["abnormal_hours"] == pytest.approx(8) and r["totals"]["total"] == pytest.approx(8)
    c = create_app().test_client()
    resp = c.post("/api/history/runs/6/costs", json={"format": "both"})
    assert resp.status_code == 200 and {x["kind"] for x in resp.get_json()["reports"]} == {"docx", "xlsx"}


def _big(sensors, days):
    t0 = pd.Timestamp("2025-01-01 08:00")
    return pd.DataFrame([{"Location": "Tower", "Status - Sensor Groups": f"G{i % 40}", "Status - Sensors": f"s{i}: false",
                          "Incident - Start": t0 + pd.Timedelta(days=i % days), "Incident - End": t0 + pd.Timedelta(days=i % days, hours=2)}
                         for i in range(sensors)])


def test_too_many_readings_uses_the_next_longer_step(tmp_path):
    src = tmp_path / "big.csv"
    _big(1796, 565).to_csv(src, index=False)
    info = wl.convert_file(src, tmp_path / "out.csv", "day")          # 1,796 x 565 = 1,014,740 with days
    assert (info["step"], info["step_asked"]) == ("week", "day")
    assert info["readings"] <= wl.MAX_ROWS and info["sensors"] == 1796
    assert info["leak_minutes"] == 1796 * 120                          # no leak time is lost
    assert wl.convert_file(src, tmp_path / "out.csv", "hour")["step"] == "week"
    small = tmp_path / "small.csv"
    _big(20, 30).to_csv(small, index=False)
    assert "step_asked" not in wl.convert_file(small, tmp_path / "out.csv", "day")


def test_too_many_even_with_weeks_says_what_to_do(tmp_path, monkeypatch):
    monkeypatch.setattr(wl, "MAX_ROWS", 100)
    src = tmp_path / "big.csv"
    _big(50, 60).to_csv(src, index=False)
    with pytest.raises(wl.DataLoadError, match="fewer sensors or a shorter period"):
        wl.convert_file(src, tmp_path / "out.csv", "day")


def test_more_than_500_sensors_are_still_analysed_one_by_one(tmp_path):
    from app.services import data_loader as dl
    src, out = tmp_path / "big.csv", tmp_path / "out.csv"
    _big(1796, 565).to_csv(src, index=False)
    wl.convert_file(src, out, "day")
    df = dl.read_table(str(out))
    assert dl.group_columns(df)[-2:] == ["Sensor group", "Sensor name"]
    _, v = dl.extract_series(df, wl.TIME_COLUMN, "Leak minutes", filters={"Sensor group": "G0", "Sensor name": dl.ALL})
    assert len(set(dl.last_series_groups())) == 45                      # 1,796 sensors in 40 groups: never one mixed series


def test_same_sensor_name_in_two_buildings_is_two_sensors(tmp_path):
    src, out = tmp_path / "two.csv", tmp_path / "out.csv"
    pd.DataFrame([{"Location": b, "Status - Sensor Groups": "Floor 1", "Status - Sensors": "101-bath: false",
                   "Incident - Start": "2025-01-01 08:00", "Incident - End": f"2025-01-01 {e}:00"}
                  for b, e in (("Tower A", "09"), ("Tower B", "11"))]).to_csv(src, index=False)
    info = wl.convert_file(src, out, "day")
    r = pd.read_csv(out)
    assert info["sensors"] == 2 and dict(zip(r["Site"], r["Leak minutes"])) == {"Tower A": 60, "Tower B": 180}
