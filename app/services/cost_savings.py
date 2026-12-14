"""cost_savings.py - Cost and savings analysis with recommendations ranked by dollars.

Two kinds, chosen from the analyzed value column:

  Water leak (WL Analysis, value Leak minutes / Leak incidents / ...)
      from the readings file (one row per sensor and time step, services/water_leak.py):
      water lost      = leak minutes x leak flow (gal/min)
      water cost      = water lost x water price ($ per 1,000 gal)
      incident cost   = incidents x cost per incident (inspection, clean-up, small repair)
      total           = water cost + incident cost, per sensor, sensor group and month
      per year        = total x 365 / days covered by the data
      savings         = per year x share avoided once repeat leakers are repaired
                        (sensors with at least `repeat_incidents` incidents)

  Time series (TS Analysis, e.g. an air handler's temperature)
      from the analysis results:
      abnormal hours  = time covered by readings flagged Extreme / Persistent / Confirmed shift
                        (each reading counts until the next one, at most 2 typical steps)
      wasted energy   = abnormal hours x equipment power (kW) x share of power wasted
      cost            = wasted energy x energy price ($/kWh), per sensor and month
      per year        = cost x 365 / days covered;  savings = per year x share avoided

Every rate is a setting ([costs] in config.ini, or typed on the page); the defaults are
general estimates, labeled as such in the reports - replace them with the site's own figures.
"""
from __future__ import annotations

import configparser
import re
from dataclasses import asdict, dataclass, fields
from pathlib import Path

import numpy as np
import pandas as pd

WL_VALUE_COLUMNS = ("Leak minutes", "Leak incidents", "Longest leak (min)", "Open leaks")
ABNORMAL_STATES = ("Extreme triggered", "Extreme/elevated", "Persistent", "Confirmed/Materialized Shift")


@dataclass
class CostRates:
    # water leaks
    leak_flow_gpm: float = 0.5               # gallons per minute while a leak sensor is wet
    water_price_per_kgal: float = 15.0       # $ per 1,000 gallons (water + sewer)
    incident_cost: float = 250.0             # $ per leak incident (inspection, clean-up, small repair)
    repeat_incidents: int = 3                # incidents that make a sensor a repeat leaker
    wl_avoided_share: float = 0.8            # share of a repeat leaker's cost avoided once repaired
    # time series (HVAC and other equipment)
    equipment_kw: float = 10.0               # equipment power while running
    energy_price_kwh: float = 0.15           # $ per kWh
    waste_share: float = 0.25                # share of the power wasted while readings are abnormal
    ts_avoided_share: float = 0.7            # share of the waste avoided once the causes are fixed

    @classmethod
    def from_settings(cls, overrides: dict | None = None) -> "CostRates":
        """config.ini / config.local.ini [costs], then values typed on the page."""
        r = cls()
        from app.config import INI_PATH
        ini = configparser.ConfigParser()
        files = [INI_PATH, Path(INI_PATH).with_name("config.local.ini")]
        ini.read([str(f) for f in files if Path(f).exists()])
        for f in fields(cls):
            if ini.has_option("costs", f.name):
                _set(r, f, ini.get("costs", f.name))
        for k, v in (overrides or {}).items():
            f = next((x for x in fields(cls) if x.name == k), None)
            if f is not None and v not in (None, ""):
                _set(r, f, v)
        return r


def _set(r, f, v):
    try:
        val = int(float(v)) if f.type in ("int", int) else float(v)
    except (TypeError, ValueError):
        return
    if val >= 0:
        setattr(r, f.name, val)


def kind_of(value_column: str) -> str:
    return "wl" if str(value_column or "").strip() in WL_VALUE_COLUMNS else "ts"


def _money(x) -> float:
    return round(float(x or 0), 2)


def _period(ts: pd.Series) -> tuple[str, str, float]:
    ts = pd.to_datetime(ts, errors="coerce").dropna()
    if ts.empty:
        return "", "", 0.0
    days = max(1.0, (ts.max() - ts.min()).total_seconds() / 86400 + 1)
    return str(ts.min())[:10], str(ts.max())[:10], days


