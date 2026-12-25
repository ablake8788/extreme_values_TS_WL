"""
source.py - "Live system" data source: metadata from ScyllaDB, readings from
InfluxDB. The loaded data is saved like an uploaded file, so everything after
step 1 (columns, parameters, Max time gap, analysis, reports, Reset) is the same.

  GET  /api/source/status                 configured? (no secrets)
  GET  /api/source/sites                  sites for the first dropdown
  GET  /api/source/points?site_id=...     points of a site
  POST /api/source/load                   {site_id, point_id, date_from, date_to} -> same answer as /api/upload

"API" data source: the same step 1, but the data comes as JSON from an API that has put the
metadata (ScyllaDB) and the readings / incidents (InfluxDB) together (services/sources/api_source.py).

  GET  /api/source/api/status             configured? (no address, no token)
  GET  /api/source/api/sites?kind=ts|wl   sites for the dropdown
  POST /api/source/api/load/ts            {site_id ("" = all), date_from, date_to} -> /api/upload answer
  POST /api/source/api/load/wl            the same + step (hour | day | week) -> /api/wl/upload answer

Clients may use the API too (not the Live system), only for the customers the admin gave them on the
Security tab: other sites are not listed, asking for one is refused, and the answer is checked again.
"""
from __future__ import annotations

import threading
import uuid
from datetime import datetime

import pandas as pd
from flask import Blueprint, current_app, jsonify, request

from app.config import Config
from app.services.data_loader import DataLoadError, column_names, read_table
from app.services.sources import (ApiClient, InfluxReadings, ScyllaMetadata, SourceError, build_export_frame, build_frame,
                                  load_api_settings, load_source_settings, write_upload)
from app.security import client_scope, customer_allowed, tabs
from app.services.sources.api_source import KINDS
from app.services.sources.builder import safe_name

source_bp = Blueprint("source", __name__, url_prefix="/api/source")

_stores_lock = threading.Lock()
_stores: dict = {}


def _get_stores():
    """(settings, metadata, readings). Tests put fakes in app.extensions['tal_sources']."""
    injected = current_app.extensions.get("tal_sources")
    if injected:
        return injected["settings"], injected["meta"], injected["readings"]
    s = load_source_settings()
    key = (tuple(s.scylla_hosts), s.scylla_port, s.scylla_keyspace, s.scylla_username,
           s.influx_url, s.influx_org, hash(s.influx_token), hash(s.scylla_password))
    with _stores_lock:
        if _stores.get("key") != key:
            for old in ("meta", "readings"):
                try:
                    _stores[old].close()
                except Exception:
                    pass
            _stores.clear()
            _stores.update(key=key, meta=ScyllaMetadata(s), readings=InfluxReadings(s))
        return s, _stores["meta"], _stores["readings"]


def _err(msg: str, code: int = 400):
    return jsonify({"error": msg}), code


@source_bp.get("/status")
def status():
    s, _, _ = _get_stores()
    return jsonify(s.public_status())


@source_bp.get("/sites")
def sites():
    try:
        _, meta, _ = _get_stores()
        rows = meta.list_sites()
    except SourceError as exc:
        return _err(str(exc), 502)
    return jsonify({"sites": [{"site_id": r["site_id"], "site_name": r.get("site_name") or r["site_id"],
                               "city": r.get("city") or "", "timezone": r.get("timezone") or ""} for r in rows]})


@source_bp.get("/points")
def points():
    site_id = (request.args.get("site_id") or "").strip()
    if not site_id:
        return _err("site_id is required.")
    try:
        _, meta, _ = _get_stores()
        rows = meta.list_points(site_id)
    except SourceError as exc:
        return _err(str(exc), 502)
    return jsonify({"points": [{"point_id": r["point_id"], "point_name": r.get("point_name") or r["point_id"],
                                "equipment": r.get("equipment") or "", "units": r.get("units") or "",
                                "quantity": r.get("quantity") or "", "interval_seconds": r.get("interval_seconds")}
                               for r in rows]})


def _local_range(date_from: str, date_to: str, tz: str):
    """Site-local dates (YYYY-MM-DD, To inclusive) -> UTC [start, stop)."""
    try:
        a = pd.Timestamp(date_from)
        b = pd.Timestamp(date_to)
    except (ValueError, TypeError):
        raise ValueError("Dates must look like 2025-08-01.")
    if len(str(date_to).strip()) <= 10:
        b = b + pd.Timedelta(days=1)          # To date is included
    if b <= a:
        raise ValueError("'To' must be on or after 'From'.")
    a = a.tz_localize(tz, nonexistent="shift_forward", ambiguous="NaT") if a.tzinfo is None else a
    b = b.tz_localize(tz, nonexistent="shift_forward", ambiguous="NaT") if b.tzinfo is None else b
    if pd.isna(a) or pd.isna(b):
        raise ValueError("That time falls in a daylight-saving change - pick another date.")
    return a.tz_convert("UTC").to_pydatetime(), b.tz_convert("UTC").to_pydatetime()


