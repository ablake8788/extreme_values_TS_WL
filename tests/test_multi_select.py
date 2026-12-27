"""Multi-select dropdowns: several sites / sensors (step 2), several value columns, History's Site / Sensor."""
import io
from datetime import date

import numpy as np
import pandas as pd

from app.services import data_loader as dl
from tests.test_site_sensor_files import VALUE, stacked  # noqa: F401 - fixture


def _df(n=60):
    return pd.DataFrame({"DateTime": list(pd.date_range("2025-01-01", periods=n, freq="h")) * 3,
                         "Site": ["A"] * n + ["B"] * n + ["C"] * n,
                         "AHU 1 [F]": np.arange(3 * n, dtype=float), "AHU 2 [F]": np.arange(3 * n, dtype=float) + 1000})


def test_filter_values_and_labels():
    assert dl.wanted_values(["A", "B", "A"]) == ["A", "B"] and dl.wanted_values([dl.ALL, "A"]) is None
    assert dl.wanted_values("") is None and dl.wanted_values("A") == ["A"]
    assert dl.normalize_filters({"Site": ["A"], "X": [], "Y": ["A", "B"]}) == {"Site": "A", "X": dl.ALL, "Y": ["A", "B"]}
    assert dl.filter_label({"Site": ["A", "C"], "Z": dl.ALL}) == "Site = A / C"


def test_several_sites_each_analysed_on_its_own():
    df = _df()
    _, v = dl.extract_series(df, None, "AHU 1 [F]", filters={"Site": ["A", "C"]})
    assert len(v) == 120 and sorted(set(dl.last_series_groups())) == ["A", "C"]
    _, v = dl.extract_series(df, None, "AHU 1 [F]", filters={"Site": ["B"]})
    assert len(v) == 60 and dl.last_series_groups() is None                # one ticked = one site, as before


def test_several_value_columns():
    df = _df()
    df.attrs["source_rows"] = np.arange(len(df))           # a file read from disk carries arrays in attrs
    _, v = dl.extract_series(df, None, "AHU 1 [F] + AHU 2 [F]", filters={"Site": "B"})
    assert len(v) == 120 and sorted(set(dl.last_series_groups())) == ["AHU 1 [F]", "AHU 2 [F]"]
    assert v[0] == 60 and v[-1] == 1119
    _, v = dl.extract_series(df, None, "AHU 1 [F] + AHU 2 [F]", filters={"Site": ["A", "B"]})
    assert len(v) == 240 and len(set(dl.last_series_groups())) == 4         # A/B x AHU 1/AHU 2
    assert dl.value_columns(df, "AHU 1 [F]") == ["AHU 1 [F]"] and dl.value_columns(None, ["a", "b"]) == ["a", "b"]
    from app.services.cost_savings import kind_of
    assert kind_of("Leak minutes + Open leaks") == "wl" and kind_of("AHU 1 [F] + AHU 2 [F]") == "ts"


def test_api_several_sites_and_history_one_run_each(stacked, monkeypatch):  # noqa: F811
    from app import create_app
    from app.services import history_writer as hw
    saved = []
    monkeypatch.setattr(hw, "is_enabled", lambda: True)
    monkeypatch.setattr(hw, "save_analysis", lambda path, data, result, *a, **k:
                        saved.append((data["filters"], data["value_column"])) or {"run_id": 70 + len(saved), "status": "saving"})
    c = create_app().test_client()
    with open(stacked, "rb") as f:
        up = c.post("/api/upload", data={"file": (io.BytesIO(f.read()), "stacked.xlsx")}, content_type="multipart/form-data").get_json()
    value = next(col for col in up["columns"] if col.startswith(VALUE))
    base = {"token": up["token"], "value_column": value, "window": 12}
    sites = ["La-Z-Boy Jensen Beach", "La-Z-Boy Pickerington"]
    d = c.post("/api/analyze", json=dict(base, filters={"Site": sites})).get_json()
    assert d["summary"]["row_count"] == 140 and [g["readings"] for g in d["summary"]["groups"]] == [60, 80]
    saved.clear()                                                          # (the analysis' own auto-save)
    h = c.post("/api/history/save-analysis", json=dict(base, filters={"Site": sites})).get_json()["history"]
    assert len(h["run_ids"]) == 2 and [x[0]["Site"] for x in saved] == sites
    one = c.post("/api/history/save-analysis", json=dict(base, filters={"Site": [sites[1]]})).get_json()["history"]
    assert "runs" not in one and saved[-1][0]["Site"] == sites[1]


def test_history_runs_several_sites_and_sensors(monkeypatch):
    from app.services import history_reader as hr
    seen = {}

    def fake(sql, *params):
        seen["sql"], seen["p"] = sql, params
        return []
    monkeypatch.setattr(hr, "_query", fake)
    hr.list_runs(date(2026, 1, 1), date(2026, 2, 1), ["S1", "S2"], sensors=[{"sensor": "AHU 1", "id": "X"}, {"sensor": "AHU 2", "id": ""}])
    assert "si.SiteName IN (?, ?)" in seen["sql"] and "(se.ChannelName = ? AND" in seen["sql"] and " OR se.ChannelName = ?" in seen["sql"]
    assert list(seen["p"][4:9]) == ["S1", "S2", "AHU 1", "X", "AHU 2"]
    hr.list_runs(date(2026, 1, 1), date(2026, 2, 1), "S1", "AHU 1")
    assert "si.SiteName IN (?)" in seen["sql"] and list(seen["p"][4:6]) == ["S1", "AHU 1"]
    hr.list_runs(None, None)
    assert "SiteName IN" not in seen["sql"] and "ChannelName = ?" not in seen["sql"]


def test_save_to_history_refuses_thousands_of_runs(tmp_path, monkeypatch):
    from app.routes import api, history
    n = 501
    p = tmp_path / "many.csv"
    pd.DataFrame({"Site": "A", "Sensor name": [f"s{i}" for i in range(n) for _ in range(2)], "V": 1.0}).to_csv(p, index=False)
    monkeypatch.setattr(api, "_resolve_path", lambda t: p)
    out, status = history._save_sensors({"token": "x", "filters": {"Site": "A", "Sensor name": dl.ALL}, "value_column": "V"})
    assert status == 400 and "Choose a site or a sensor group first" in out["error"]