def _fixture(name: str) -> str:
    n = str(name).lower()
    for key, what in (("washing", "washing machine hoses and valve"), ("refriger", "refrigerator water line"),
                      ("dishwasher", "dishwasher supply and drain"), ("water-heater", "water heater"),
                      ("waterheater", "water heater"), ("heater", "water heater"), ("bath", "toilet and sink supply lines"),
                      ("kitchen", "kitchen sink supply and drain"), ("chiller", "chiller and its piping"),
                      ("pump", "pump seals and piping"), ("boiler", "boiler and its piping"), ("riser", "riser")):
        if key in n:
            return what
    return "fixture and supply lines"


# ======================================================================== water leaks
def water_leak_costs(df: pd.DataFrame, rates: CostRates) -> dict:
    """df: the WL readings (Site, Sensor group, Sensor name, DateTime, Leak minutes, Leak incidents,
    Longest leak (min), Open leaks), already filtered to the chosen site / group / sensor."""
    if df.empty:
        raise ValueError("No water leak readings for this choice.")
    d = df.copy()
    d["DateTime"] = pd.to_datetime(d["DateTime"], errors="coerce")
    for c in ("Leak minutes", "Leak incidents", "Longest leak (min)", "Open leaks"):
        d[c] = pd.to_numeric(d.get(c, 0), errors="coerce").fillna(0)
    start, end, days = _period(d["DateTime"])
    d["gallons"] = d["Leak minutes"] * rates.leak_flow_gpm
    d["water_cost"] = d["gallons"] / 1000.0 * rates.water_price_per_kgal
    d["incident_cost"] = d["Leak incidents"] * rates.incident_cost
    d["total"] = d["water_cost"] + d["incident_cost"]
    year = 365.0 / days

    def agg(keys):
        g = d.groupby(keys, sort=False).agg(
            leak_minutes=("Leak minutes", "sum"), incidents=("Leak incidents", "sum"),
            longest_min=("Longest leak (min)", "max"), open_leaks=("Open leaks", "sum"), gallons=("gallons", "sum"),
            water_cost=("water_cost", "sum"), incident_cost=("incident_cost", "sum"), total=("total", "sum")).reset_index()
        g["per_year"] = g["total"] * year
        return g.sort_values("total", ascending=False)

    if "Sensor group" not in d.columns:
        d["Sensor group"] = ""
    if "Sensor name" not in d.columns:
        d["Sensor name"] = d.get("Site", "Sensor")
    sensors = agg(["Sensor group", "Sensor name"])
    groups = agg(["Sensor group"])
    d["month"] = d["DateTime"].dt.to_period("M").astype(str)
    months = agg(["month"]).sort_values("month")

    repeat = sensors[sensors["incidents"] >= rates.repeat_incidents]
    savings_year = float(repeat["per_year"].sum()) * rates.wl_avoided_share
    recs = []
    for r in repeat.head(15).to_dict("records"):
        name = r["Sensor name"]
        recs.append({
            "priority": 0, "saving_per_year": _money(r["per_year"] * rates.wl_avoided_share),
            "title": f"Repair the {_fixture(name)} - {name}",
            "why": (f"{int(r['incidents'])} leak incidents and {r['leak_minutes'] / 60:,.1f} leak hours "
                    f"({r['gallons']:,.0f} gal) in the period: ${r['total']:,.0f}, about ${r['per_year']:,.0f} a year."),
            "action": "Inspect and replace worn hoses, valves or seals; check the drain pan and the sensor's position.",
        })
    done = set(repeat.head(15)["Sensor name"])
    for r in sensors[sensors["longest_min"] >= 24 * 60].to_dict("records"):
        if r["Sensor name"] in done or len([x for x in recs if x["title"].startswith("Add an automatic")]) >= 5:
            continue
        recs.append({
            "priority": 0, "saving_per_year": _money(r["per_year"] * 0.5),
            "title": f"Add an automatic shut-off valve - {r['Sensor name']}",
            "why": f"One leak lasted {r['longest_min'] / 60:,.0f} hours before it stopped (${r['total']:,.0f} in the period).",
            "action": "An automatic shut-off valve, or an alarm that reaches staff 24/7, stops long leaks within minutes.",
        })
    if len(groups) > 2:
        g = groups.iloc[0]
        share = g["total"] / max(1e-9, d["total"].sum())
        if share >= 0.15:
            recs.append({
                "priority": 0, "saving_per_year": _money(g["per_year"] * 0.3),
                "title": f"Inspect the risers and shared piping on {g['Sensor group']}",
                "why": f"{g['Sensor group']} has {share:.0%} of all leak costs ({int(g['incidents'])} incidents).",
                "action": "Many leaks on one floor can share a cause: water pressure, a riser or a common supply line.",
            })
    for r in sensors[sensors["open_leaks"] > 0].head(5).to_dict("records"):
        recs.append({
            "priority": 0, "saving_per_year": 0.0,
            "title": f"Check now: leak still open at export - {r['Sensor name']}",
            "why": f"{int(r['open_leaks'])} incident(s) had no end time in the file.",
            "action": "Confirm on site that the leak has stopped; it costs water until it does.",
        })
    recs = _rank(recs)
    total = float(d["total"].sum())
    return {
        "kind": "wl", "period_start": start, "period_end": end, "days": round(days, 1),
        "rates": asdict(rates),
        "totals": {"leak_minutes": float(d["Leak minutes"].sum()), "leak_hours": float(d["Leak minutes"].sum() / 60),
                   "incidents": int(d["Leak incidents"].sum()), "gallons": float(d["gallons"].sum()),
                   "water_cost": _money(d["water_cost"].sum()), "incident_cost": _money(d["incident_cost"].sum()),
                   "total": _money(total), "per_year": _money(total * year),
                   "savings_per_year": _money(savings_year), "sensors": int(len(sensors)),
                   "repeat_leakers": int(len(repeat)), "sensors_with_leaks": int((sensors["incidents"] > 0).sum())},
        "by_sensor": _records(sensors.head(50)), "by_group": _records(groups),
        "by_month": _records(months), "recommendations": recs,
    }


