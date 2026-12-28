"""Interactive 3D ridge chart of the Generated report: /api/report answers "ridge" (services/ridge_data.py)."""
import io

import numpy as np
import pandas as pd
import pytest

from app import create_app


@pytest.fixture(scope="module")
def client():
    app = create_app()
    app.config["TESTING"] = True
    return app.test_client()


def _upload(client, df, name):
    r = client.post("/api/upload", data={"file": (io.BytesIO(df.to_csv(index=False).encode()), name)},
                    content_type="multipart/form-data")
    return r.get_json()["token"]


def test_report_has_one_ridge_per_sensor(client):
    ts = pd.date_range("2026-06-01", periods=40 * 96, freq="15min")
    rng = np.random.default_rng(3)
    rows = [pd.DataFrame({"DateTime": ts, "Site": site, "SensorID": sid,
                          "AHU 1 [Fahrenheit]": 72 + 3 * np.sin(np.arange(len(ts)) / 40) + rng.normal(0, 0.3, len(ts)),
                          "Outside Temperature [Fahrenheit]": 80 + rng.normal(0, 2, len(ts))})
            for site, sid in (("A", "ID-AAAA"), ("A", "ID-BBBB"), ("B", "ID-CCCC"))]
    tok = _upload(client, pd.concat(rows, ignore_index=True), "r.csv")
    d = client.post("/api/report", json={"token": tok, "value_column": "AHU 1 [Fahrenheit]", "filters": {}}).get_json()
    r = d["ridge"]
    assert r["bucket"] == "day" and r["units"] == "°F" and len(r["days"]) == 40
    assert [ln["sensor"] for ln in r["lanes"]] == ["ID-AAAA", "ID-BBBB", "ID-CCCC"]
    ln = r["lanes"][0]
    assert len(ln["avg"]) == len(ln["max"]) == len(ln["ext"]) == 40 and ln["min"][0] <= ln["avg"][0] <= ln["max"][0]
    assert r["outside"] and len(r["outside"]) == 40
    assert d["chart_png_base64"]                     # the picture is still there


def test_one_sensor_short_period_is_hourly():
    from app.services.ridge_data import build
    t = pd.DataFrame({"Timestamp": pd.date_range("2026-01-01", periods=3 * 96, freq="15min"),
                      "Value": np.arange(3 * 96.0), "ExtremeFlag": False})
    r = build(t, None, None, "Value")
    assert r["bucket"] == "hour" and len(r["lanes"]) == 1 and len(r["days"]) == 72


def test_many_sensors_are_capped():
    from app.services.ridge_data import MAX_LANES, build
    n = 20
    t = pd.DataFrame({"Timestamp": list(pd.date_range("2026-01-01", periods=30, freq="D")) * n,
                      "Value": np.arange(30.0 * n), "ExtremeFlag": [i % 7 == 0 for i in range(30 * n)]})
    ex = {"SensorID": [f"S{i // 30:02d}" for i in range(30 * n)]}
    r = build(t, ex, None, "Leak minutes")
    assert len(r["lanes"]) == MAX_LANES and "of 20 sensors" in r["note"]