@source_bp.post("/load")
def load():
    data = request.get_json(silent=True) or {}
    site_id = str(data.get("site_id") or "").strip()
    point_id = str(data.get("point_id") or "").strip()
    if not site_id or not point_id:
        return _err("Choose a site and a point.")
    try:
        s, meta, readings = _get_stores()
        site = meta.get_site(site_id)
        point = meta.get_point(site_id, point_id)
        if not site or not point:
            return _err("That site or point is not in the metadata (ScyllaDB).", 404)
        tz = site.get("timezone") or "UTC"
        try:
            start, stop = _local_range(data.get("date_from") or "", data.get("date_to") or "", tz)
        except ValueError as exc:
            return _err(str(exc))
        if (stop - start).days > s.max_days:
            return _err(f"Choose at most {s.max_days} days.")
        rows = readings.read(point, start, stop)
    except SourceError as exc:
        return _err(str(exc), 502)
    if rows.empty:
        return _err(f"No readings for {point.get('point_name') or point_id} between "
                    f"{data.get('date_from')} and {data.get('date_to')}.", 404)

    frame = build_export_frame(site, point, rows)
    token = write_upload(frame, Config.UPLOAD_DIR)
    try:
        df = read_table(str(Config.UPLOAD_DIR / token))
        columns = column_names(df)
    except DataLoadError as exc:
        return _err(str(exc))
    label = f"{site.get('site_name') or site_id} - {point.get('point_name') or point_id}"
    from app.services import history_writer
    history_writer.remember(Config.UPLOAD_DIR / token, type="Live", columns=columns,
                            filename=f"{safe_name(label)} {data.get('date_from')} to {data.get('date_to')} (live).csv",
                            site_id=site_id, site_name=site.get("site_name") or site_id, timezone=tz,
                            point_id=point_id, point_name=point.get("point_name") or point_id,
                            units=point.get("units") or "", equipment=point.get("equipment") or "",
                            quantity=point.get("quantity") or "", date_from=data.get("date_from"),
                            date_to=data.get("date_to"), first=str(rows["time"].iloc[0]),
                            last=str(rows["time"].iloc[-1]))
    return jsonify({
        "token": token,
        "filename": f"{safe_name(label)} {data.get('date_from')} to {data.get('date_to')} (live)",
        "sheets": [],
        "columns": columns,
        "row_count": len(df),
        "source": {"site_id": site_id, "site_name": site.get("site_name") or site_id, "point_id": point_id,
                   "point_name": point.get("point_name") or point_id, "units": point.get("units") or "",
                   "timezone": tz, "first": str(rows["time"].iloc[0]), "last": str(rows["time"].iloc[-1])},
    })


# ------------------------------------------------------------------ API (JSON)
def _kind(value) -> str | None:
    return value if value in KINDS else None


NO_CUSTOMERS = ("No customers are assigned to your account yet, so there are no sites to choose from. "
                "Ask your administrator to add them on the Security tab.")
NOT_AVAILABLE = "The API is not available right now. Please tell your administrator."


def _api_error(exc, scope):
    """Admins see the reason; a client does not get the names of settings and files."""
    text = str(exc)
    if scope is not None and ("[api_source]" in text or "config.local.ini" in text or "api_contract" in text):
        text = NOT_AVAILABLE
    return _err(text, 502)


def _client_sites(api, kind: str, scope) -> list[dict]:
    """The sites this client may use: those whose customer the admin gave them."""
    return [s for s in api.sites(kind) if customer_allowed(scope, s["customer"])]


