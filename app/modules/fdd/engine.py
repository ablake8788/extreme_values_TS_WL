"""Fault diagnosis (FDD) for temperature sensors of HVAC equipment (TS files).

Anomaly detection says *that* readings are unusual; this module says *what is probably wrong*, how
sure it is, what to do, and what the fault costs a year. Every rule is a plain, explainable test on
the readings (and the outside temperature and Day/Night columns when the file has them) - no black
box, so each finding can be checked by a technician.

Rules (one result per sensor and rule; thresholds in config.ini [fdd], in degrees F; converted for C):

  stuck            the reading does not change for stuck_hours or longer            sensor / communication
  dropout          readings missing (gaps) for 5% of the period or a gap >= 24 h     communication / battery
  spikes           single readings far from both neighbours (8 typical steps)       sensor / wiring
  too_hot          occupied hours above comfort_high + 1 for >= 10% of them         cooling capacity / setpoint
  too_cold         occupied hours below comfort_low - 1 for >= 10% of them          heating capacity / setpoint
  no_setback       day and night levels within setback_min on >= 70% of days        schedule (runs 24/7)
  follows_outside  occupied temperature tracks the outside temperature              loss of control / capacity
  short_cycling    more than cycles_per_day significant up/down cycles a day        control loop / staging
  slow_recovery    morning recovery takes more than recovery_limit_min (median)     late start / capacity
  drift            occupied level moves steadily (Theil-Sen + Mann-Kendall p<0.05)  setpoint / calibration drift
  night_extreme    night readings below freeze_f or above overheat_f                freeze / overheat risk

Cost of a fault a year: hours affected (scaled to a year) x equipment kW x $/kWh x the rule's waste
share (config.ini [costs] rates, which can be changed on the page). Confidence (0-1) grows with how
far past its threshold the evidence is and how much data supports it.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, fields

import numpy as np
import pandas as pd

from app.services.equipment_health import cycle_turns, mann_kendall, recovery_days, theil_sen, typical_step
from app.services.cost_savings import CostRates

SEVERITY_ORDER = {"High": 0, "Medium": 1, "Low": 2}


@dataclass
class FddSettings:
    comfort_low_f: float = 68.0
    comfort_high_f: float = 78.0
    setback_min_f: float = 1.5
    stuck_hours: float = 6.0
    cycles_per_day: float = 12.0
    recovery_limit_min: float = 120.0
    drift_per_month_f: float = 1.0
    freeze_f: float = 45.0
    overheat_f: float = 90.0
    occupied_start: int = 7          # used when the file has no Day/Night column (weekdays)
    occupied_end: int = 18
    setback_share: float = 0.30      # share of the equipment power saved at night with a setback
    cycling_penalty: float = 0.05    # extra energy of a short-cycling unit (share of its run time)

    @classmethod
    def load(cls) -> "FddSettings":
        from app.modules import number
        s = cls()
        for f in fields(cls):
            v = number("fdd", f.name, getattr(s, f.name))
            setattr(s, f.name, int(v) if f.type in ("int", int) else float(v))
        return s


def _r(x, n=2):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return None if not math.isfinite(x) else round(x, n)


def _conf(ratio: float, support: float = 1.0) -> float:
    """ratio: how far past the threshold (1 = just at it); support: 0-1 share of data behind it."""
    base = 0.55 + 0.35 * (1 - math.exp(-max(ratio - 1, 0) * 1.5))
    return round(min(0.97, base * (0.75 + 0.25 * max(0.0, min(support, 1.0)))), 2)


class _Ctx:
    """One sensor's readings, prepared once for all rules."""

    def __init__(self, f: pd.DataFrame, units: str, s: FddSettings, rates: CostRates):
        self.f = f
        self.s = s
        self.rates = rates
        self.c = units == "C"
        self.u = "°C" if self.c else "°F"
        v = f["value"].to_numpy(float)
        self.v = v
        self.step = typical_step(v)
        dt = f["ts"].diff().dt.total_seconds().div(60).to_numpy(float)
        fin = dt[np.isfinite(dt) & (dt > 0)]
        self.interval = float(np.median(fin)) if len(fin) else 60.0
        self.dt = dt
        span_h = (f["ts"].iloc[-1] - f["ts"].iloc[0]).total_seconds() / 3600 if len(f) > 1 else 0
        self.days = max(span_h / 24.0, 1 / 24)
        self.year = 365.0 / self.days
        h = f.set_index("ts")
        self.hourly = pd.DataFrame({"value": h["value"].resample("1h").mean(),
                                    "outside": h["outside"].resample("1h").mean()})
        if f["night"].notna().any():
            night = h["night"].astype(float).resample("1h").mean()
            self.hourly["occupied"] = night < 0.5
            self.has_daynight = True
        else:
            idx = self.hourly.index
            self.hourly["occupied"] = (idx.dayofweek < 5) & (idx.hour >= s.occupied_start) & (idx.hour < s.occupied_end)
            self.has_daynight = False
        self.hourly = self.hourly[self.hourly["value"].notna()]
        self.occ = self.hourly[self.hourly["occupied"]]
        self.has_outside = self.hourly["outside"].notna().sum() >= 48

    def t(self, f_value: float) -> float:
        """A threshold in °F -> the sensor's units (absolute temperature)."""
        return (f_value - 32) * 5 / 9 if self.c else f_value

    def d(self, f_delta: float) -> float:
        """A difference in °F -> the sensor's units."""
        return f_delta * 5 / 9 if self.c else f_delta

    def cost(self, hours_in_period: float, share: float) -> float:
        return float(hours_in_period * self.year * self.rates.equipment_kw * self.rates.energy_price_kwh * share)

    def fmt(self, x, n=1):
        return f"{x:.{n}f}{self.u}"


