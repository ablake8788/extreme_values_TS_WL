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
