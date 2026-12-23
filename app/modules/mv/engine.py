"""Verified savings (measurement and verification, M&V) before and after a fix.

The cost panel estimates what faults cost; this module checks, after a fix, how much was actually
saved - the figure a customer pays for. It follows the IPMVP "avoided cost" approach with the
statistics of ASHRAE Guideline 14:

  1. A daily metric for each sensor:
       TS   hours in occupied time outside the comfort band ([fdd] comfort_low_f - 1 .. comfort_high_f + 1)
       WL   leak minutes (-> gallons and water cost) and leak incidents (-> incident cost)
  2. Baseline model, fitted on the days BEFORE the fix date only:
       TS with outside temperature   metric = a + b x CDD + c x HDD   (degree days, base 65°F / 18.3°C)
       otherwise                     metric = a + b x weekend          (WL: the baseline daily mean)
  3. Adjusted baseline: the model run with the weather of the days AFTER the fix = what would have
     happened without the fix. Avoided = adjusted baseline - actual, summed over the reporting days.
  4. Model quality (Guideline 14): R², CV(RMSE) (daily models: 25% or less is good) and NMBE; the
     savings uncertainty at 90% confidence (fractional savings uncertainty formula, Guideline 14 annex B).
  5. Money: TS avoided hours x equipment kW x $/kWh x waste share; WL avoided gallons x water price +
     avoided incidents x incident cost (config.ini [costs], changeable on the page). Per year = per day x 365.

Without a fix date, the date that splits the data into the largest drop of the metric (both sides at
least 14 days) is suggested.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from app.services.cost_savings import CostRates

MIN_BASE_DAYS = 14
MIN_REPORT_DAYS = 7
CV_LIMIT = 0.25
WL_METRIC = {"Leak minutes": "leak minutes", "Leak incidents": "leak incidents",
             "Longest leak (min)": "longest leak minutes", "Open leaks": "open leaks"}


def _r(x, n=2):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return None if not math.isfinite(x) else round(x, n)


def t90(dof: int) -> float:
    """Two-sided 90% Student t value (table, no scipy)."""
    table = {1: 6.314, 2: 2.920, 3: 2.353, 4: 2.132, 5: 2.015, 6: 1.943, 7: 1.895, 8: 1.860, 9: 1.833, 10: 1.812,
             12: 1.782, 15: 1.753, 20: 1.725, 25: 1.708, 30: 1.697, 40: 1.684, 60: 1.671, 120: 1.658}
    if dof <= 0:
        return float("inf")
    keys = sorted(table)
    for k in keys:
        if dof <= k:
            return table[k]
    return 1.645


# ------------------------------------------------------------------------------------ daily metrics
def ts_daily(sensor, units: str, low_f: float, high_f: float) -> pd.DataFrame:
    """date, metric (occupied hours outside the comfort band), outside (daily mean), weekend."""
    f = sensor.frame.set_index("ts")
    c = units == "C"
    conv = (lambda v: (v - 32) * 5 / 9) if c else (lambda v: v)
    h = pd.DataFrame({"value": f["value"].resample("1h").mean(), "outside": f["outside"].resample("1h").mean()})
    if f["night"].notna().any():
        h["occ"] = f["night"].astype(float).resample("1h").mean() < 0.5
    else:
        h["occ"] = (h.index.dayofweek < 5) & (h.index.hour >= 7) & (h.index.hour < 18)
    h = h[h["value"].notna()]
    bad = h["occ"] & ((h["value"] > conv(high_f + 1)) | (h["value"] < conv(low_f - 1)))
    d = pd.DataFrame({"metric": bad.resample("1D").sum().astype(float),
                      "hours": h["value"].resample("1D").count(),
                      "outside": h["outside"].resample("1D").mean()})
    d = d[d["hours"] >= 12]                    # days with at least half the hours read
    d["weekend"] = (d.index.dayofweek >= 5).astype(float)
    return d


def wl_daily(sensor) -> pd.DataFrame:
    f = sensor.frame.set_index("ts")
    d = pd.DataFrame({"metric": f["value"].resample("1D").sum(min_count=1)}).dropna()
    d["outside"] = np.nan
    d["weekend"] = (d.index.dayofweek >= 5).astype(float)
    return d


def degree_days(t: pd.Series, units: str) -> tuple[pd.Series, pd.Series]:
    base = 18.333 if units == "C" else 65.0
    return (t - base).clip(lower=0), (base - t).clip(lower=0)


# ------------------------------------------------------------------------------------ model
def _design(d: pd.DataFrame, units: str, weather: bool) -> np.ndarray:
    if weather:
        cdd, hdd = degree_days(d["outside"], units)
        return np.column_stack([np.ones(len(d)), cdd.to_numpy(float), hdd.to_numpy(float)])
    return np.column_stack([np.ones(len(d)), d["weekend"].to_numpy(float)])


def fit(base: pd.DataFrame, report: pd.DataFrame, units: str) -> dict:
    weather = base["outside"].notna().mean() > 0.9 and report["outside"].notna().mean() > 0.9 and \
        base["outside"].std() > 1
    b = base.dropna(subset=["outside"]) if weather else base
    r = report.dropna(subset=["outside"]) if weather else report
    X = _design(b, units, weather)
    keep = np.any(X != 0, axis=0)
    keep[0] = True
    if not weather and b["weekend"].nunique() < 2:
        keep[1] = False
    X = X[:, keep]
    y = b["metric"].to_numpy(float)
    coef, *_ = np.linalg.lstsq(X, y, rcond=None)
    fitted = X @ coef
    n, p = len(y), X.shape[1]
    sse = float(((y - fitted) ** 2).sum())
    sst = float(((y - y.mean()) ** 2).sum())
    ybar = float(y.mean())
    cv = math.sqrt(sse / max(n - p, 1)) / ybar if ybar > 0 else None
    nmbe = float((y - fitted).sum() / (max(n - p, 1) * ybar)) if ybar > 0 else None
    Xr = _design(r, units, weather)[:, keep]
    adjusted = np.clip(Xr @ coef, 0, None)
    actual = r["metric"].to_numpy(float)
    names = ["intercept", "CDD", "HDD"] if weather else ["intercept", "weekend"]
    names = [nm for nm, k in zip(names, keep) if k]
    return {"weather": bool(weather), "n": n, "p": p, "coef": dict(zip(names, (float(c) for c in coef))),
            "r2": (1 - sse / sst) if sst > 0 else None, "cv_rmse": cv, "nmbe": nmbe, "ybar": ybar,
            "dates": [str(i)[:10] for i in r.index], "adjusted": adjusted, "actual": actual,
            "base_dates": [str(i)[:10] for i in b.index], "base_actual": y, "base_fitted": fitted}


def uncertainty(m: dict, saved: float, total_adj: float) -> float | None:
    """Fractional savings uncertainty at 90% (ASHRAE Guideline 14, no autocorrelation correction)."""
    cv, n, p = m["cv_rmse"], m["n"], m["p"]
    mrep = len(m["actual"])
    if cv is None or saved <= 0 or total_adj <= 0 or mrep == 0:
        return None
    F = saved / total_adj
    return float(t90(n - p) * 1.26 * cv * math.sqrt((1 + 2 / n) / mrep) / F)


def suggest_fix_date(daily: pd.DataFrame) -> str | None:
    s = daily["metric"]
    if len(s) < MIN_BASE_DAYS + MIN_REPORT_DAYS:
        return None
    best, when = 0.0, None
    vals = s.to_numpy(float)
    for i in range(MIN_BASE_DAYS, len(vals) - MIN_REPORT_DAYS + 1):
        drop = vals[:i].mean() - vals[i:].mean()
        if drop > best:
            best, when = drop, s.index[i]
    return str(when)[:10] if when is not None else None


# ------------------------------------------------------------------------------------ main
def verify(loaded, fix_date: str | None, rates: CostRates | None = None, low_f: float | None = None,
           high_f: float | None = None) -> dict:
    from app.modules import number
    rates = rates or CostRates.from_settings()
    low_f = low_f if low_f is not None else number("fdd", "comfort_low_f", 68.0)
    high_f = high_f if high_f is not None else number("fdd", "comfort_high_f", 78.0)
    wl = loaded.kind == "wl"
    per = []
    total = None
    for s in loaded.sensors:
        d = wl_daily(s) if wl else ts_daily(s, loaded.units, low_f, high_f)
        if d.empty:
            continue
        per.append((s, d))
        add = d[["metric"]].copy()
        if total is None:
            total = add.assign(outside=d["outside"], n=1.0)
        else:
            total = total.add(add.assign(outside=d["outside"], n=1.0), fill_value=0)
    if total is None:
        return {"available": False, "reason": "No daily data to work with.", "fix_date": fix_date, "total": {}}
    total["outside"] = total["outside"] / total["n"].clip(lower=1)
    total["weekend"] = (total.index.dayofweek >= 5).astype(float)

    suggested, note = False, ""
    if not fix_date:
        suggested = True
        fix_date = suggest_fix_date(total)
        if fix_date:
            note = "Fix date suggested: the day with the largest drop of the metric."
        elif len(total) >= MIN_BASE_DAYS + MIN_REPORT_DAYS:
            # no improvement anywhere: split in the middle, so the result shows the change (here an increase)
            k = min(max(len(total) // 2, MIN_BASE_DAYS), len(total) - MIN_REPORT_DAYS)
            fix_date = str(total.index[k])[:10]
            note = ("No improvement found in the period - the metric did not drop - so the period was split in the "
                    "middle. Enter the date the fix was made for a real before / after comparison.")
        else:
            return {"available": False, "fix_date": None, "total": {},
                    "reason": f"Needs at least {MIN_BASE_DAYS + MIN_REPORT_DAYS} days with readings in the period."}
    fd = pd.Timestamp(fix_date).normalize()

    def one(d: pd.DataFrame) -> dict:
        base, rep = d[d.index < fd], d[d.index >= fd]
        if len(base) < MIN_BASE_DAYS or len(rep) < MIN_REPORT_DAYS:
            return {"available": False, "reason": f"Needs {MIN_BASE_DAYS}+ days before and {MIN_REPORT_DAYS}+ days "
                    f"after the fix date (has {len(base)} and {len(rep)})."}
        m = fit(base, rep, loaded.units)
        adj, act = float(m["adjusted"].sum()), float(m["actual"].sum())
        saved = adj - act
        days = len(m["actual"])
        fsu = uncertainty(m, saved, adj)
        cv = m["cv_rmse"]
        out = {"available": True, "baseline_days": m["n"], "reporting_days": days, "weather_adjusted": m["weather"],
               "model": {k: _r(v, 4) for k, v in m["coef"].items()},
               "r2": _r(m["r2"], 3), "cv_rmse_pct": _r(100 * cv, 1) if cv is not None else None,
               "nmbe_pct": _r(100 * m["nmbe"], 2) if m["nmbe"] is not None else None,
               "meets_g14": bool(cv is not None and cv <= CV_LIMIT),
               "baseline_mean_per_day": _r(m["ybar"], 3),
               "adjusted_baseline": _r(adj, 2), "actual": _r(act, 2), "avoided": _r(saved, 2),
               "avoided_pct": _r(100 * saved / adj, 1) if adj > 0 else None,
               "uncertainty_pct": _r(100 * fsu, 1) if fsu is not None else None,
               "significant": bool(fsu is not None and fsu < 0.5),
               "_m": m}
        if wl:
            col = loaded.value_columns[0]
            if col == "Leak minutes":
                gal = saved * rates.leak_flow_gpm
                money = gal / 1000 * rates.water_price_per_kgal
                out["avoided_gallons"] = _r(gal, 0)
            elif col == "Leak incidents":
                money = saved * rates.incident_cost
            else:
                money = 0.0
        else:
            money = saved * rates.equipment_kw * rates.energy_price_kwh * rates.waste_share
            out["avoided_kwh"] = _r(saved * rates.equipment_kw * rates.waste_share, 0)
        out["savings"] = _r(money, 2)
        out["savings_per_year"] = _r(money / days * 365, 0)
        return out

    sensors = []
    for s, d in per:
        r = one(d)
        r.pop("_m", None)
        sensors.append({"label": s.label, "site": s.site, **r})
    tot = one(total)
    series = None
    if tot.get("available"):
        m = tot.pop("_m")
        series = {"dates": m["base_dates"] + m["dates"],
                  "actual": [_r(v, 2) for v in list(m["base_actual"]) + list(m["actual"])],
                  "baseline": [_r(v, 2) for v in list(m["base_fitted"]) + list(m["adjusted"])],
                  "fix_index": len(m["base_dates"])}
    unit = (WL_METRIC.get(loaded.value_columns[0], loaded.value_columns[0]) if wl
            else "hours outside the comfort band")
    return {"available": bool(tot.get("available")), "reason": tot.get("reason"), "kind": loaded.kind,
            "metric": unit, "fix_date": str(fd)[:10], "fix_date_suggested": suggested, "fix_date_note": note,
            "source_file": loaded.filename, "period_start": loaded.period_start, "period_end": loaded.period_end,
            "total": tot, "sensors": sensors, "series": series,
            "comfort": {"low_f": low_f, "high_f": high_f},
            "rates": {"equipment_kw": rates.equipment_kw, "energy_price_kwh": rates.energy_price_kwh,
                      "waste_share": rates.waste_share, "leak_flow_gpm": rates.leak_flow_gpm,
                      "water_price_per_kgal": rates.water_price_per_kgal},
            "method": ("IPMVP avoided-cost approach: a baseline model fitted on the days before the fix date "
                       + ("(daily metric against cooling and heating degree days, base 65°F) " if not wl else "(baseline daily mean) ")
                       + "predicts the reporting days; savings = adjusted baseline - actual. Model quality and the "
                       "90% savings uncertainty follow ASHRAE Guideline 14.")}