# ======================================================================== time series
def ts_costs(table: pd.DataFrame, value_column: str, rates: CostRates, blocks: list | None = None) -> dict:
    """table: the analysis results (Timestamp, Value, ExtremeFlag, State); blocks: [(start, end, label, color)]
    of the sensors in it (report_generator.series_blocks), or None for one sensor."""
    t = table.copy()
    t["Timestamp"] = pd.to_datetime(t["Timestamp"], errors="coerce")
    if t["Timestamp"].isna().all():
        raise ValueError("Cost and savings needs a timestamp column (time of each reading).")
    n = len(t)
    blocks = blocks or [(0, n, value_column, None)]
    label = np.empty(n, dtype=object)
    hours = np.zeros(n)
    for a, b, lab, _ in blocks:
        label[a:b] = lab
        ts = t["Timestamp"].iloc[a:b]
        dt = ts.shift(-1).sub(ts).dt.total_seconds().div(3600).to_numpy(float)
        step = np.nanmedian(dt[dt > 0]) if np.isfinite(dt).any() and (dt > 0).any() else 0.0
        dt = np.where(np.isfinite(dt) & (dt > 0), np.minimum(dt, 2 * step), step)
        hours[a:b] = dt
    state = t["State"].astype(str) if "State" in t.columns else pd.Series([""] * n)
    ext = pd.to_numeric(t.get("ExtremeFlag", 0), errors="coerce").fillna(0).astype(bool) if "ExtremeFlag" in t.columns else pd.Series(False, index=t.index)
    abnormal = (ext.to_numpy() | state.isin(ABNORMAL_STATES).to_numpy())
    shift = state.eq("Confirmed/Materialized Shift").to_numpy()
    persist = state.eq("Persistent").to_numpy()
    d = pd.DataFrame({"sensor": label, "month": t["Timestamp"].dt.to_period("M").astype(str),
                      "hours": hours, "abnormal_h": np.where(abnormal, hours, 0.0),
                      "shift_h": np.where(shift, hours, 0.0), "persist_h": np.where(persist, hours, 0.0),
                      "upper_h": np.where(abnormal & (t.get("ExtremeDirection", pd.Series([""] * n)).astype(str).eq("upper").to_numpy()), hours, 0.0)})
    kw = rates.equipment_kw * rates.waste_share
    d["kwh"] = d["abnormal_h"] * kw
    d["cost"] = d["kwh"] * rates.energy_price_kwh
    start, end, days = _period(t["Timestamp"])
    year = 365.0 / days

    def agg(keys):
        g = d.groupby(keys, sort=False).agg(hours=("hours", "sum"), abnormal_hours=("abnormal_h", "sum"),
                                            shift_hours=("shift_h", "sum"), persistent_hours=("persist_h", "sum"),
                                            upper_hours=("upper_h", "sum"), kwh=("kwh", "sum"), cost=("cost", "sum")).reset_index()
        g["abnormal_share"] = g["abnormal_hours"] / g["hours"].where(g["hours"] > 0, np.nan)
        g["per_year"] = g["cost"] * year
        return g

    sensors = agg(["sensor"]).sort_values("cost", ascending=False)
    months = agg(["month"]).sort_values("month")
    recs = []
    for r in sensors.head(10).itertuples(index=False):
        if r.abnormal_hours <= 0:
            continue
        save = r.per_year * rates.ts_avoided_share
        if r.shift_hours >= 0.3 * r.abnormal_hours:
            title, action = (f"Check setpoints and schedule - {r.sensor}",
                             "Long runs flagged as Confirmed shift usually mean a changed setpoint, schedule or override: "
                             "compare with the BMS settings and put the intended ones back.")
        elif r.persistent_hours >= 0.3 * r.abnormal_hours:
            title, action = (f"Inspect the equipment - {r.sensor}",
                             "Readings that stay abnormal for hours point to a stuck damper or valve, a failed sensor, "
                             "low refrigerant or a fan / pump problem: schedule a maintenance visit.")
        else:
            title, action = (f"Tune the control loop - {r.sensor}",
                             "Short, repeated extremes point to hunting or short cycling: check the PID tuning, "
                             "dead bands and the sensor's position.")
        recs.append({"priority": 0, "saving_per_year": _money(save), "title": title,
                     "why": (f"{r.abnormal_hours:,.0f} abnormal hours ({(r.abnormal_share or 0):.0%} of the time): about "
                             f"{r.kwh:,.0f} kWh, ${r.cost:,.0f} in the period, ${r.per_year:,.0f} a year."),
                     "action": action})
    worst = months.sort_values("cost", ascending=False).head(1)
    if len(worst) and float(worst["cost"].iloc[0]) > 0 and len(months) > 2:
        w = worst.iloc[0]
        recs.append({"priority": 0, "saving_per_year": _money(0),
                     "title": f"Review what changed in {w['month']}",
                     "why": f"{w['month']} has the highest waste: {w['abnormal_hours']:,.0f} abnormal hours, ${w['cost']:,.0f}.",
                     "action": "Look for setpoint changes, maintenance work, occupancy or weather in that month."})
    recs = _rank(recs)
    total = float(d["cost"].sum())
    return {
        "kind": "ts", "period_start": start, "period_end": end, "days": round(days, 1),
        "rates": asdict(rates), "value_column": value_column,
        "totals": {"hours": float(d["hours"].sum()), "abnormal_hours": float(d["abnormal_h"].sum()),
                   "abnormal_share": float(d["abnormal_h"].sum() / max(1e-9, d["hours"].sum())),
                   "kwh": float(d["kwh"].sum()), "total": _money(total), "per_year": _money(total * year),
                   "savings_per_year": _money(total * year * rates.ts_avoided_share), "sensors": int(len(sensors))},
        "by_sensor": _records(sensors.head(50)), "by_group": [], "by_month": _records(months),
        "recommendations": recs,
    }


def _rank(recs: list) -> list:
    recs = sorted(recs, key=lambda r: r["saving_per_year"], reverse=True)
    for k, r in enumerate(recs, 1):
        r["priority"] = k
    return recs


def _records(df: pd.DataFrame) -> list:
    out = []
    for rec in df.to_dict("records"):
        out.append({str(k): (None if isinstance(v, float) and not np.isfinite(v) else
                             round(float(v), 4) if isinstance(v, (float, np.floating)) else
                             int(v) if isinstance(v, (np.integer,)) else v) for k, v in rec.items()})
    return out


def safe_name(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9 _.-]+", "", str(s)).strip() or "report"
