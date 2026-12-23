"""Alerts + work orders: turn the analysis into a ranked list of things to do, and get them to the people
and systems that fix them.

Sources
  TS   every fault the Fault diagnosis module finds (priority from its severity, cost from its estimate),
       "data stopped" (a sensor's last reading is more than stale_hours before the end of the file) and
       "abnormal now" (3+ occupied hours outside the comfort band in the file's last 24 hours)
  WL   open leak at the end of the file (Critical), a leak longer than long_leak_min in the last
       recent_days (High), repeat leakers (repeat_incidents or more incidents, Medium), silent sensors
       (no readings in the last 3 days while others report, Low)

Every alert gets a stable id (same sensor, rule and start -> same id), so sending twice is caught.

Delivery (routes.py)
  work orders   CSV / Excel in a generic layout or ready to import into ServiceNow or IBM Maximo
  Teams         an Adaptive Card to a Teams Workflows webhook ([alerts] teams_webhook_url)
  webhook       JSON to any URL ([alerts] webhook_url) - e.g. a CMMS, Power Automate, Zapier, Slack
  email         the work-order file through the app's Email dialog ([email] settings)
Settings: config.ini / config.local.ini [alerts].
"""
from __future__ import annotations

import hashlib
import math
from datetime import timedelta

import numpy as np
import pandas as pd

from app.services.cost_savings import CostRates

LEVELS = ["Critical", "High", "Medium", "Low"]
PRIORITY = {"Critical": 1, "High": 2, "Medium": 3, "Low": 4}
RESPOND = {"Critical": timedelta(hours=4), "High": timedelta(days=1), "Medium": timedelta(days=7), "Low": timedelta(days=30)}
FDD_LEVEL = {"High": "High", "Medium": "Medium", "Low": "Low"}


def _r(x, n=2):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return None if not math.isfinite(x) else round(x, n)


def settings() -> dict:
    from app.modules import number, setting
    return {"min_severity": str(setting("alerts", "min_severity", "Low")).title(),
            "stale_hours": number("alerts", "stale_hours", 6),
            "long_leak_min": number("alerts", "long_leak_min", 60),
            "recent_days": number("alerts", "recent_days", 7),
            "teams_webhook_url": str(setting("alerts", "teams_webhook_url", "") or ""),
            "webhook_url": str(setting("alerts", "webhook_url", "") or ""),
            "asset_prefix": str(setting("alerts", "asset_prefix", "") or ""),
            "maximo_site": str(setting("alerts", "maximo_site", "") or "")}


def _id(*parts) -> str:
    return "TA-" + hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()[:10].upper()


def _alert(severity, title, site, sensor, detail, action, rule, start, cost=0.0, sensor_id="", source="", end_ts=None):
    detected = pd.Timestamp(end_ts) if end_ts is not None else pd.Timestamp.now()
    return {"id": _id(rule, site, sensor, str(start)[:10]), "severity": severity, "priority": PRIORITY[severity],
            "title": title, "site": site, "sensor": sensor, "sensor_id": sensor_id, "detail": detail,
            "action": action, "rule": rule, "source": source, "start": str(start)[:16] if start is not None else "",
            "detected": str(detected)[:16], "respond_by": str(detected + RESPOND[severity])[:16],
            "annual_cost": _r(cost, 0) or 0.0}


def ts_alerts(loaded, rates: CostRates, cfg: dict, use_fdd: bool = True) -> list:
    from app.modules import enabled, number
    out = []
    end = max(s.frame["ts"].iloc[-1] for s in loaded.sensors)
    if use_fdd and enabled("fdd"):
        from app.modules.fdd import engine as fdd
        res = fdd.diagnose(loaded, rates)
        for x in res.get("sensors", []):
            for f in x["faults"]:
                out.append(_alert(FDD_LEVEL[f["severity"]], f["title"], x["site"], x["label"],
                                  f["evidence"], "; ".join(f["actions"]), "fdd_" + f["rule"], f.get("first") or x["start"],
                                  f["annual_cost"], x.get("sensor_id", ""), "Fault diagnosis", end))
    low, high = number("fdd", "comfort_low_f", 68.0), number("fdd", "comfort_high_f", 78.0)
    if loaded.units == "C":
        low, high = (low - 32) * 5 / 9, (high - 32) * 5 / 9
    for s in loaded.sensors:
        f = s.frame
        last = f["ts"].iloc[-1]
        gap_h = (end - last).total_seconds() / 3600
        if gap_h >= cfg["stale_hours"]:
            out.append(_alert("High" if gap_h >= 24 else "Medium", "Sensor stopped reporting", s.site, s.label,
                              f"Last reading {str(last)[:16]}, {gap_h:.0f} h before the end of the data ({str(end)[:16]}).",
                              "Check the sensor battery and the gateway connection.", "stale", last,
                              sensor_id=s.sensor_id, source="Data check", end_ts=end))
        recent = f[f["ts"] > last - pd.Timedelta(hours=24)].set_index("ts")
        if len(recent):
            h = recent["value"].resample("1h").mean().dropna()
            if recent["night"].notna().any():
                occ = recent["night"].astype(float).resample("1h").mean().reindex(h.index) < 0.5
            else:
                occ = pd.Series((h.index.dayofweek < 5) & (h.index.hour >= 7) & (h.index.hour < 18), index=h.index)
            bad = h[occ & ((h > high + (5 / 9 if loaded.units == "C" else 1)) | (h < low - (5 / 9 if loaded.units == "C" else 1)))]
            if len(bad) >= 3:
                hot = float(bad.mean()) > high
                cost = len(bad) * 365 * rates.equipment_kw * rates.energy_price_kwh * rates.waste_share
                out.append(_alert("High", "Too warm now" if hot else "Too cold now", s.site, s.label,
                                  f"{len(bad)} occupied hours in the last 24 h outside the comfort band "
                                  f"(mean {float(bad.mean()):.1f}°{loaded.units or ''}).",
                                  "Check the unit is running and holding its setpoint today.", "now_" + ("hot" if hot else "cold"),
                                  bad.index[0], cost, s.sensor_id, "Live check", end))
    return out


