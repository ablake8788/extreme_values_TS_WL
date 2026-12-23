"""Water-risk record: a leak-risk score per building and an auditable record of monitoring, incidents and
response - the evidence insurers and brokers ask for when they price escape-of-water risk.

From a water leak file (one row per sensor and day: Leak minutes, Leak incidents, Longest leak (min),
Open leaks), per building (Site):

  Monitoring   sensors, sensor groups (floors), days covered, coverage = sensor-days with readings /
               (sensors x days), open leaks on the last day
  Incidents    incidents, leak minutes -> gallons released (x leak flow) and water cost, longest leak,
               incidents per 100 sensors a year, share resolved within the response target
  Repeat       sensors with repeat_incidents ([costs]) or more incidents

Risk score 0-100 (higher = more risk), weights in brackets, each part 0-100:
  frequency (30)   incidents per 100 sensors a year; 100 at freq_high
  severity (25)    longest leak; 100 at 24 h or more
  repeat (20)      share of sensors that are repeat leakers; 100 at 10%
  response (15)    share of incident days NOT resolved within response_target_min; 100 at 50%
  monitoring (10)  missing coverage (100 at 20% missing); 100 with an open leak on the last day
Grade: A < 20, B < 40, C < 60, D < 80, E.

Estimated loss avoided: incidents resolved within the target x claim_share (share that would become
an insurance claim without early detection) x avg_claim_cost. An estimate, clearly marked as such.

Integrity: SHA-256 of the source file and of the incident log, so the record can be checked later.
Settings: config.ini [wl_risk].
"""
from __future__ import annotations

import hashlib
import math
from datetime import datetime

import numpy as np
import pandas as pd

from app.services.cost_savings import CostRates

WEIGHTS = {"frequency": 30, "severity": 25, "repeat": 20, "response": 15, "monitoring": 10}
METHOD_VERSION = "WRR-1.0"


def _r(x, n=2):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return None if not math.isfinite(x) else round(x, n)


def settings() -> dict:
    from app.modules import number
    return {"avg_claim_cost": number("wl_risk", "avg_claim_cost", 14000),
            "claim_share": number("wl_risk", "claim_share", 0.05),
            "response_target_min": number("wl_risk", "response_target_min", 60),
            "freq_high": number("wl_risk", "freq_high", 50)}


def grade(score: float) -> str:
    return "A" if score < 20 else "B" if score < 40 else "C" if score < 60 else "D" if score < 80 else "E"


def _clamp(x: float) -> float:
    return float(max(0.0, min(100.0, x)))


def _frame(loaded) -> pd.DataFrame:
    from app.modules.common import _col
    df = loaded.raw
    if df is None or df.empty:
        raise ValueError("No water leak readings for the chosen filters.")
    site_c = _col(df, "Site", "SiteName")
    group_c = _col(df, "Sensor group", "SensorGroup")
    name_c = _col(df, "Sensor name", "SensorName")
    addr_c = _col(df, "Address")
    d = pd.DataFrame({"ts": pd.to_datetime(df["__ts"]).values,
                      "building": (df[site_c].astype(str) if site_c else pd.Series("Building", index=df.index)).values,
                      "group": (df[group_c].astype(str) if group_c else pd.Series("", index=df.index)).values,
                      "sensor": (df[name_c].astype(str) if name_c else pd.Series("sensor", index=df.index)).values,
                      "address": (df[addr_c].astype(str) if addr_c else pd.Series("", index=df.index)).values})
    for c, k in (("Leak minutes", "minutes"), ("Leak incidents", "incidents"), ("Longest leak (min)", "longest"),
                 ("Open leaks", "open")):
        d[k] = pd.to_numeric(df[c], errors="coerce").fillna(0).values if c in df.columns else 0.0
    d["day"] = d["ts"].dt.normalize()
    # how long the leak lasted that day: the longest leak, or - for a leak still running from the day
    # before (minutes but no new incident) - the minutes of the day
    d["duration"] = np.maximum(d["longest"], d["minutes"] / np.maximum(d["incidents"], 1))
    return d