def _fault(rule, title, category, severity, confidence, evidence, causes, actions, hours=0.0, cost=0.0,
           first=None, last=None, metric=None):
    return {"rule": rule, "title": title, "category": category, "severity": severity,
            "confidence": confidence, "evidence": evidence, "causes": causes, "actions": actions,
            "hours": _r(hours, 1), "annual_cost": _r(cost, 0) or 0.0,
            "first": str(first)[:16] if first is not None else None, "last": str(last)[:16] if last is not None else None,
            "metric": metric}


# ------------------------------------------------------------------------------------------- rules
def r_stuck(x: _Ctx):
    f = x.f
    same = np.r_[False, np.diff(x.v) == 0]
    run_id = np.cumsum(~same)
    g = f.assign(run=run_id).groupby("run")["ts"].agg(["first", "last", "count"])
    g["hours"] = (g["last"] - g["first"]).dt.total_seconds() / 3600
    long = g[(g["hours"] >= x.s.stuck_hours) & (g["count"] >= 3)]
    if long.empty:
        return None
    total = float(long["hours"].sum())
    share = total / (x.days * 24)
    worst = long.loc[long["hours"].idxmax()]
    sev = "High" if share >= 0.10 else "Medium"
    return _fault("stuck", "Sensor reading frozen (no change)", "Sensor / communication", sev,
                  _conf(float(worst["hours"]) / x.s.stuck_hours, min(1, len(long) / 3)),
                  f"{len(long)} period(s) where the reading did not change for {x.s.stuck_hours:g} h or more "
                  f"({total:.0f} h in all, {100 * share:.1f}% of the time); longest {worst['hours']:.0f} h "
                  f"from {str(worst['first'])[:16]}.",
                  ["Sensor or transmitter failed / frozen value", "Gateway sending its last value while the sensor is offline",
                   "Battery low"],
                  ["Check the sensor and its battery on site", "Compare with a hand-held thermometer",
                   "Check the gateway / network status for those hours"],
                  hours=total, cost=0.0, first=long["first"].min(), last=long["last"].max(),
                  metric={"stuck_hours": _r(total, 1), "longest_h": _r(worst["hours"], 1)})


