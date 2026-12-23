"""Alerts + work orders - routes.

    POST /api/modules/alerts              analyze payload + rates + min_severity -> alert list
    POST /api/modules/alerts/workorders   the same + profile (generic|servicenow|maximo) + format (csv|xlsx)
                                          + ids (optional: only these alerts) -> a work-order file (Open / Download / Email)
    POST /api/modules/alerts/notify       the same + channel (teams|webhook) + ids + resend -> sends the alerts not
                                          sent before to the URL in config [alerts]; every user (admin and client)
"""
from __future__ import annotations

from datetime import datetime

from flask import Blueprint, jsonify, request

from app.modules import common
from app.services.cost_savings import CostRates

from . import delivery, engine

bp = Blueprint("mod_alerts", __name__, url_prefix="/api/modules/alerts")


def _build(data: dict):
    loaded = common.load(data)
    rates = CostRates.from_settings(data.get("rates") or {})
    res = engine.build(loaded, rates, data.get("min_severity"))
    ids = data.get("ids")
    picked = [a for a in res["alerts"] if not ids or a["id"] in set(ids)]
    return res, picked, loaded


@bp.post("")
@common.safe
def alerts():
    data = request.get_json(force=True) or {}
    res, _, _ = _build(data)
    res["profiles"] = {k: v[0] for k, v in delivery.PROFILES.items()}
    return jsonify(common.json_safe(res))


@bp.post("/workorders")
@common.safe
def workorders():
    data = request.get_json(force=True) or {}
    profile = str(data.get("profile") or "generic").lower()
    fmt = str(data.get("format") or "xlsx").lower()
    if profile not in delivery.PROFILES or fmt not in ("csv", "xlsx"):
        raise ValueError("profile must be generic, servicenow or maximo; format csv or xlsx.")
    res, picked, loaded = _build(data)
    if not picked:
        raise ValueError("No alerts to put in work orders.")
    header, rows = delivery.rows(picked, profile, engine.settings())
    base = common.base_name(data, loaded, f"work_orders_{profile}")
    if fmt == "csv":
        blob = delivery.csv_bytes(header, rows)
    else:
        blob = common.xlsx_bytes([("Work orders", header, rows)])
    facts = {"report_type": "work_orders", "source_file": loaded.filename, "profile": profile,
             "period_start": loaded.period_start, "period_end": loaded.period_end, "alerts": len(picked)}
    out = common.store_files([(f"{base}.{fmt}", blob)], facts, "Work orders")
    out["count"] = len(picked)
    return jsonify(out)


@bp.post("/notify")
@common.safe
def notify():
    data = request.get_json(force=True) or {}
    channel = str(data.get("channel") or "teams").lower()
    cfg = engine.settings()
    url = cfg["teams_webhook_url"] if channel == "teams" else cfg["webhook_url"] if channel == "webhook" else ""
    if channel not in ("teams", "webhook"):
        raise ValueError("channel must be teams or webhook.")
    if not url:
        key = "teams_webhook_url" if channel == "teams" else "webhook_url"
        raise ValueError(f"No {channel} address set - add [alerts] {key} = ... to config.local.ini.")
    res, picked, loaded = _build(data)
    if not data.get("resend"):
        picked = [a for a in picked if not a.get("sent")]
    if not picked:
        return jsonify({"sent": 0, "message": "Nothing new to send - every alert was sent before (tick Send again to repeat)."})
    title = f"Titanium Analytics: {len(picked)} alert(s) - {loaded.customer or loaded.filename}"
    if channel == "teams":
        payload = delivery.teams_card(picked, title)
    else:
        payload = {"source": "Titanium Analytics", "title": title, "sent_at": datetime.now().isoformat(timespec="seconds"),
                   "file": loaded.filename, "period_start": loaded.period_start, "period_end": loaded.period_end,
                   "alerts": picked}
    delivery.post_json(url, common.json_safe(payload), poster=_poster())
    delivery.mark_sent(picked, channel)
    return jsonify({"sent": len(picked), "message": f"Sent {len(picked)} alert(s) to {'Teams' if channel == 'teams' else 'the webhook'}."})


def _poster():
    """Tests replace this (no network)."""
    return None