def wl_alerts(loaded, rates: CostRates, cfg: dict) -> list:
    df = loaded.raw
    if df is None or df.empty:
        return []
    from app.modules.common import _col
    site_c, group_c, name_c = _col(df, "Site"), _col(df, "Sensor group", "SensorGroup"), _col(df, "Sensor name", "SensorName")
    keys = [c for c in (site_c, group_c, name_c) if c]
    d = df.assign(**{c: pd.to_numeric(df[c], errors="coerce").fillna(0) for c in
                     ("Leak minutes", "Leak incidents", "Longest leak (min)", "Open leaks") if c in df.columns})
    end = d["__ts"].max()
    recent_from = end - pd.Timedelta(days=cfg["recent_days"])
    out = []
    per_min = rates.leak_flow_gpm / 1000 * rates.water_price_per_kgal
    for k, g in d.groupby(keys, dropna=False, sort=False) if keys else [((), d)]:
        k = k if isinstance(k, tuple) else (k,)
        vals = dict(zip(keys, k))
        site = str(vals.get(site_c, "") or "")
        label = " · ".join(str(v) for v in (vals.get(site_c), vals.get(group_c), vals.get(name_c)) if v not in (None, "")) or "Sensor"
        g = g.sort_values("__ts")
        last = g.iloc[-1]
        if "Open leaks" in g and last.get("Open leaks", 0) > 0:
            out.append(_alert("Critical", "Leak still open", site, label,
                              f"The sensor reported an open leak on {str(last['__ts'])[:10]} (last day of the data).",
                              "Send someone now: find the source, shut off the supply, dry the area.", "wl_open",
                              last["__ts"], rates.incident_cost, source="Water leak", end_ts=end))
        rec = g[g["__ts"] >= recent_from]
        if "Longest leak (min)" in g and len(rec) and rec["Longest leak (min)"].max() >= cfg["long_leak_min"]:
            i = rec["Longest leak (min)"].idxmax()
            mins = float(rec.loc[i, "Longest leak (min)"])
            out.append(_alert("High", "Long leak in the last days", site, label,
                              f"A leak of {mins:,.0f} min ({mins / 60:.1f} h) on {str(rec.loc[i, '__ts'])[:10]}.",
                              "Inspect the fixture and the area under it for damage; repair the source.", "wl_long",
                              rec.loc[i, "__ts"], mins * per_min * 365 / max(cfg["recent_days"], 1), source="Water leak", end_ts=end))
        if "Leak incidents" in g:
            n = float(g["Leak incidents"].sum())
            if n >= rates.repeat_incidents:
                days = max((g["__ts"].max() - g["__ts"].min()).days, 1)
                cost = (n * rates.incident_cost + float(g.get("Leak minutes", pd.Series([0])).sum()) * per_min) * 365 / days
                out.append(_alert("Medium", "Repeat leaker", site, label,
                                  f"{n:.0f} leak incidents in {days} days.",
                                  "Repair or replace the fixture (valve, supply line, seal) instead of drying it again.",
                                  "wl_repeat", g["__ts"].min(), cost, source="Water leak", end_ts=end))
        if (end - last["__ts"]) > pd.Timedelta(days=3):
            out.append(_alert("Low", "Leak sensor silent", site, label,
                              f"No readings since {str(last['__ts'])[:10]} while other sensors report until {str(end)[:10]}.",
                              "Check the sensor battery and that it is still in place.", "wl_silent", last["__ts"],
                              source="Data check", end_ts=end))
    return out


def build(loaded, rates: CostRates | None = None, min_severity: str | None = None) -> dict:
    rates = rates or CostRates.from_settings()
    cfg = settings()
    alerts = wl_alerts(loaded, rates, cfg) if loaded.kind == "wl" else ts_alerts(loaded, rates, cfg)
    lvl = (min_severity or cfg["min_severity"]).title()
    lvl = lvl if lvl in PRIORITY else "Low"
    alerts = [a for a in alerts if a["priority"] <= PRIORITY[lvl]]
    seen, uniq = set(), []
    for a in sorted(alerts, key=lambda a: (a["priority"], -(a["annual_cost"] or 0))):
        if a["id"] not in seen:
            seen.add(a["id"])
            uniq.append(a)
    from . import delivery
    sent = delivery.sent_ids()
    for a in uniq:
        a["sent"] = a["id"] in sent
    return {"available": True, "kind": loaded.kind, "source_file": loaded.filename,
            "period_start": loaded.period_start, "period_end": loaded.period_end, "min_severity": lvl,
            "alerts": uniq, "counts": {k: sum(a["severity"] == k for a in uniq) for k in LEVELS},
            "annual_cost": _r(sum(a["annual_cost"] or 0 for a in uniq), 0),
            "channels": {"teams": bool(cfg["teams_webhook_url"]), "webhook": bool(cfg["webhook_url"])}}
