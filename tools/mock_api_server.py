"""
mock_api_server.py - a stand-in for the readings API, made from the two template files.
For development and demos only: it follows upstream/api_contract.md, so the "API" choice at
step 1 can be used before the real API exists.

  .venv\\Scripts\\python.exe tools\\mock_api_server.py --ts "7_sensors_....xlsx" --wl "Ladd_....xlsx"

or from a folder of JSON files (ts_readings.json, wl_incidents.json; without them the short
ts_readings.sample.json, wl_incidents.sample.json):

  .venv\\Scripts\\python.exe tools\\mock_api_server.py --json "C:\\...\\data\\JSON"

then in config.local.ini:

  [api_source]
  url = http://127.0.0.1:5400/v1
  token = demo-token

It listens on this computer only. --samples FOLDER writes two short example answers instead,
--export FOLDER the full ones.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import pandas as pd
from flask import Flask, jsonify, request

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.services.sources.api_source import TS_META  # noqa: E402

WL_META = ["Location", "FileName", "Customer", "Address"]


def slug(text) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")


def _records(df: pd.DataFrame) -> list:
    return json.loads(df.to_json(orient="records", double_precision=10))


def _raw(path) -> pd.DataFrame:
    df = pd.read_excel(path, header=0)
    df.columns = [str(c).strip() for c in df.columns]
    return df


def ts_data(path) -> dict:
    """What ScyllaDB (metadata) and InfluxDB (readings) would hold for the TS template."""
    raw = _raw(path)
    units = {c: str(v) for c, v in raw.iloc[0].items() if pd.notna(v) and c not in ("Date", "Time", "Timestamp (UTC)")}
    df = raw.iloc[1:].reset_index(drop=True)
    meta = df[TS_META + ["Timezone"]].drop_duplicates("SensorID").reset_index(drop=True)
    values = [c for c in df.columns if c not in TS_META + ["Date", "Time", "Timezone", "Timestamp (UTC)", "Day/Night"]]
    rows = df[["SensorID", "Timestamp (UTC)", "Day/Night"] + values].copy()
    for c in ["Timestamp (UTC)"] + values:
        rows[c] = pd.to_numeric(rows[c])
    rows["_site"] = df["Site"].map(slug)
    rows["_day"] = pd.to_datetime(df["Date"]).dt.strftime("%Y-%m-%d")
    return {"kind": "ts", "key": "readings", "units": units, "meta": meta, "meta_site": meta["Site"].map(slug), "rows": rows,
            "names": meta.drop_duplicates("Site")[["Site", "Customer"]].values.tolist()}


def wl_data(path) -> dict:
    """The WL template: Location, Customer ... are metadata, the incidents come from InfluxDB."""
    raw = _raw(path)
    df = raw[pd.to_datetime(raw["Incident - Start"], errors="coerce", format="mixed").notna()].reset_index(drop=True)
    meta = df[WL_META].drop_duplicates("Location").reset_index(drop=True)
    rows = df[["Location"] + [c for c in df.columns if c not in WL_META]].copy()
    start = pd.to_datetime(rows["Incident - Start"])
    for c in ("Incident - Start", "Incident - End"):
        rows[c] = pd.to_datetime(rows[c], errors="coerce").dt.strftime("%Y-%m-%dT%H:%M:%S")
    rows["_site"] = df["Location"].map(slug)
    rows["_day"] = start.dt.strftime("%Y-%m-%d")
    return {"kind": "wl", "key": "incidents", "units": {}, "meta": meta, "meta_site": meta["Location"].map(slug), "rows": rows,
            "names": meta[["Location", "Customer"]].values.tolist()}


def json_data(path) -> dict:
    """A saved answer (the format of upstream/api_contract.md) as the data to serve."""
    d = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    ts = "readings" in d
    key, name, join = ("readings", "Site", "SensorID") if ts else ("incidents", "Location", "Location")
    meta, rows = pd.DataFrame(d["metadata"]), pd.DataFrame(d[key])
    by = meta.drop_duplicates(join).set_index(join)
    rows["_site"] = rows[join].map(by[name] if ts else by.index.to_series()).map(slug)
    if ts:
        utc = pd.to_datetime(rows["Timestamp (UTC)"], unit="s", utc=True)
        zone = rows[join].map(by["Timezone"])
        rows["_day"] = ""
        for tz, idx in rows.groupby(zone).groups.items():
            rows.loc[idx, "_day"] = utc.loc[idx].dt.tz_convert(tz).dt.strftime("%Y-%m-%d")
    else:
        rows["_day"] = rows["Incident - Start"].str[:10]
    return {"kind": "ts" if ts else "wl", "key": key, "units": d.get("units") or {}, "meta": meta,
            "meta_site": meta[name].map(slug), "rows": rows,
            "names": meta.drop_duplicates(name)[[name, "Customer"]].values.tolist()}


def json_folder(folder) -> dict:
    """{"ts": data, "wl": data} from the folder's JSON files (the full file before the sample)."""
    out = {}
    for kind, name in (("ts", "ts_readings"), ("wl", "wl_incidents")):
        path = next((p for p in (Path(folder, name + e) for e in (".json", ".sample.json")) if p.is_file()), None)
        if path:
            out[kind] = json_data(path)
            print(f"{path.name}: {len(out[kind]['rows']):,} {out[kind]['key']}, "
                  f"{out[kind]['rows']['_day'].min()} to {out[kind]['rows']['_day'].max()}")
    return out


