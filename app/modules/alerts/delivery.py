"""Alert delivery: work-order files (generic / ServiceNow / Maximo), Teams card, JSON webhook, sent log."""
from __future__ import annotations

import csv
import io
import json
import threading
from datetime import datetime
from pathlib import Path

PROFILES = {
    "generic": ("Generic (any maintenance system)",
                ["WorkOrderID", "Title", "Description", "Priority", "Severity", "Site", "Asset", "AssetID", "Category",
                 "Source", "Detected", "RespondBy", "EstimatedCostPerYear", "RecommendedAction"]),
    "servicenow": ("ServiceNow (incident / work order import)",
                   ["correlation_id", "short_description", "description", "priority", "impact", "urgency", "location",
                    "cmdb_ci", "category", "subcategory", "opened_at", "due_date", "work_notes"]),
    "maximo": ("IBM Maximo (MXWO work order import)",
               ["WONUM", "DESCRIPTION", "DESCRIPTION_LONGDESCRIPTION", "WOPRIORITY", "WORKTYPE", "SITEID", "LOCATION",
                "ASSETNUM", "STATUS", "REPORTDATE", "TARGSTARTDATE", "TARGCOMPDATE", "ESTLABCOST", "EXTERNALREFID"]),
}
_LOCK = threading.Lock()


def _log_path() -> Path:
    from app.config import PROJECT_ROOT
    p = PROJECT_ROOT / "logs"
    p.mkdir(parents=True, exist_ok=True)
    return p / "alerts_sent.jsonl"


def sent_ids() -> set:
    p = _log_path()
    out = set()
    try:
        with _LOCK, open(p, encoding="utf-8") as f:
            for line in f:
                try:
                    out.add(json.loads(line)["id"])
                except (ValueError, KeyError):
                    continue
    except OSError:
        pass
    return out


def mark_sent(alerts: list, channel: str) -> None:
    now = datetime.now().isoformat(timespec="seconds")
    with _LOCK, open(_log_path(), "a", encoding="utf-8") as f:
        for a in alerts:
            f.write(json.dumps({"id": a["id"], "channel": channel, "at": now, "title": a["title"], "sensor": a["sensor"]}) + "\n")


def _asset(a: dict, prefix: str) -> str:
    sid = a.get("sensor_id") or ""
    return f"{prefix}{sid[:20]}" if sid else ""


def rows(alerts: list, profile: str, cfg: dict) -> tuple[list, list]:
    header = PROFILES[profile][1]
    out = []
    for a in alerts:
        desc = f"{a['detail']}\nRecommended action: {a['action']}\nSensor: {a['sensor']}\nSource: Titanium Analytics ({a['source']})"
        if profile == "generic":
            out.append([a["id"], a["title"], desc, a["priority"], a["severity"], a["site"], a["sensor"],
                        _asset(a, cfg["asset_prefix"]), a["rule"], a["source"], a["detected"], a["respond_by"],
                        a["annual_cost"], a["action"]])
        elif profile == "servicenow":
            impact = {1: 1, 2: 2, 3: 2, 4: 3}[a["priority"]]
            urgency = {1: 1, 2: 1, 3: 2, 4: 3}[a["priority"]]
            out.append([a["id"], f"{a['title']} - {a['sensor']}"[:160], desc, a["priority"], impact, urgency, a["site"],
                        _asset(a, cfg["asset_prefix"]) or a["sensor"][:100], "Facilities", a["rule"], a["detected"],
                        a["respond_by"], f"Estimated cost if not fixed: ${a['annual_cost']:,.0f} a year"])
        else:   # maximo
            out.append(["", f"{a['title']} - {a['sensor']}"[:100], desc, a["priority"], "CM", cfg["maximo_site"],
                        a["site"][:30], _asset(a, cfg["asset_prefix"]), "WAPPR", a["detected"], a["detected"],
                        a["respond_by"], a["annual_cost"], a["id"]])
    return header, out


def csv_bytes(header: list, data: list) -> bytes:
    b = io.StringIO()
    w = csv.writer(b)
    w.writerow(header)
    w.writerows(data)
    return ("\ufeff" + b.getvalue()).encode("utf-8")     # BOM: Excel opens it as UTF-8


def teams_card(alerts: list, title: str) -> dict:
    colour = {"Critical": "Attention", "High": "Warning", "Medium": "Accent", "Low": "Default"}
    body = [{"type": "TextBlock", "size": "Large", "weight": "Bolder", "text": title, "wrap": True}]
    for a in alerts[:25]:
        body.append({"type": "Container", "separator": True, "items": [
            {"type": "TextBlock", "weight": "Bolder", "color": colour[a["severity"]], "wrap": True,
             "text": f"{a['severity']}: {a['title']}"},
            {"type": "TextBlock", "wrap": True, "isSubtle": True, "spacing": "None", "text": a["sensor"]},
            {"type": "TextBlock", "wrap": True, "text": a["detail"]},
            {"type": "FactSet", "facts": [{"title": "Action", "value": a["action"]},
                                          {"title": "Respond by", "value": a["respond_by"]},
                                          {"title": "Cost / year", "value": f"${a['annual_cost']:,.0f}"},
                                          {"title": "ID", "value": a["id"]}]}]})
    if len(alerts) > 25:
        body.append({"type": "TextBlock", "text": f"... and {len(alerts) - 25} more (see the work-order file).", "wrap": True})
    return {"type": "message", "attachments": [{"contentType": "application/vnd.microsoft.card.adaptive", "content": {
        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json", "type": "AdaptiveCard", "version": "1.4",
        "body": body}}]}


def post_json(url: str, payload: dict, timeout: float = 20.0, poster=None) -> int:
    """POST JSON; returns the HTTP status. poster(url, json, timeout) can be given for tests."""
    if poster is not None:
        return int(poster(url, payload, timeout))
    import requests
    r = requests.post(url, json=payload, timeout=timeout)
    if r.status_code >= 400:
        raise RuntimeError(f"The receiver answered HTTP {r.status_code}.")
    return r.status_code