def r_dropout(x: _Ctx):
    limit = max(3 * x.interval, 60.0)
    gaps = x.dt[np.isfinite(x.dt) & (x.dt > limit)]
    if not len(gaps):
        return None
    missing_h = float((gaps - x.interval).sum() / 60)
    share = missing_h / (x.days * 24)
    longest = float(gaps.max() / 60)
    if share < 0.05 and longest < 24:
        return None
    i = int(np.nanargmax(np.where(np.isfinite(x.dt), x.dt, -1)))
    sev = "Medium" if share >= 0.15 or longest >= 72 else "Low"
    return _fault("dropout", "Data dropouts (missing readings)", "Sensor / communication", sev,
                  _conf(max(share / 0.05, longest / 24), 1),
                  f"{len(gaps)} gap(s) longer than {limit:.0f} min; about {missing_h:.0f} h of readings missing "
                  f"({100 * share:.1f}% of the period); longest gap {longest:.1f} h ending {str(x.f['ts'].iloc[i])[:16]}.",
                  ["Gateway or network outage", "Sensor battery low or sensor out of radio range", "Power cut"],
                  ["Check the gateway's uptime log", "Replace the battery / move the gateway or add a repeater",
                   "Set an alert for missing data so outages are caught the same day"],
                  hours=missing_h, metric={"missing_hours": _r(missing_h, 1), "longest_gap_h": _r(longest, 1)})


def r_spikes(x: _Ctx):
    v = x.v
    if len(v) < 10 or x.step <= 0:
        return None
    lim = max(8 * x.step, x.d(3.0))
    prev, nxt = np.r_[np.nan, v[:-1]], np.r_[v[1:], np.nan]
    spike = (np.abs(v - prev) > lim) & (np.abs(v - nxt) > lim) & (np.abs(prev - nxt) < lim / 2)
    impossible = (v < x.t(-40)) | (v > x.t(150))
    n = int(spike.sum() + impossible.sum())
    if n < 3:
        return None
    rate = n / max(x.days, 1)
    sev = "Medium" if impossible.any() or rate >= 1 else "Low"
    where = x.f["ts"][spike | impossible]
    return _fault("spikes", "Spikes / implausible readings", "Sensor / wiring", sev,
                  _conf(n / 3, min(1, x.days / 14)),
                  f"{n} single readings jumped more than {x.fmt(lim)} away from both neighbours and straight back"
                  + (f", {int(impossible.sum())} outside the possible range" if impossible.any() else "") + ".",
                  ["Loose wiring or connector", "Electrical noise near the sensor", "Sensor failing"],
                  ["Inspect the sensor wiring and connector", "Move the sensor away from heat sources / drafts",
                   "Replace the sensor if spikes continue"],
                  first=where.min(), last=where.max(), metric={"spikes": n, "per_day": _r(rate, 2)})


