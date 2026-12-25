"""Step 1 "API": JSON (ScyllaDB metadata + InfluxDB readings / incidents) -> the template columns.

A real HTTP server (tools/mock_api_server.py, made from small template files) answers the real
client. TAL_TS_TEMPLATE / TAL_WL_TEMPLATE = full template files: the comparison runs on them too.
"""
import json
import os
import sys
import threading

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import numpy as np
import openpyxl
import pandas as pd
import pytest
from flask import Flask, jsonify, redirect, request
from werkzeug.serving import make_server as http_server

from app import create_app
from app.config import Config
from app.services.data_loader import list_sheets, read_sheet, read_table
from app.services.sources import ApiClient, ApiSettings, SourceError, build_frame
from tools import mock_api_server as mock

TS_HEAD = ["Customer", "Site", "Address", "Network Id", "SensorCategory", "Sensor location", "SensorID", "Date", "Time",
           "Timezone", "Timestamp (UTC)", "Day/Night", "AHU 1 (channel 0)", "Outside Temperature "]
WL_HEAD = ["FileName", "Customer", "Address", "Location", "Incident - Description", "Incident - Start", "Incident - End",
           "Status - Sensor Groups", "Status - Sensors"]


def ts_file(path, n=400):
    """Three sensors on two sites in two time zones, over the end of daylight saving (1 Nov 2026)."""
    wb = openpyxl.Workbook(); ws = wb.active
    ws.append(TS_HEAD)
    ws.append([None] * 7 + ["MM/DD/YYYY", "hh:mm:ss", None, "seconds", None, "Fahrenheit", "Fahrenheit"])
    sensors = [("Beach", "America/New_York", "S-1", "N-1", "Lobby, 1st floor"), ("Beach", "America/New_York", "S-2", None, None),
               ("Plains", "America/Chicago", "S-3", "N-3", None)]
    t0 = int(pd.Timestamp("2026-10-30T15:00:00Z").timestamp())
    for i in range(n):
        for k, (site, tz, sid, net, loc) in enumerate(sensors):
            t = t0 + 900 * i + 7 * k
            local = pd.Timestamp(t, unit="s", tz="UTC").tz_convert(tz).tz_localize(None).to_pydatetime()
            ws.append(["Acme", site, f"{site} Rd 1", net, "AHU1 temperature", loc, sid, local.replace(hour=0, minute=0, second=0),
                       local.time(), tz, t, "Day" if 7 <= local.hour < 19 else "Night",
                       round(72 + k + float(np.sin(i / 9)), 4), 60.5])
    wb.save(path)
    return str(path)


def wl_file(path):
    wb = openpyxl.Workbook(); ws = wb.active
    ws.append(WL_HEAD)
    ws.append([None, "Acme", "Tower Rd 1", "Tower", None, "MM/DD/YYYY hh:mm:ss", "MM/DD/YYYY hh:mm:ss", "[name]", "[name: triggered]"])
    ts = lambda s: pd.Timestamp(s).to_pydatetime()       # noqa: E731
    for a, b, g, s in [("2026-09-01 10:00:00", "2026-09-02 02:30:00", "Floor 1", "101-bath: false, 102-sink: false"),
                       ("2026-09-03 08:15:20", "2026-09-03 09:00:00", "Floor 2", "201-washer: false"),
                       ("2026-09-04 23:00:00", None, "Floor 2", "201-washer: true")]:
        ws.append(["leaks", "Acme", "Tower Rd 1", "Tower", f"Detected leak event from sensor group {g}", ts(a), b and ts(b), g, s])
    wb.save(path)
    return str(path)


class Serve:
    def __init__(self, app):
        self.srv = http_server("127.0.0.1", 0, app, threaded=True)
        self.url = f"http://127.0.0.1:{self.srv.server_port}/v1"

    def __enter__(self):
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *exc):
        self.srv.shutdown()


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    d = tmp_path_factory.mktemp("tpl")
    return ts_file(d / "ts.xlsx"), wl_file(d / "wl.xlsx")