def _client_load(api, kind: str, scope, site_id: str, date_from: str, date_to: str) -> dict | None:
    """Like ApiClient.load, for a client: site by site, never "every site". None = not their site."""
    sites = _client_sites(api, kind, scope)
    if site_id:
        sites = [s for s in sites if s["site_id"] == site_id]
        if not sites:
            return None
    out = {"metadata": [], "rows": [], "units": {}}
    for s in sites:
        part = api.load(kind, s["site_id"], date_from, date_to)
        # the answer itself must say whose data it is, whatever was asked for
        rows = part["rows"] if part["rows"] and not part["metadata"] else part["metadata"]
        if part["rows"] and not all(customer_allowed(scope, m.get("Customer")) for m in rows):
            raise SourceError("The API sent data without your customer name, so it was not loaded. Please tell your administrator.")
        out["metadata"] += part["metadata"]
        out["rows"] += part["rows"]
        out["units"].update(part["units"])
        if len(out["rows"]) > api.s.max_rows:
            raise SourceError(f"More than {api.s.max_rows:,} rows in this range - choose a shorter date range or one site.")
    return out


@source_bp.get("/api/status")
def api_status():
    st = load_api_settings().public_status()
    if client_scope() is not None and not st["configured"]:
        st.update(missing=[], problem="The API is not set up yet. Please tell your administrator.")
    return jsonify(st)


@source_bp.get("/api/sites")
def api_sites():
    kind = _kind(request.args.get("kind", "ts"))
    if not kind:
        return _err("kind = ts | wl")
    scope = client_scope()
    if scope is not None and ("analysis" if kind == "ts" else "wl_analysis") not in tabs():
        return _err("This part of the app is not available for your account.", 403)
    try:
        api = ApiClient(load_api_settings())
        if scope is None:
            return jsonify({"sites": api.sites(kind)})
        if not scope["customers"]:
            return jsonify({"sites": [], "note": NO_CUSTOMERS})
        return jsonify({"sites": _client_sites(api, kind, scope)})
    except SourceError as exc:
        return _api_error(exc, scope)


def _api_dates(data: dict, max_days: int) -> tuple[str, str]:
    """Site-local dates, both included."""
    try:
        a, b = (pd.Timestamp(datetime.strptime(str(data.get(k) or ""), "%Y-%m-%d")) for k in ("date_from", "date_to"))
    except ValueError:
        raise ValueError("Dates must look like 2026-05-25.")
    if b < a:
        raise ValueError("'To' must be on or after 'From'.")
    if (b - a).days + 1 > max_days:
        raise ValueError(f"Choose at most {max_days} days.")
    return a.strftime("%Y-%m-%d"), b.strftime("%Y-%m-%d")


@source_bp.post("/api/load/<kind>")
def api_load(kind):
    from app.routes.api import upload_payload
    from app.services import water_leak

    if not _kind(kind):
        return _err("kind = ts | wl", 404)
    data = request.get_json(silent=True) or {}
    site_id = str(data.get("site_id") or "").strip()
    step = str(data.get("step") or water_leak.DEFAULT_STEP).strip().lower()
    if kind == "wl" and step not in water_leak.STEPS:
        return _err("Time step = hour, day or week.")
    settings = load_api_settings()
    try:
        date_from, date_to = _api_dates(data, settings.max_days)
    except ValueError as exc:
        return _err(str(exc))
    scope = client_scope()
    if scope is not None and not scope["customers"]:
        return _err(NO_CUSTOMERS, 403)
    try:
        api = ApiClient(settings)
        if scope is None:
            answer = api.load(kind, site_id, date_from, date_to)
        else:
            answer = _client_load(api, kind, scope, site_id, date_from, date_to)
            if answer is None:
                return _err("This site is not available for your account.", 403)
        if not answer["rows"]:
            what = "readings" if kind == "ts" else "leak incidents"
            return _err(f"The API has no {what} between {date_from} and {date_to}.", 404)
        frame = build_frame(kind, answer)
    except SourceError as exc:
        return _api_error(exc, scope)

    names = frame["Site" if kind == "ts" else "Location"].iloc[1 if kind == "ts" else 0:].dropna().unique()
    label = str(names[0]) if len(names) == 1 else f"{len(names)} sites" if len(names) else "API"
    filename = f"{safe_name(label)} (API).csv"
    token = write_upload(frame, Config.UPLOAD_DIR)
    path, info = Config.UPLOAD_DIR / token, None
    if kind == "wl":                            # incidents -> one reading per sensor and step, like the WL upload
        incidents, path = path, Config.UPLOAD_DIR / (uuid.uuid4().hex + ".csv")
        try:
            info = water_leak.convert_file(incidents, path, step)
        except DataLoadError as exc:
            return _err(str(exc))
        finally:
            incidents.unlink(missing_ok=True)
    payload, status = upload_payload(path, filename)
    if status == 200:
        payload["source"] = {"channel": "API", "label": label, "date_from": date_from, "date_to": date_to}
        if info:
            payload["wl"] = info
    return jsonify(payload), status