def _comfort(x: _Ctx, hot: bool):
    occ = x.occ
    if len(occ) < 24:
        return None
    lim = x.t(x.s.comfort_high_f + 1) if hot else x.t(x.s.comfort_low_f - 1)
    bad = occ[occ["value"] > lim] if hot else occ[occ["value"] < lim]
    share = len(bad) / len(occ)
    if share < 0.10:
        return None
    o_all, o_bad = occ["outside"].mean(), bad["outside"].mean()
    weather = x.has_outside and np.isfinite(o_bad) and np.isfinite(o_all) and \
        ((o_bad - o_all) > x.d(3) if hot else (o_all - o_bad) > x.d(3))
    sev = "High" if share >= 0.25 else "Medium"
    avg = float(bad["value"].mean())
    side = "above" if hot else "below"
    ev = (f"{len(bad)} of {len(occ)} occupied hours ({100 * share:.0f}%) averaged {side} "
          f"{x.fmt(lim)} (mean {x.fmt(avg)} in those hours).")
    if weather:
        ev += (f" Those hours were {'hotter' if hot else 'colder'} outside ({x.fmt(o_bad)} vs {x.fmt(o_all)} on average): "
               f"the unit falls behind in {'hot' if hot else 'cold'} weather.")
    if hot:
        causes = (["Not enough cooling capacity: dirty coil or filter, low refrigerant, failed compressor stage"]
                  if weather else ["Cooling setpoint set too high or overridden"]) + \
            ["Outside-air damper stuck open", "Unit tripped or off during occupied hours"]
        actions = ["Check filters, coils and refrigerant charge", "Verify the cooling setpoint and schedule in the controller",
                   "Check the economizer / outside-air damper position"]
        title = "Too warm during occupied hours"
        cat = "Cooling capacity" if weather else "Control / setpoint"
    else:
        causes = (["Not enough heating capacity: failed heating stage, valve or burner"] if weather
                  else ["Heating setpoint set too low or overridden"]) + \
            ["Outside-air damper stuck open in cold weather", "Unit off during occupied hours"]
        actions = ["Check heating stages, valve and burner operation", "Verify the heating setpoint and schedule",
                   "Check the outside-air damper closes in cold weather"]
        title = "Too cold during occupied hours"
        cat = "Heating capacity" if weather else "Control / setpoint"
    return _fault("too_hot" if hot else "too_cold", title, cat, sev,
                  _conf(share / 0.10, min(1, len(occ) / 200)), ev, causes, actions,
                  hours=len(bad), cost=x.cost(len(bad), x.rates.waste_share),
                  first=bad.index.min(), last=bad.index.max(),
                  metric={"share_pct": _r(100 * share, 1), "hours": len(bad), "mean": _r(avg, 2)})


def r_too_hot(x):
    return _comfort(x, True)


def r_too_cold(x):
    return _comfort(x, False)


def r_no_setback(x: _Ctx):
    h = x.hourly
    if not x.has_daynight and not len(h):
        return None
    day = h.groupby(h.index.normalize())
    rows = []
    for d, g in day:
        on, off = g[g["occupied"]]["value"], g[~g["occupied"]]["value"]
        if len(on) >= 3 and len(off) >= 3:
            rows.append(abs(float(on.median()) - float(off.median())))
    if len(rows) < 7:
        return None
    small = np.mean(np.array(rows) < x.d(x.s.setback_min_f))
    if small < 0.70:
        return None
    nights = h[~h["occupied"]]
    return _fault("no_setback", "No unoccupied setback (runs as if occupied 24/7)", "Schedule", "Medium",
                  round(min(0.85, 0.5 + 0.4 * (small - 0.7) / 0.3) * (1 if x.has_daynight else 0.85), 2),
                  f"On {100 * small:.0f}% of {len(rows)} days the unoccupied level was within "
                  f"{x.fmt(x.d(x.s.setback_min_f))} of the occupied level (median difference "
                  f"{x.fmt(float(np.median(rows)), 2)}). Check whether 24/7 operation is intended.",
                  ["Occupancy schedule missing or overridden in the controller", "Thermostat in hold / permanent override",
                   "Unoccupied setpoints equal to occupied setpoints"],
                  ["Set unoccupied heating / cooling setpoints (e.g. 60°F / 85°F)", "Remove holds and overrides",
                   "Confirm opening hours with the site"],
                  hours=len(nights), cost=x.cost(len(nights), x.s.setback_share),
                  metric={"days_without_setback_pct": _r(100 * small, 1), "median_diff": _r(np.median(rows), 2)})


