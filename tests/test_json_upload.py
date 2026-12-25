"""Upload file with a .json file (services/json_upload.py): the same result as the Excel template."""
import io
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pandas as pd
import pytest

from app import create_app
from app.config import Config
from app.services import json_upload
from app.services.data_loader import read_table
from tests.test_api_source import _same_as_file, ts_file, wl_file
from tools import mock_api_server as mock


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    d = tmp_path_factory.mktemp("tpl")
    ts, wl = ts_file(d / "ts.xlsx"), wl_file(d / "wl.xlsx")
    mock.write_samples(d, ts, wl, full=True)
    return {"ts": ts, "wl": wl, "dir": d}


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(Config, "UPLOAD_DIR", tmp_path / "up")
    monkeypatch.setenv("APP_CONFIG_LOCAL", str(tmp_path / "none.ini"))   # never this PC's own settings
    monkeypatch.setenv("APP_MODE", "local")
    return create_app().test_client()


def _up(c, url, data, name="x.json", **form):
    raw = data if isinstance(data, bytes) else json.dumps(data).encode()
    r = c.post(url, data={"file": (io.BytesIO(raw), name), **form})
    return r.status_code, r.get_json()


def _wl_table(c, files, step="day"):
    with open(files["wl"], "rb") as fh:
        up = c.post("/api/wl/upload", data={"file": (fh, "wl.xlsx"), "step": step}).get_json()
    return read_table(str(Config.UPLOAD_DIR / up["token"]))


def _left_over():
    return [p.name for p in Config.UPLOAD_DIR.iterdir() if "json" in p.suffix and not p.name.endswith(".meta.json")]


# ------------------------------------------------------------------ the API's format
@pytest.mark.parametrize("enc", ["utf-8", "utf-8-sig", "utf-16"])
def test_ts_readings_file(client, files, enc):
    text = (files["dir"] / "ts_readings.json").read_text(encoding="utf-8")
    code, d = _up(client, "/api/upload", text.encode(enc), "ts_readings.json")
    assert code == 200 and d["filename"] == "ts_readings.json" and d["row_count"] == 1200
    _same_as_file(d["token"], files["ts"])
    assert _left_over() == []


@pytest.mark.parametrize("step", ["hour", "day"])
def test_wl_incidents_file(client, files, step):
    code, d = _up(client, "/api/wl/upload", (files["dir"] / "wl_incidents.json").read_bytes(), "wl.json", step=step)
    assert code == 200 and d["wl"]["open_incidents"] == 1 and d["wl"]["step"] == step
    pd.testing.assert_frame_equal(read_table(str(Config.UPLOAD_DIR / d["token"])), _wl_table(client, files, step))
    assert _left_over() == []


def test_wl_utility_checks_and_exports_json(client, files):
    code, d = _up(client, "/api/wl/inspect", (files["dir"] / "wl_incidents.json").read_bytes(), "wl.json")
    assert code == 200 and d["filename"] == "wl.json"
    r = client.get(f"/api/wl/export/{d['token']}?what=readings&format=csv")
    assert r.status_code == 200 and b"Leak minutes" in r.data


# ------------------------------------------------------------------ plain lists of rows
@pytest.mark.parametrize("fmt", ["iso", "epoch"])
def test_template_saved_as_json_by_another_program(client, files, fmt):
    ts = pd.read_excel(files["ts"], skiprows=[1])
    code, d = _up(client, "/api/upload", ts.to_json(orient="records", date_format=fmt).encode())
    assert code == 200, d
    a = read_table(str(Config.UPLOAD_DIR / d["token"]))
    with open(files["ts"], "rb") as fh:
        up = client.post("/api/upload", data={"file": (fh, "ts.xlsx")}).get_json()
    b = read_table(str(Config.UPLOAD_DIR / up["token"]).replace(".csv", ".xlsx")) if up["token"].endswith(".csv") else read_table(str(Config.UPLOAD_DIR / up["token"]))
    assert len(a) == len(b) and (a["DateTime"].values == b["DateTime"].values).all()
    wl = pd.read_excel(files["wl"], skiprows=[1])
    code, d = _up(client, "/api/wl/upload", wl.to_json(orient="records", date_format=fmt).encode())
    assert code == 200, d
    pd.testing.assert_frame_equal(read_table(str(Config.UPLOAD_DIR / d["token"])), _wl_table(client, files))


def test_any_simple_time_series(client):
    rows = [{"DateTime": f"2026-05-25 {h:02d}:00:00", "Temperature": 70 + h % 5} for h in range(24)]
    for data in (rows, {"data": rows}, {"site": "A", "rows": rows}):
        code, d = _up(client, "/api/upload", data, "t.json")
        assert code == 200 and d["row_count"] == 24 and d["columns"] == ["DateTime", "Temperature"]
    r = client.post("/api/analyze", json={"token": d["token"], "timestamp_column": "DateTime", "value_column": "Temperature"})
    assert r.status_code == 200 and len(r.get_json()["rows"]) == 24
    code, d = _up(client, "/api/upload", rows, "T.JSON")
    assert code == 200


# ------------------------------------------------------------------ files that cannot be used
@pytest.mark.parametrize("url,data,text", [
    ("/api/upload", b'[{"a": 1},\n oops]', "not valid JSON (line 2)"),
    ("/api/upload", b"\xff\xfe\x00", "not valid JSON"),
    ("/api/upload", [], "needs a list of rows"), ("/api/upload", [1, 2], "needs a list of rows"),
    ("/api/upload", {"a": [{"x": 1}], "b": [{"x": 1}]}, "needs a list of rows"),
    ("/api/upload", [{"DateTime": "2026-05-25", "v": {"x": 1}}], "'v' in the JSON file holds a list or an object"),
    ("/api/upload", {"incidents": [{"Location": "X"}]}, "WL Analysis tab"),
    ("/api/wl/upload", {"readings": [{"SensorID": "a"}]}, "TS Analysis tab"),
    ("/api/upload", {"readings": [{"SensorID": "a"}], "next_cursor": "20000"}, "one page of a longer"),
    ("/api/upload", {"readings": []}, "at least one row"),
    ("/api/upload", {"readings": [{"SensorID": "a", "Timestamp (UTC)": 1779722069, "T": 1}],
                     "metadata": [{"SensorID": "b", "Site": "X", "Timezone": "UTC"}]}, "no metadata"),
    ("/api/wl/upload", [{"DateTime": "2026-05-25", "v": 1}], "not a water leak incident file"),
])
def test_clear_errors(client, url, data, text):
    code, d = _up(client, url, data)
    assert code == 400 and text in d["error"] and "The API" not in d["error"]
    assert _left_over() == []


def test_too_large(client, monkeypatch):
    monkeypatch.setattr(json_upload, "MAX_JSON_MB", 0)
    code, d = _up(client, "/api/upload", [{"a": 1}])
    assert code == 400 and "larger than" in d["error"]


def test_pages_offer_json(client):
    for url in ("/", "/wl"):
        page = client.get(url).get_data(as_text=True)
        assert '.xlsm,.json"' in page and 'id="apiFile" accept=".json"' in page