def answer(d: dict, site: str, first: str, last: str, limit: int, offset: int) -> dict:
    r = d["rows"]
    r = r[(r["_day"] >= first) & (r["_day"] <= last) & ((r["_site"] == site) | (site == ""))]
    page = r.iloc[offset:offset + limit].drop(columns=["_site", "_day"])
    out = {"kind": d["kind"], "metadata": _records(d["meta"][(d["meta_site"] == site) | (site == "")]),
           d["key"]: _records(page), "next_cursor": str(offset + limit) if offset + limit < len(r) else None}
    if d["units"]:
        out["units"] = d["units"]
    return out


def make_server(ts=None, wl=None, token: str = "demo-token", folder=None) -> Flask:
    data = json_folder(folder) if folder else {}
    data.update({k: f(p) for k, f, p in (("ts", ts_data, ts), ("wl", wl_data, wl)) if p})
    if not data:
        raise SystemExit(f"No ts_readings or wl_incidents JSON file in {folder}")
    srv = Flask("mock_api")

    @srv.before_request
    def _token():
        if request.headers.get("Authorization") != f"Bearer {token}":
            return jsonify({"error": "unauthorized"}), 401

    @srv.get("/v1/sites")
    def sites():
        d = data.get(request.args.get("kind", "ts"))
        if not d:
            return jsonify({"sites": []})
        days = d["rows"].groupby("_site")["_day"].agg(["min", "max"]).to_dict("index")
        return jsonify({"sites": [{"site_id": slug(n), "site_name": n, "customer": c,
                                   "data_from": days.get(slug(n), {}).get("min"), "data_to": days.get(slug(n), {}).get("max")}
                                  for n, c in d["names"]]})

    def rows(kind):
        if kind not in data:
            return jsonify({"error": f"no {kind} data"}), 404
        a = request.args
        return jsonify(answer(data[kind], a.get("site_id", ""), a["from"], a["to"], int(a.get("limit", 20000)), int(a.get("cursor", 0))))

    srv.add_url_rule("/v1/readings", "readings", lambda: rows("ts"))
    srv.add_url_rule("/v1/incidents", "incidents", lambda: rows("wl"))
    return srv


def write_samples(folder, ts, wl, full=False) -> None:
    Path(folder).mkdir(parents=True, exist_ok=True)
    for name, d in (("ts_readings", ts_data(ts) if ts else None), ("wl_incidents", wl_data(wl) if wl else None)):
        if d:
            out = answer(d, "", "0000", "9999", len(d["rows"]) if full else 5, 0)
            out["next_cursor"] = None
            Path(folder, name + (".json" if full else ".sample.json")).write_text(
                json.dumps(out, indent=None if full else 2, ensure_ascii=False) + "\n", encoding="utf-8")


def main() -> int:
    p = argparse.ArgumentParser(description="Stand-in readings API made from the template files.")
    p.add_argument("--ts", help="time series template (.xlsx)")
    p.add_argument("--wl", help="water leak template (.xlsx)")
    p.add_argument("--json", help="folder with ts_readings.json / wl_incidents.json (or the .sample.json files)")
    p.add_argument("--port", type=int, default=5400)
    p.add_argument("--token", default="demo-token")
    p.add_argument("--samples", help="write short example answers to this folder and stop")
    p.add_argument("--export", help="write the full answers to this folder and stop")
    a = p.parse_args()
    if not (a.ts or a.wl or a.json):
        p.error("give --json, or --ts and / or --wl")
    if a.samples or a.export:
        write_samples(a.samples or a.export, a.ts, a.wl, full=bool(a.export))
        return 0
    srv = make_server(a.ts, a.wl, a.token, a.json)
    print(f"Stand-in API: http://127.0.0.1:{a.port}/v1   token: {a.token}   (Ctrl+C stops it)")
    srv.run(host="127.0.0.1", port=a.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