def r_follows_outside(x: _Ctx):
    occ = x.occ.dropna(subset=["outside"])
    if len(occ) < 72 or occ["outside"].std() < x.d(4):
        return None
    a, b = occ["outside"].to_numpy(float), occ["value"].to_numpy(float)
    r = float(np.corrcoef(a, b)[0, 1])
    slope = float(np.polyfit(a, b, 1)[0])
    if not (r >= 0.5 and slope >= 0.2):
        return None
    dev = np.abs(b - np.median(b))
    hrs = int((dev > x.d(2)).sum())
    return _fault("follows_outside", "Space temperature follows the outside temperature", "Control / capacity",
                  "High" if slope >= 0.4 else "Medium", _conf(max(r / 0.5, slope / 0.2), min(1, len(occ) / 300)),
                  f"In occupied hours the reading rises {slope:.2f}{x.u} for each 1{x.u} outside (correlation {r:.2f}); "
                  f"a unit holding its setpoint stays flat. {hrs} occupied hours were more than {x.fmt(x.d(2))} off the usual level.",
                  ["Unit not running or not keeping up (capacity)", "Economizer / outside-air damper stuck open",
                   "Thermostat or sensor near a window / exterior wall"],
                  ["Check the unit runs in occupied hours and reaches its setpoint", "Check the outside-air damper",
                   "Check where the sensor is mounted"],
                  hours=hrs, cost=x.cost(hrs, x.rates.waste_share),
                  metric={"slope": _r(slope, 3), "r": _r(r, 3)})


def r_short_cycling(x: _Ctx):
    if x.interval > 30 or x.step <= 0 or x.days < 2:
        return None
    thr = max(3 * x.step, x.d(1.0))
    turns = cycle_turns(x.v, thr)
    per_day = turns.sum() / 2 / x.days
    if per_day <= x.s.cycles_per_day:
        return None
    run_h = len(x.occ) or x.days * 24 * 0.5
    return _fault("short_cycling", "Short cycling / control hunting", "Control", "Medium",
                  _conf(per_day / x.s.cycles_per_day, min(1, x.days / 14)),
                  f"{per_day:.1f} up/down cycles a day of at least {x.fmt(thr)} (limit {x.s.cycles_per_day:g}).",
                  ["Thermostat deadband / differential too small", "Control loop tuned too aggressively (PID)",
                   "Oversized equipment", "Refrigerant or pressure safety tripping"],
                  ["Widen the deadband / minimum on-off times", "Re-tune the control loop",
                   "Check safeties and refrigerant pressures"],
                  hours=run_h, cost=x.cost(run_h, x.s.cycling_penalty),
                  metric={"cycles_per_day": _r(per_day, 1), "threshold": _r(thr, 2)})


def r_slow_recovery(x: _Ctx):
    if x.interval > 60 or x.step <= 0:
        return None
    rec = recovery_days(x.f.rename(columns={"value": "v"})[["ts", "v"]], x.step)
    if len(rec) < 7:
        return None
    med = rec["minutes"].median()
    late = float(rec["minutes"].isna().mean())
    if not ((np.isfinite(med) and med > x.s.recovery_limit_min) or late >= 0.2):
        return None
    ratio = max((med / x.s.recovery_limit_min) if np.isfinite(med) else 1, late / 0.2)
    # extra run time: minutes past the limit on each day, and 2 h for each day not recovered by noon
    extra = float((rec["minutes"] - x.s.recovery_limit_min).clip(lower=0).sum() / 60 + 2.0 * rec["minutes"].isna().sum())
    return _fault("slow_recovery", "Slow morning recovery", "Schedule / capacity", "Medium",
                  _conf(ratio, min(1, len(rec) / 30)),
                  (f"Median morning recovery {med:.0f} min (limit {x.s.recovery_limit_min:.0f})" if np.isfinite(med)
                   else "Morning recovery time unknown") +
                  f"; {100 * late:.0f}% of {len(rec)} days not recovered by noon.",
                  ["Unit starts too late (schedule / optimal start)", "Not enough capacity for the night setback depth",
                   "Setback too deep"],
                  ["Start the unit earlier or enable optimal start", "Reduce the setback depth",
                   "Check capacity (stages, filters, coils)"],
                  hours=extra, cost=x.cost(extra, x.rates.waste_share),
                  metric={"median_min": _r(med, 0), "not_recovered_pct": _r(100 * late, 1)})