def assess(loaded, rates: CostRates | None = None) -> dict:
    if loaded.kind != "wl":
        return {"available": False, "reason": "The water-risk record is for water leak (WL) files."}
    rates = rates or CostRates.from_settings()
    cfg = settings()
    d = _frame(loaded)
    end = d["day"].max()
    buildings = []
    log_rows = []
    for b, g in d.groupby("building", sort=True):
        days = max(int((g["day"].max() - g["day"].min()).days) + 1, 1)
        sensors = g["sensor"].nunique()
        coverage = g.groupby("sensor")["day"].nunique().sum() / max(sensors * days, 1)
        inc = g[(g["incidents"] > 0) | (g["minutes"] > 0)]
        n_inc = float(g["incidents"].sum())
        minutes = float(g["minutes"].sum())
        gallons = minutes * rates.leak_flow_gpm
        longest = float(g["longest"].max()) if len(g) else 0.0
        target = cfg["response_target_min"]
        within = float((inc["duration"] <= target).mean()) if len(inc) else 1.0
        per_sensor = g.groupby("sensor")["incidents"].sum()
        repeat = per_sensor[per_sensor >= rates.repeat_incidents]
        last = g[g["day"] == g["day"].max()]
        open_now = int((last["open"] > 0).sum())
        year = 365.0 / days
        freq = n_inc / max(sensors, 1) * 100 * year
        parts = {
            "frequency": _clamp(100 * freq / max(cfg["freq_high"], 1e-9)),
            "severity": _clamp(100 * longest / (24 * 60)),
            "repeat": _clamp(100 * (len(repeat) / max(sensors, 1)) / 0.10),
            "response": _clamp(100 * (1 - within) / 0.5),
            "monitoring": 100.0 if open_now else _clamp(100 * (1 - coverage) / 0.2),
        }
        score = sum(parts[k] * w for k, w in WEIGHTS.items()) / sum(WEIGHTS.values())
        caught = float(inc.loc[inc["duration"] <= target, "incidents"].sum())
        avoided = caught * cfg["claim_share"] * cfg["avg_claim_cost"]
        buildings.append({
            "building": b, "address": next((a for a in g["address"].unique() if a and a != "nan"), ""),
            "sensors": int(sensors), "groups": int(g["group"].nunique()), "days": days,
            "first_day": str(g["day"].min())[:10], "last_day": str(g["day"].max())[:10],
            "coverage_pct": _r(100 * coverage, 1), "incidents": int(n_inc), "incident_days": int(len(inc)),
            "leak_minutes": _r(minutes, 0), "gallons": _r(gallons, 0),
            "water_cost": _r(gallons / 1000 * rates.water_price_per_kgal, 0),
            "incident_cost": _r(n_inc * rates.incident_cost, 0),
            "longest_leak_min": _r(longest, 0), "incidents_per_100_sensors_year": _r(freq, 1),
            "resolved_within_target_pct": _r(100 * within, 1), "repeat_leakers": int(len(repeat)),
            "open_leaks_now": open_now,
            "score": _r(score, 1), "grade": grade(score), "parts": {k: _r(v, 1) for k, v in parts.items()},
            "claims_avoided_est": _r(caught * cfg["claim_share"], 2), "loss_avoided_est": _r(avoided, 0),
            "repeat_list": [{"sensor": s, "group": str(g.loc[g["sensor"] == s, "group"].iloc[0]), "incidents": int(v)}
                            for s, v in repeat.sort_values(ascending=False).items()],
        })
        for _, r in inc.sort_values("ts").iterrows():
            log_rows.append([str(r["day"])[:10], b, r["group"], r["sensor"], int(r["incidents"]), _r(r["minutes"], 1),
                             _r(r["longest"], 1), "yes" if r["duration"] <= target else "no", "yes" if r["open"] > 0 else "no"])
    log_header = ["Date", "Building", "Sensor group", "Sensor", "Incidents", "Leak minutes", "Longest leak (min)",
                  f"Resolved within {cfg['response_target_min']:g} min", "Open"]
    log_hash = hashlib.sha256("\n".join("|".join(str(v) for v in r) for r in log_rows).encode()).hexdigest()
    buildings.sort(key=lambda x: -x["score"])
    tot_sensors = sum(x["sensors"] for x in buildings)
    portfolio = (sum(x["score"] * x["sensors"] for x in buildings) / tot_sensors) if tot_sensors else 0.0
    return {
        "available": True, "source_file": loaded.filename, "customer": loaded.customer,
        "period_start": loaded.period_start[:10], "period_end": loaded.period_end[:10],
        "buildings": buildings,
        "portfolio": {"buildings": len(buildings), "sensors": tot_sensors, "score": _r(portfolio, 1),
                      "grade": grade(portfolio),
                      "incidents": sum(x["incidents"] for x in buildings),
                      "gallons": _r(sum(x["gallons"] or 0 for x in buildings), 0),
                      "loss_avoided_est": _r(sum(x["loss_avoided_est"] or 0 for x in buildings), 0),
                      "open_leaks_now": sum(x["open_leaks_now"] for x in buildings)},
        "incident_log": {"header": log_header, "rows": log_rows, "count": len(log_rows), "sha256": log_hash},
        "integrity": {"file_sha256": loaded.file_sha256, "incident_log_sha256": log_hash,
                      "generated_at": datetime.now().isoformat(timespec="seconds"), "method": METHOD_VERSION,
                      "readings": int(len(d))},
        "settings": cfg, "weights": WEIGHTS,
        "rates": {"leak_flow_gpm": rates.leak_flow_gpm, "water_price_per_kgal": rates.water_price_per_kgal,
                  "incident_cost": rates.incident_cost, "repeat_incidents": rates.repeat_incidents},
    }