@pytest.fixture
def app_env(monkeypatch, tmp_path):
    monkeypatch.setattr(Config, "UPLOAD_DIR", tmp_path / "up")
    for k in ("SOURCE_API_URL", "SOURCE_API_TOKEN"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("APP_CONFIG_LOCAL", str(tmp_path / "none.ini"))   # never this PC's own settings
    monkeypatch.setenv("APP_MODE", "local")
    return monkeypatch


@pytest.fixture
def client(app_env, files):
    with Serve(mock.make_server(*files, token="tok")) as s:
        app_env.setenv("SOURCE_API_URL", s.url)
        app_env.setenv("SOURCE_API_TOKEN", "tok")
        yield create_app().test_client()


def _load(c, kind, **kw):
    return c.post(f"/api/source/api/load/{kind}", json={"site_id": "", "date_from": "2026-01-01", "date_to": "2026-12-31", **kw})


def _same_as_file(token, xlsx):
    """The loaded data = the uploaded template file: columns, order, times, values, metadata."""
    api = read_table(str(Config.UPLOAD_DIR / token))
    ref = read_sheet(xlsx, list_sheets(xlsx)[0])
    assert list(api.columns) == list(ref.columns) and len(api) == len(ref)
    keys = ["Timestamp (UTC)", "SensorID"]
    a, b = (d.sort_values(keys).reset_index(drop=True) for d in (api, ref))
    assert (a["DateTime"] == b["DateTime"]).all()
    for c in a.columns:
        if c in ("Date", "Time", "DateTime"):
            continue
        if pd.api.types.is_numeric_dtype(b[c]):
            assert np.allclose(a[c], b[c], equal_nan=True), c
        else:
            assert a[c].fillna("").astype(str).tolist() == b[c].fillna("").astype(str).tolist(), c


# ------------------------------------------------------------------ same result as the template files
def test_ts_is_the_same_as_uploading_the_template(client, files):
    d = _load(client, "ts").get_json()
    assert d["row_count"] == 1200 and d["filename"] == "2 sites (API).csv"
    _same_as_file(d["token"], files[0])
    assert {g["column"] for g in d["groups"]} >= {"Site", "SensorID"}


def test_analysis_of_one_sensor_is_the_same(client, files):
    d = _load(client, "ts").get_json()
    with open(files[0], "rb") as fh:
        up = client.post("/api/upload", data={"file": (fh, "ts.xlsx")}).get_json()
    body = {"timestamp_column": "DateTime", "value_column": "AHU 1 (channel 0) [Fahrenheit]", "filters": {"SensorID": "S-3"}}
    a, b = (client.post("/api/analyze", json={**body, "token": x["token"]}).get_json() for x in (d, up))
    assert a["summary"] == b["summary"] and len(a["rows"]) == len(b["rows"]) > 0
    assert [r["Value"] for r in a["rows"]] == [r["Value"] for r in b["rows"]]


@pytest.mark.parametrize("step", ["hour", "day", "week"])
def test_wl_is_the_same_as_uploading_the_template(client, files, step):
    d = _load(client, "wl", step=step).get_json()
    with open(files[1], "rb") as fh:
        up = client.post("/api/wl/upload", data={"file": (fh, "wl.xlsx"), "step": step}).get_json()
    a, b = (read_table(str(Config.UPLOAD_DIR / x["token"])) for x in (d, up))
    pd.testing.assert_frame_equal(a, b)
    assert {**d["wl"], "skipped_rows": 0} == {**up["wl"], "skipped_rows": 0}
    assert d["wl"]["open_incidents"] == 1 and d["filename"] == "Tower (API).csv"


@pytest.mark.skipif(not os.environ.get("TAL_TS_TEMPLATE"), reason="full template files not given")
def test_full_template_files(app_env):
    ts, wl = os.environ["TAL_TS_TEMPLATE"], os.environ["TAL_WL_TEMPLATE"]
    with Serve(mock.make_server(ts, wl, token="tok")) as s:
        app_env.setenv("SOURCE_API_URL", s.url)
        app_env.setenv("SOURCE_API_TOKEN", "tok")
        c = create_app().test_client()
        r = c.post("/api/source/api/load/ts", json={"date_from": "2026-01-01", "date_to": "2026-12-31"}).get_json()
        _same_as_file(r["token"], ts)
        w = c.post("/api/source/api/load/wl", json={"date_from": "2024-06-01", "date_to": "2025-12-31"}).get_json()
        with open(wl, "rb") as fh:
            up = c.post("/api/wl/upload", data={"file": (fh, "wl.xlsx")}).get_json()
        a, b = (read_table(str(Config.UPLOAD_DIR / x["token"])) for x in (w, up))
        pd.testing.assert_frame_equal(a, b)


def test_json_folder_serves_the_same(files, tmp_path):
    mock.write_samples(tmp_path, *files)
    assert {k: len(d["rows"]) for k, d in mock.json_folder(tmp_path).items()} == {"ts": 5, "wl": 3}
    mock.write_samples(tmp_path, *files, full=True)                    # the full file goes before the sample
    a, b = mock.json_folder(tmp_path), {"ts": mock.ts_data(files[0]), "wl": mock.wl_data(files[1])}
    for k in ("ts", "wl"):
        for site in ("", "plains", "tower"):
            args = (site, "2026-09-02", "2026-11-01", 5000, 0)
            assert mock.answer(a[k], *args) == mock.answer(b[k], *args)
        assert a[k]["names"] == b[k]["names"]


# ------------------------------------------------------------------ choices and paging
def test_site_dates_and_pages(client, app_env):
    names = [s["site_name"] for s in client.get("/api/source/api/sites?kind=ts").get_json()["sites"]]
    assert names == ["Beach", "Plains"]
    first = client.get("/api/source/api/sites?kind=ts").get_json()["sites"][0]
    assert (first["data_from"], first["data_to"]) == ("2026-10-30", "2026-11-03")
    assert [s["site_id"] for s in client.get("/api/source/api/sites?kind=wl").get_json()["sites"]] == ["tower"]
    d = _load(client, "ts", site_id="plains", date_from="2026-11-01", date_to="2026-11-01").get_json()
    df = read_table(str(Config.UPLOAD_DIR / d["token"]))
    assert set(df["SensorID"]) == {"S-3"} and len(df) == 100           # 25 hours that day
    assert set(df["DateTime"].dt.strftime("%Y-%m-%d")) == {"2026-11-01"}
    s = ApiSettings(url=os.environ["SOURCE_API_URL"], token="tok", page_size=7, max_pages=1000)
    assert len(ApiClient(s).load("ts", "", "2026-01-01", "2026-12-31")["rows"]) == 1200
    with pytest.raises(SourceError, match="more than 3 pages"):
        ApiClient(ApiSettings(url=s.url, token="tok", page_size=7, max_pages=3)).load("ts", "", "2026-01-01", "2026-12-31")
    with pytest.raises(SourceError, match="More than 1,000 rows"):
        ApiClient(ApiSettings(url=s.url, token="tok", max_rows=1000)).load("ts", "", "2026-01-01", "2026-12-31")


@pytest.mark.parametrize("kind,body,code,text", [
    ("ts", {"date_from": "soon"}, 400, "Dates must"), ("ts", {"date_to": "2025-01-01"}, 400, "on or after"),
    ("ts", {"date_from": "2020-01-01"}, 400, "at most"), ("wl", {"step": "year"}, 400, "Time step"),
    ("ts", {"date_from": "2026-02-01", "date_to": "2026-02-02"}, 404, "no readings"), ("xx", {}, 404, "kind"),
])
def test_load_errors_are_clear(client, kind, body, code, text):
    r = _load(client, kind, **body)
    assert r.status_code == code and text in r.get_json()["error"]


# ------------------------------------------------------------------ JSON that does not follow the contract
TS_OK = {"metadata": [{"SensorID": "a", "Site": "X", "Timezone": "America/New_York"}],
         "rows": [{"SensorID": "a", "Timestamp (UTC)": 1779722069, "T": 70.5}], "units": {}}
WL_OK = {"metadata": [{"Location": "X", "Timezone": "America/Chicago"}], "units": {},
         "rows": [{"Location": "X", "Incident - Start": "2026-09-01T10:00:00Z", "Incident - End": None, "Status - Sensors": "s: true"}]}


def _with(base, where, **kw):
    d = json.loads(json.dumps(base))
    d[where][0].update(kw)
    return d


@pytest.mark.parametrize("kind,data,text", [
    ("ts", _with(TS_OK, "rows", SensorID="b"), "no metadata"),
    ("ts", _with(TS_OK, "metadata", Timezone="Mars/Base"), "Unknown time zone"),
    ("ts", _with(TS_OK, "metadata", Timezone=None), "'Timezone' is missing"),
    ("ts", _with(TS_OK, "rows", **{"Timestamp (UTC)": 1779722069000}), "not milliseconds"),
    ("ts", _with(TS_OK, "rows", **{"Timestamp (UTC)": "2026-05-25 11:14"}), "ending in Z"),
    ("ts", _with(TS_OK, "rows", T="warm"), "holds text"),
    ("ts", _with(TS_OK, "rows", T=None), "no column of numbers"),
    ("ts", {**TS_OK, "metadata": TS_OK["metadata"] + [{"SensorID": "a", "Site": "Y", "Timezone": "UTC"}]}, "two different"),
    ("wl", _with(WL_OK, "metadata", Timezone=None), "needs a Timezone"),
    ("wl", _with(WL_OK, "rows", **{"Incident - Start": "yesterday-ish"}), "not a time"),
    ("wl", _with(WL_OK, "rows", **{"Incident - Start": None}), "no 'Incident - Start'"),
])
def test_wrong_json_is_refused(kind, data, text):
    with pytest.raises(SourceError, match=text):
        build_frame(kind, data)


def test_other_allowed_forms():
    a = build_frame("ts", TS_OK)
    b = build_frame("ts", _with(TS_OK, "rows", **{"Timestamp (UTC)": "2026-05-25T15:14:29Z"}))
    assert a.equals(b) and list(a.iloc[1][["Date", "Time"]]) == ["05/25/2026", "11:14:29"]
    flat = {"metadata": [], "units": {}, "rows": [{**TS_OK["metadata"][0], **TS_OK["rows"][0]}]}      # one flat list
    assert build_frame("ts", flat).iloc[1]["T"] == 70.5
    twice = {**TS_OK, "rows": TS_OK["rows"] * 2}
    assert len(build_frame("ts", twice)) == 2                                                          # units row + 1
    assert build_frame("wl", WL_OK).iloc[0]["Incident - Start"] == "2026-09-01 05:00:00"              # Z -> Chicago


# ------------------------------------------------------------------ the connection
def _stub(answer):
    app = Flask("stub"); app.seen = []

    @app.get("/v1/<path:p>")
    def any_path(p):
        app.seen.append(request.headers.get("Authorization"))
        return answer(len(app.seen))
    return app


@pytest.mark.parametrize("answer,text", [
    (lambda n: ("no", 401), "refused the token"), (lambda n: ("no", 500), r"error \(500\)"),
    (lambda n: "<html>", "not JSON"), (lambda n: jsonify([1]), "JSON object"),
    (lambda n: jsonify({"readings": "x"}), "list of objects"), (lambda n: jsonify({"kind": "wl", "readings": []}), "not 'ts'"),
    (lambda n: jsonify({"readings": [], "next_cursor": "1"}), "repeats the same page"),
    (lambda n: redirect("http://example.com/x"), "redirect"),
])
def test_bad_answers(answer, text):
    with Serve(_stub(answer)) as s, pytest.raises(SourceError, match=text) as e:
        ApiClient(ApiSettings(url=s.url, token="very-secret", retries=0)).load("ts", "", "2026-01-01", "2026-01-02")
    assert "very-secret" not in str(e.value) and s.url not in str(e.value)


def test_days_with_data_are_optional():
    rows = [{"site_id": 1}, {"site_id": 2, "data_from": "2026-05-25T00:00:00Z", "data_to": "soon"}]
    with Serve(_stub(lambda n: jsonify({"sites": rows}))) as s:
        got = ApiClient(ApiSettings(url=s.url, token="t")).sites("ts")
    assert [(r["data_from"], r["data_to"]) for r in got] == [("", ""), ("2026-05-25", "")]


def test_tries_again_and_limits_the_size(monkeypatch):
    monkeypatch.setattr("app.services.sources.api_source.time.sleep", lambda s: None)
    app = _stub(lambda n: ("busy", 503) if n < 3 else jsonify({"sites": []}))
    with Serve(app) as s:
        assert ApiClient(ApiSettings(url=s.url, token="t")).sites("ts") == []
        assert app.seen == ["Bearer t"] * 3
    with Serve(_stub(lambda n: "x" * 1_200_000)) as s, pytest.raises(SourceError, match="larger than 1 MB"):
        ApiClient(ApiSettings(url=s.url, token="t", max_page_mb=1)).sites("ts")
    with pytest.raises(SourceError, match="Could not reach"):
        ApiClient(ApiSettings(url="http://127.0.0.1:9/v1", token="t")).sites("ts")


@pytest.mark.parametrize("url,ok", [("https://api.x.com/v1", True), ("http://api.x.com/v1", False), ("http://127.0.0.1:5400/v1", True),
                                    ("https://u:p@api.x.com", False), ("ftp://x", False), ("api.x.com", False)])
def test_only_safe_addresses(url, ok):
    assert ApiSettings(url=url, token="t").configured is ok
    if url.startswith("http://api"):
        assert ApiSettings(url=url, token="t", allow_http=True).configured


# ------------------------------------------------------------------ page and rights
def test_not_configured_and_no_secrets(app_env):
    c = create_app().test_client()
    st = c.get("/api/source/api/status").get_json()
    assert st["configured"] is False and st["missing"] == ["[api_source] url", "[api_source] token"]
    assert "not configured" in c.get("/api/source/api/sites").get_json()["error"]
    app_env.setenv("SOURCE_API_URL", "https://hidden.example.com/v1")
    app_env.setenv("SOURCE_API_TOKEN", "very-secret")
    text = c.get("/api/source/api/status").get_data(as_text=True)
    assert '"configured":true' in text.replace(" ", "") and "hidden" not in text and "secret" not in text


def test_both_pages_offer_the_api(app_env):
    c = create_app().test_client()
    ts, wl = c.get("/").get_data(as_text=True), c.get("/wl").get_data(as_text=True)
    for page, kind in ((ts, "ts"), (wl, "wl")):
        assert 'value="api"' in page and f'data-kind="{kind}"' in page
    assert 'value="live"' in ts and 'value="live"' not in wl and 'id="apiStep"' in wl


def _server(app_env, **sess):
    app_env.setenv("APP_MODE", "server")
    app_env.setenv("APP_PASSWORD", "Test12345")
    app_env.setenv("APP_SECRET_KEY", "x" * 64)
    c = create_app().test_client()
    if sess:
        with c.session_transaction() as s:
            s.update(tal_auth=True, tal_role="client", tal_user="maria", **sess)
    return c


def two_customers(path):
    """Beach belongs to Acme, Plains to Other Co."""
    wb = openpyxl.load_workbook(path); ws = wb.active
    for r in ws.iter_rows(min_row=3):
        if r[1].value == "Plains":
            r[0].value = "Other Co"
    out = str(path).replace("ts.xlsx", "ts2.xlsx"); wb.save(out)
    return out


@pytest.fixture
def two(app_env, files):
    with Serve(mock.make_server(two_customers(files[0]), files[1], token="tok")) as s:
        app_env.setenv("SOURCE_API_URL", s.url)
        app_env.setenv("SOURCE_API_TOKEN", "tok")
        yield app_env


def test_needs_sign_in_and_live_stays_admin_only(two):
    c = _server(two)
    for path in ("status", "sites"):
        assert c.get(f"/api/source/api/{path}").status_code == 401
    assert c.post("/api/source/api/load/ts", json={}).status_code == 401
    c = _server(two, tal_customers=["Acme"])
    for path in ("status", "sites", "points", ""):
        assert c.get(f"/api/source/{path}").status_code == 403, path
    assert c.post("/api/source/load", json={}).status_code == 403


def test_client_gets_only_their_customers(two):
    c = _server(two, tal_customers=[" acme "])
    assert [s["site_name"] for s in c.get("/api/source/api/sites?kind=ts").get_json()["sites"]] == ["Beach"]
    d = _load(c, "ts").get_json()                                       # "All sites" = all of theirs
    df = read_table(str(Config.UPLOAD_DIR / d["token"]))
    assert set(df["Site"]) == {"Beach"} and set(df["Customer"]) == {"Acme"} and len(df) == 800
    r = _load(c, "ts", site_id="plains")
    assert r.status_code == 403 and "not available" in r.get_json()["error"]
    assert _load(c, "wl").get_json()["wl"]["incidents"] == 3
    both = _load(_server(two, tal_customers=["Acme", "Other Co"]), "ts").get_json()
    assert both["row_count"] == 1200


@pytest.mark.parametrize("customers", [[], None])
def test_client_without_customers_gets_nothing(two, customers):
    c = _server(two, tal_customers=customers)
    d = c.get("/api/source/api/sites?kind=ts").get_json()
    assert d["sites"] == [] and "No customers are assigned" in d["note"]
    assert _load(c, "ts").status_code == 403 and _load(c, "wl", site_id="tower").status_code == 403


def test_client_needs_the_page(two):
    c = _server(two, tal_customers=["Acme"], tal_tabs=["analysis", "api"])
    assert _load(c, "ts").status_code == 200 and _load(c, "wl").status_code == 403
    assert c.get("/api/source/api/sites?kind=wl").status_code == 403
    c = _server(two, tal_customers=["Acme"], tal_tabs=["wl_analysis", "api"])
    assert _load(c, "wl").status_code == 200 and _load(c, "ts").status_code == 403


@pytest.mark.parametrize("customer", ["Other Co", None, ""])
def test_answer_with_other_customers_is_refused(app_env, customer):
    """An API that ignores site_id, or leaves the customer out, does not leak data to a client."""
    row = {**TS_OK["rows"][0]}
    meta = {**TS_OK["metadata"][0], "Customer": customer}
    for body in ({"metadata": [meta], "readings": [row]}, {"readings": [{**meta, **row}]}):
        api = _stub(lambda n: jsonify({"sites": [{"site_id": "1", "customer": "Acme"}], **body}))
        with Serve(api) as s:
            app_env.setenv("SOURCE_API_URL", s.url)
            app_env.setenv("SOURCE_API_TOKEN", "t")
            r = _load(_server(app_env, tal_customers=["Acme"]), "ts")
            assert r.status_code == 502 and "was not loaded" in r.get_json()["error"]


def test_client_page_and_texts(app_env):
    c = _server(app_env, tal_customers=["Acme"])
    page = c.get("/").get_data(as_text=True)
    hidden = page.split("<style>", 1)[1].split("</style>", 1)[0]
    assert ".source-live" in hidden and "#liveSource" in hidden
    assert "#apiSource" not in hidden and ".source-toggle" not in hidden and "#securityPanel" in hidden
    st = c.get("/api/source/api/status").get_json()
    assert st["missing"] == [] and "administrator" in st["problem"]
    with Serve(_stub(lambda n: ("no", 401))) as s:
        app_env.setenv("SOURCE_API_URL", s.url)
        app_env.setenv("SOURCE_API_TOKEN", "t")
        for r in (c.get("/api/source/api/sites"), _load(c, "ts")):
            assert r.status_code == 502 and "config" not in r.get_json()["error"] and "administrator" in r.get_json()["error"]


def test_client_without_the_api_right(two):
    """"API load" not ticked on the Security tab: hidden on the page and refused on the server."""
    c = _server(two, tal_customers=["Acme"], tal_tabs=["analysis", "wl_analysis"])
    for r in (_load(c, "ts"), _load(c, "wl"), c.get("/api/source/api/sites"), c.get("/api/source/api/status")):
        assert r.status_code == 403
    hidden = c.get("/").get_data(as_text=True).split("<style>", 1)[1].split("</style>", 1)[0]
    assert ".source-toggle" in hidden and "#apiSource" in hidden


def test_admin_sees_every_site(two):
    c = _server(two, tal_customers=[])
    with c.session_transaction() as s:
        s["tal_role"] = "admin"
    assert _load(c, "ts").get_json()["row_count"] == 1200