def r_drift(x: _Ctx):
    occ = x.occ
    if len(occ) < 24 * 7 or x.days < 42:
        return None
    wk = occ["value"].resample("W").median().dropna()
    if len(wk) < 6:
        return None
    xs = np.arange(len(wk), dtype=float)
    _, p = mann_kendall(list(wk.values))
    slope, _ = theil_sen(list(xs), list(wk.values))
    per_month = slope * 30.4 / 7
    if p >= 0.05 or abs(per_month) < x.d(x.s.drift_per_month_f):
        return None
    if x.has_outside:   # a drift that only follows the season is not a fault
        ow = occ["outside"].resample("W").mean().reindex(wk.index)
        if ow.notna().sum() >= 6:
            r = float(np.corrcoef(ow.ffill().bfill(), wk)[0, 1])
            if abs(r) > 0.8:
                return None
    return _fault("drift", "Setpoint or calibration drift", "Sensor / control", "Medium",
                  _conf(abs(per_month) / x.d(x.s.drift_per_month_f), min(1, len(wk) / 12)),
                  f"The weekly occupied level moved {per_month:+.2f}{x.u} a month over {len(wk)} weeks "
                  f"(Mann-Kendall p = {p:.3f}), from {x.fmt(wk.iloc[0])} to {x.fmt(wk.iloc[-1])}.",
                  ["Sensor calibration drift", "Setpoint changed in steps by occupants or staff", "Degrading equipment"],
                  ["Check the sensor against a calibrated thermometer", "Lock or log setpoint changes",
                   "Inspect the equipment if the drift continues"],
                  first=wk.index[0], last=wk.index[-1], metric={"per_month": _r(per_month, 2), "p_value": _r(p, 4)})


def r_night_extreme(x: _Ctx):
    off = x.hourly[~x.hourly["occupied"]]
    if len(off) < 12:
        return None
    cold, hot = off[off["value"] < x.t(x.s.freeze_f)], off[off["value"] > x.t(x.s.overheat_f)]
    if cold.empty and hot.empty:
        return None
    parts = []
    if len(cold):
        parts.append(f"{len(cold)} unoccupied hours below {x.fmt(x.t(x.s.freeze_f), 0)} (lowest {x.fmt(cold['value'].min())})")
    if len(hot):
        parts.append(f"{len(hot)} unoccupied hours above {x.fmt(x.t(x.s.overheat_f), 0)} (highest {x.fmt(hot['value'].max())})")
    both = pd.concat([cold, hot])
    return _fault("night_extreme", "Freeze / overheat risk out of hours", "Safety", "High",
                  _conf(1 + len(both) / 12, 1), "; ".join(parts) + ".",
                  ["Heating off or failed in cold weather (frozen pipes risk)" if len(cold) else "Ventilation / cooling off in hot weather",
                   "Unoccupied setpoints too wide"],
                  ["Set freeze-protection / unoccupied limits", "Check heating / cooling runs when the building is empty",
                   "Add a low / high temperature alarm"],
                  hours=len(both), first=both.index.min(), last=both.index.max(),
                  metric={"cold_hours": len(cold), "hot_hours": len(hot)})


RULES = [r_night_extreme, r_too_hot, r_too_cold, r_follows_outside, r_no_setback, r_slow_recovery,
         r_short_cycling, r_drift, r_stuck, r_dropout, r_spikes]


def diagnose_sensor(sensor, units: str, s: FddSettings, rates: CostRates) -> dict:
    f = sensor.frame
    out = {"label": sensor.label, "site": sensor.site, "group": sensor.group, "sensor_id": sensor.sensor_id,
           "value_column": sensor.value_column, "readings": int(len(f)),
           "start": str(f["ts"].iloc[0])[:16], "end": str(f["ts"].iloc[-1])[:16], "faults": []}
    if len(f) < 48:
        out["note"] = "Too few readings to diagnose (needs 48 or more)."
        out["health"] = None
        return out
    x = _Ctx(f, units, s, rates)
    out["interval_min"] = _r(x.interval, 1)
    out["days"] = _r(x.days, 1)
    out["has_outside"] = bool(x.has_outside)
    out["has_daynight"] = bool(x.has_daynight)
    for rule in RULES:
        try:
            r = rule(x)
        except Exception as exc:  # noqa: BLE001 - one rule never stops the others
            r = None
            out.setdefault("rule_errors", []).append(f"{rule.__name__}: {exc}")
        if r:
            out["faults"].append(r)
    pen = sum({"High": 25, "Medium": 12, "Low": 5}[f["severity"]] * f["confidence"] for f in out["faults"])
    out["health"] = int(max(0, round(100 - pen)))
    out["annual_cost"] = _r(sum(f["annual_cost"] or 0 for f in out["faults"]), 0)
    out["faults"].sort(key=lambda f: (SEVERITY_ORDER[f["severity"]], -(f["annual_cost"] or 0), -f["confidence"]))
    return out


def grade(score) -> str:
    if score is None:
        return "-"
    return "A" if score >= 90 else "B" if score >= 75 else "C" if score >= 60 else "D" if score >= 40 else "E"


def diagnose(loaded, rates: CostRates | None = None, s: FddSettings | None = None) -> dict:
    s = s or FddSettings.load()
    rates = rates or CostRates.from_settings()
    if loaded.kind != "ts":
        return {"available": False, "reason": "Fault diagnosis is for temperature (TS) data. "
                "For water leak files use the Water-risk record."}
    sensors = [diagnose_sensor(x, loaded.units, s, rates) for x in loaded.sensors]
    faults = [dict(f, sensor=x["label"], site=x["site"]) for x in sensors for f in x["faults"]]
    faults.sort(key=lambda f: (SEVERITY_ORDER[f["severity"]], -(f["annual_cost"] or 0), -f["confidence"]))
    for x in sensors:
        x["grade"] = grade(x.get("health"))
    scored = [x["health"] for x in sensors if x.get("health") is not None]
    return {
        "available": True, "units": loaded.units or "", "source_file": loaded.filename,
        "period_start": loaded.period_start, "period_end": loaded.period_end,
        "sensors": sensors, "faults": faults,
        "totals": {"sensors": len(sensors), "faults": len(faults),
                   "high": sum(f["severity"] == "High" for f in faults),
                   "medium": sum(f["severity"] == "Medium" for f in faults),
                   "low": sum(f["severity"] == "Low" for f in faults),
                   "annual_cost": _r(sum(f["annual_cost"] or 0 for f in faults), 0),
                   "health": int(round(np.mean(scored))) if scored else None,
                   "grade": grade(int(round(np.mean(scored))) if scored else None)},
        "settings": {k: getattr(s, k) for k in ("comfort_low_f", "comfort_high_f", "setback_min_f", "stuck_hours",
                                                 "cycles_per_day", "recovery_limit_min", "drift_per_month_f",
                                                 "freeze_f", "overheat_f")},
        "rates": {"equipment_kw": rates.equipment_kw, "energy_price_kwh": rates.energy_price_kwh,
                  "waste_share": rates.waste_share},
        "method": "Rule-based fault diagnosis on each sensor's readings (with the outside temperature and "
                  "Day/Night when the file has them). Yearly cost = hours affected scaled to a year x equipment kW "
                  "x $/kWh x the rule's waste share.",
    }
