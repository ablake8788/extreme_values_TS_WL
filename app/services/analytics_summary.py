"""Analytics TS & WL Summary - a performance due diligence of the TS and WL analyses.

The summary has the same sections as the document "Performance due diligence: Extreme & Change
Analytics Lab TS & WL" (info_main/analyses summary), filled from the analyses it is built from:

    1  Summary (scorecard against industry references)
    2  What was tested and how
    3  Speed of TS and WL               (timed now: load, analysis, independent recalculation, costs)
    4  Page loading and responsiveness  (measured in the user's browser: LCP, CLS, longest freeze)
    5  Scale, memory and data volume    (readings, sensors, response size, memory)
    6  Accuracy and detection quality   (recalculation check, flags, schedule hours, alarm load)
    7  Cost and savings figures         (services/cost_savings.py with the [costs] rates)
    8  Reliability, security and maintainability (live checks of this app's settings)
    9  Recommendations                  (from the findings above)
    10 Limits of this review and sources

Sources (any mix, at least one):
    {"type": "current", "kind": "ts"|"wl", "body": <the /api/analyze payload of TS / WL Analysis>}
    {"type": "run", "run_id": <saved history run>}
"""
from __future__ import annotations

import json
import math
import sys
import time
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from app.services import cost_savings as cs

MAX_RUNS = 500                 # saved runs in one summary
RECALC_MAX = 20                # independent recalculation of at most this many series
SAFE_READINGS = 400_000        # about the most one analysis handles on an 8 GB server (due diligence, Dec 2026)
KB_PER_READING_MEMORY = 10.0   # measured: about 10 KB of server memory per reading while analyzing
ALARMS_PER_HOUR_MAX = 12       # EEMUA 191 / ISA-18.2 / IEC 62682: most one operator can manage

REFERENCES = [
    ("How the Core Web Vitals thresholds were defined", "https://web.dev/articles/defining-core-web-vitals-thresholds", "web.dev"),
    ("Website response times", "https://www.nngroup.com/articles/website-response-times/", "Nielsen Norman Group"),
    ("Apdex: measure user satisfaction", "https://docs.newrelic.com/docs/apm/new-relic-apm/apdex/apdex-measure-user-satisfaction/", "New Relic"),
    ("OWASP ASVS 5.0", "https://github.com/OWASP/ASVS", "OWASP"),
    ("ISO/IEC 25010:2023 product quality model", "https://www.iso.org/standard/78176.html", "ISO"),
    ("Evaluating real-time anomaly detection algorithms: the Numenta Anomaly Benchmark",
     "https://arxiv.org/pdf/1510.03336", "Lavin & Ahmad"),
    ("Alarm management by the numbers", "https://www.chemengonline.com/?p=115704",
     "Chemical Engineering (EEMUA 191, ISA-18.2, IEC 62682)"),
    ("Fix a Leak Week 2023", "https://www.epa.gov/node/281409", "EPA WaterSense"),
    ("Water damage statistics", "https://www.thisoldhouse.com/foundations/water-damage-statistics",
     "This Old House (Insurance Information Institute data)"),
    ("Benefits of predictive maintenance", "https://www.ashe.org/pdm?page=10", "ASHE (DOE O&M Best Practices 3.0)"),
]

COST_BENCHMARKS = [
    ("Cost per leak incident", "incident_cost", "${:,.0f}",
     "Average water damage and freezing claim about $15,400 (2019-2023, Insurance Information Institute)",
     "Covers a response visit, not damage. Low for a leak that is not caught early"),
    ("Water lost while wet", "leak_flow_gpm", "{:g} gal/min",
     "An average home's leaks waste nearly 10,000 gal a year (EPA WaterSense)",
     "Reasonable for a running fixture; long wet spells can inflate it"),
    ("Savings share, WL", "wl_avoided_share", "{:.0%} avoided", "No published figure for early leak response",
     "An assumption; state it in reports"),
    ("Savings share, TS", "ts_avoided_share", "{:.0%} of wasted energy avoided",
     "Predictive maintenance saves 8-12% of maintenance cost over a preventive program (DOE O&M Best Practices)",
     "Measures energy, not maintenance cost. The two can be compared, not added"),
]

LIMITS = [
    "Times are measured on the server that made this summary, for one user; network time to the browser is "
    "estimated from the response size.",
    "Page loading is measured in the browser that asked for the summary, on this visit only.",
    "Detection quality is judged from the flags themselves (how many, when, how often); there were no labeled "
    "real failures to score against.",
    "Security and reliability are checked from this app's own settings, not by a penetration test. ASVS and "
    "ISO 25010 are used as checklists, not as a formal audit.",
    "Cost figures use the [costs] rates in config.ini; they are estimates, not invoices.",
]


class SummaryError(ValueError):
    pass


# =============================================================== small helpers
def peak_memory_mb() -> float | None:
    """Peak memory of this server process so far (MB)."""
    try:
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes

            class PMC(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                            ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                            ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]
            c = PMC()
            c.cb = ctypes.sizeof(PMC)
            h = ctypes.windll.kernel32.GetCurrentProcess()
            if ctypes.windll.psapi.GetProcessMemoryInfo(h, ctypes.byref(c), c.cb):
                return round(c.PeakWorkingSetSize / 1048576, 1)
            return None
        import resource
        v = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return round(v / 1048576 if sys.platform == "darwin" else v / 1024, 1)
    except Exception:
        return None


def _day(v) -> date | None:
    if not v:
        return None
    try:
        return pd.Timestamp(v).date()
    except (TypeError, ValueError):
        return None


def _num(v, d=0):
    try:
        f = float(v)
        return f if math.isfinite(f) else d
    except (TypeError, ValueError):
        return d


def _join(values, limit=3) -> str:
    vals = [str(v).strip() for v in dict.fromkeys(values) if v not in (None, "") and str(v).strip()
            and str(v).strip().lower() not in ("nan", "none", "__all__", "all")]
    if len(vals) > limit:
        return ", ".join(vals[:limit]) + f" +{len(vals) - limit} more"
    return ", ".join(vals)


def _secs(t0) -> float:
    return round(time.perf_counter() - t0, 2)


def _response_mb(table: pd.DataFrame) -> float:
    """Size of the analysis response the browser downloads for this table (JSON, uncompressed)."""
    n = len(table)
    if not n:
        return 0.0
    sample = table.head(300)
    try:
        b = len(json.dumps(sample.to_dict("records"), default=str))
    except (TypeError, ValueError):
        b = 830 * len(sample)
    return round(b / len(sample) * n / 1e6, 1)


def _blocks(table: pd.DataFrame) -> list:
    from app.services.report_generator import series_blocks
    return series_blocks(table) or [(0, len(table), "", None)]


# =============================================================== detection quality
def _runs_count(mask: np.ndarray) -> int:
    if not len(mask):
        return 0
    m = mask.astype(bool)
    return int(m[0]) + int(np.sum(m[1:] & ~m[:-1]))


def detection(table: pd.DataFrame, blocks: list | None = None) -> dict:
    """Flags of an analysis judged without labels: share flagged, share at schedule-change hours,
    flag episodes per sensor per day and the alarm load they would give one reviewer."""
    t = table
    n = len(t)
    if not n:
        return {}
    ext = t["ExtremeFlag"].astype(bool).to_numpy() if "ExtremeFlag" in t else np.zeros(n, bool)
    chg = t["AbnormalChangeFlag"].astype(bool).to_numpy() if "AbnormalChangeFlag" in t else np.zeros(n, bool)
    any_flag = ext | chg
    ts = pd.to_datetime(t["Timestamp"], errors="coerce") if "Timestamp" in t else pd.Series([pd.NaT] * n)
    blocks = blocks or [(0, n, "", None)]
    episodes = sum(_runs_count(any_flag[a:b]) for a, b, *_ in blocks)
    days = 0.0
    steps = []
    for a, b, *_ in blocks:
        s = ts.iloc[a:b].dropna()
        if len(s) > 1:
            days += max((s.max() - s.min()).total_seconds() / 86400.0, 1.0)
            d = s.diff().dt.total_seconds().dropna()
            d = d[d > 0]
            if len(d):
                steps.append(float(d.median()))
    sensors = max(len(blocks), 1)
    per_sensor_day = episodes / days if days else None          # days already summed over sensors
    alarm_per_hour = (per_sensor_day * sensors / 24.0) if per_sensor_day is not None else None
    step_min = (float(np.median(steps)) / 60.0) if steps else None
    sched_share, sched_hours = None, []
    if step_min is not None and step_min <= 120 and ext.sum() >= 10 and "Value" in t and ts.notna().any():
        v = pd.to_numeric(t["Value"], errors="coerce")
        hrs = ts.dt.hour
        prof = v.groupby(hrs).mean()
        if len(prof) >= 12:
            jump = (prof - prof.shift(1).fillna(prof.iloc[-1])).abs()     # change into each hour
            sched_hours = sorted(int(h) for h in jump.sort_values(ascending=False).head(2).index)
            near = set()
            for h in sched_hours:            # the hour of the change and the hour before it
                near.update({h, (h - 1) % 24})
            flagged_hours = hrs[ext]
            sched_share = float(flagged_hours.isin(sorted(near)).mean()) if len(flagged_hours) else None
            sched_hours = sorted(near)
    return {
        "readings": n, "sensors": sensors, "days": round(days, 1),
        "extreme_pct": round(100.0 * ext.mean(), 2), "change_pct": round(100.0 * chg.mean(), 2),
        "episodes": episodes, "episodes_per_sensor_day": None if per_sensor_day is None else round(per_sensor_day, 2),
        "alarm_per_hour": None if alarm_per_hour is None else round(alarm_per_hour, 2),
        "schedule_share": None if sched_share is None else round(100.0 * sched_share, 1),
        "schedule_hours": sched_hours, "step_minutes": None if step_min is None else round(step_min, 1),
    }


def _recalc(timestamps, values, result, ext, chg, w) -> tuple[int, int]:
    """(checks that match, checks) of the independent recalculation (services/due_diligence.py)."""
    from app.services.due_diligence import _checks
    calc = _checks(timestamps, values, result, ext, chg, w)[0]
    return sum(1 for c in calc if c.ok), len(calc)


def _wl_extra(df: pd.DataFrame) -> dict:
    """Water leak readings: incidents, leak minutes and how much of it is in very long wet spells."""
    if df is None or df.empty:
        return {}
    lm = pd.to_numeric(df.get("Leak minutes"), errors="coerce").fillna(0)
    inc = pd.to_numeric(df.get("Leak incidents"), errors="coerce").fillna(0)
    lg = pd.to_numeric(df.get("Longest leak (min)"), errors="coerce").fillna(0)
    long_days = lm[lg >= 1440].sum()
    return {"incidents": int(inc.sum()), "leak_minutes": float(lm.sum()),
            "minutes_per_incident": round(float(lm.sum() / inc.sum()), 1) if inc.sum() else None,
            "longest_min": float(lg.max()) if len(lg) else 0.0,
            "long_spell_share": round(100.0 * float(long_days / lm.sum()), 1) if lm.sum() else 0.0}


# =============================================================== measuring the sources
def _file_meta(path, filters) -> dict:
    """Customer / Site / Network Id / Sensor of the chosen rows of an uploaded file."""
    from app.services.data_loader import _filter_mask, _norm, read_table
    try:
        df = read_table(str(path))
        m = _filter_mask(df, filters or None)
        if m is not None:
            df = df[m]
        by = {_norm(c): c for c in df.columns}
        pick = lambda *names: _join(df[by[n]].dropna().unique()[:50] for n in names if n in by) if any(n in by for n in names) else ""
        out = {}
        for key, names in (("customer", ("customer",)), ("site", ("site", "sitename", "location")),
                           ("network_id", ("networkid",)), ("sensor", ("sensorname", "sensor", "sensorid"))):
            col = next((by[n] for n in names if n in by), None)
            out[key] = _join(df[col].dropna().astype(str).unique()[:50]) if col is not None else ""
        return out
    except Exception:
        return {}


def data_range(path, ts_col=None, filters=None) -> tuple[str, str] | None:
    """(first day, last day) of the chosen rows of an uploaded file - said when a period has no readings."""
    from app.services.data_loader import _filter_mask, read_table
    try:
        df = read_table(str(path))
        m = _filter_mask(df, filters or None)
        if m is not None:
            df = df[m]
        col = ts_col if ts_col in df.columns else next((c for c in df.columns if "date" in str(c).lower()
                                                        or "time" in str(c).lower()), None)
        ts = pd.to_datetime(df[col], errors="coerce").dropna() if col is not None else pd.Series(dtype="datetime64[ns]")
        return (str(ts.min())[:10], str(ts.max())[:10]) if len(ts) else None
    except Exception:
        return None


def measure_current(body: dict, kind: str, start=None, end=None) -> dict:
    """A TS / WL Analysis of this session (its /api/analyze payload), measured again now."""
    from app.routes import api
    from app.services.data_loader import DataLoadError, last_series_groups
    from app.services.extreme_change_engine import run_analysis as engine_run

    body = dict(body or {})
    if start:
        body["date_from"] = str(start)
    if end:
        body["date_to"] = str(end)
    path = api._resolve_path(body.get("token", ""))
    if not path:
        raise SummaryError(f"The {kind.upper()} analysis of this session has expired (the app was restarted or the "
                           "file is older than 24 hours). Run it again, or use saved runs.")
    value_column = str(body.get("value_column") or "")
    t0 = time.perf_counter()
    try:
        timestamps, values, ext, chg, w, _ = api._load_series_and_params(body)
    except DataLoadError as exc:
        rng = data_range(path, body.get("timestamp_column"), body.get("filters"))
        raise SummaryError(f"{kind.upper()} analysis ({api._original_name(body, Path(str(path)).name)}): {exc}"
                           + (f" Its data runs from {rng[0]} to {rng[1]}." if rng else "")) from exc
    groups = list(last_series_groups() or [])
    load_s = _secs(t0)
    t0 = time.perf_counter()
    result = api.run_analysis(timestamps, values, ext, chg, w, gap_times=api._gap_times())
    analysis_s = _secs(t0)
    table = result.table
    blocks = _blocks(table)
    # independent recalculation: one series, or the first sensors of a multi-sensor analysis
    t0 = time.perf_counter()
    ok = total = checked = 0
    try:
        if len(blocks) <= 1 or not groups or len(groups) != len(values):
            ok, total = _recalc(timestamps, values, result, ext, chg, w)
            checked = 1
        else:
            ts_all = pd.Series(list(timestamps))
            va = np.asarray(values, float)
            ga = np.asarray(groups, dtype=object)
            for g in list(dict.fromkeys(groups))[:RECALC_MAX]:
                m = ga == g
                tsg, vg = list(ts_all[m]), list(va[m])
                if len(vg) < 5:
                    continue
                rg = engine_run(tsg, vg, ext, chg, w)
                a, b = _recalc(tsg, vg, rg, ext, chg, w)
                ok, total, checked = ok + a, total + b, checked + 1
    except Exception:
        ok = total = 0
    recalc_s = _secs(t0)
    t0 = time.perf_counter()
    cost = None
    try:
        rates = cs.CostRates.from_settings()
        if cs.kind_of(value_column) == "wl":
            from app.routes.costs import _compute
            cost, _ = _compute(body)
        else:
            cost = cs.ts_costs(table, value_column, rates, None if len(blocks) <= 1 else blocks)
    except Exception as exc:
        cost = {"error": str(exc)}
    cost_s = _secs(t0)
    ai = {}
    try:                                    # AI anomaly score (services/ai_anomaly.py)
        from app.services import ai_anomaly
        ai = ai_anomaly.summary_row(ai_anomaly.analyze(table, kind)) if ai_anomaly.wanted(body) else {}
    except Exception as exc:  # noqa: BLE001
        ai = {"error": str(exc)}
    meta = _file_meta(path, body.get("filters"))
    wl = {}
    if kind == "wl":
        try:
            from app.services.data_loader import _filter_mask, read_table
            df = read_table(str(path))
            m = _filter_mask(df, body.get("filters") or None)
            wl = _wl_extra(df[m] if m is not None else df)
        except Exception:
            wl = {}
    name = api._original_name(body, Path(str(path)).name)
    ts = pd.to_datetime(table["Timestamp"], errors="coerce") if "Timestamp" in table else pd.Series(dtype="datetime64[ns]")
    return {
        "type": "current", "kind": kind, "label": f"{kind.upper()} Analysis (this session)",
        "file": name, "value_column": value_column, "method": getattr(ext, "baseline_method", ""),
        "customer": meta.get("customer", ""), "site": meta.get("site", ""), "network_id": meta.get("network_id", ""),
        "sensor_names": meta.get("sensor", ""),
        "readings": int(len(table)), "sensors": len(blocks),
        "first": None if ts.dropna().empty else str(ts.min())[:19], "last": None if ts.dropna().empty else str(ts.max())[:19],
        "timings": {"load_s": load_s, "analysis_s": analysis_s, "recalc_s": recalc_s, "cost_s": cost_s},
        "recalc": {"ok": ok, "total": total, "series": checked},
        "detection": detection(table, blocks),
        "response_mb": _current_response_mb(result, blocks),
        "cost": _cost_short(cost), "wl": wl, "ai": ai,
    }


def _current_response_mb(result, blocks) -> float:
    """What the page downloads: the whole table, or one sensor at a time in large-result mode (api._is_large)."""
    from app.routes import api
    table = result.table
    try:
        if api._is_large(result) and len(blocks) > 1:
            a, b = max(((x[0], x[1]) for x in blocks), key=lambda x: x[1] - x[0])
            return _response_mb(table.iloc[a:b])
    except Exception:
        pass
    return _response_mb(table)


def _cost_short(c) -> dict:
    if not c:
        return {}
    if c.get("error"):
        return {"error": c["error"]}
    t = c.get("totals") or {}
    keep = ("total", "per_year", "savings_per_year", "incidents", "leak_minutes", "gallons", "abnormal_hours",
            "kwh", "sensors", "repeat_sensors")
    return {"kind": c.get("kind"), "period_start": c.get("period_start"), "period_end": c.get("period_end"),
            "days": c.get("days"), "basis": c.get("basis"), "rules": c.get("rules"),
            **{k: t.get(k) for k in keep if k in t}}


def measure_runs(run_ids: list, start=None, end=None) -> list[dict]:
    """Saved history runs, grouped by kind (TS / WL): loaded from the database, analyzed again with their
    saved parameters (timed), checked and costed."""
    from app.routes.api import params_from
    from app.services import history_reader as hr
    from app.services.extreme_change_engine import run_analysis as engine_run

    ids = [int(r) for r in dict.fromkeys(run_ids or []) if str(r).strip().lstrip("-").isdigit()][:MAX_RUNS]
    groups: dict[str, dict] = {}
    v12 = hr.schema_v12()
    a, b = _day(start), _day(end)
    b_excl = (pd.Timestamp(b) + pd.Timedelta(days=1)).date() if b else None
    for rid in ids:
        info = hr.run_info(rid, v12)
        kind = cs.kind_of(info.get("ValueColumn") or "")
        g = groups.setdefault(kind, {
            "type": "runs", "kind": kind, "run_ids": [], "files": [], "value_columns": [], "methods": [],
            "customers": [], "sites": [], "networks": [], "sensor_names": [], "readings": 0, "sensors": 0,
            "first": None, "last": None, "timings": {"load_s": 0.0, "analysis_s": 0.0, "recalc_s": 0.0, "cost_s": 0.0},
            "recalc": {"ok": 0, "total": 0, "series": 0}, "_tables": [], "response_mb": 0.0, "_costs": [], "_wl": []})
        g["run_ids"].append(rid)
        g["files"].append(info.get("FileName"))
        g["value_columns"].append(info.get("ValueColumn"))
        p = info.get("ParametersJson") or {}
        g["methods"].append(p.get("baseline_method") or "")
        g["customers"].append(info.get("Customer"))
        g["sites"].append(info.get("SiteName"))
        g["networks"].append(info.get("NetworkId"))
        g["sensor_names"].append(info.get("SensorExternalId") or info.get("ChannelName"))
        t0 = time.perf_counter()
        t = hr.load_table(rid, a, b_excl)
        g["timings"]["load_s"] += _secs(t0)
        if t.empty:
            continue
        g["readings"] += len(t)
        g["sensors"] += 1
        ts = pd.to_datetime(t["Timestamp"], errors="coerce").dropna()
        if len(ts):
            g["first"] = min(filter(None, [g["first"], str(ts.min())[:19]]))
            g["last"] = max(filter(None, [g["last"], str(ts.max())[:19]]))
        try:
            ext, chg, w = params_from(dict(p, max_gap_minutes=0))
            tsl, vl = list(t["Timestamp"]), list(pd.to_numeric(t["Value"], errors="coerce").fillna(0.0))
            t0 = time.perf_counter()
            res = engine_run(tsl, vl, ext, chg, w)
            g["timings"]["analysis_s"] += _secs(t0)
            if g["recalc"]["series"] < RECALC_MAX and len(vl) >= 5:
                t0 = time.perf_counter()
                ok, tot = _recalc(tsl, vl, res, ext, chg, w)
                g["timings"]["recalc_s"] += _secs(t0)
                g["recalc"]["ok"] += ok
                g["recalc"]["total"] += tot
                g["recalc"]["series"] += 1
        except Exception:
            pass
        g["_tables"].append(t)
        g.setdefault("_ai_labels", []).append((len(t), " - ".join(str(x) for x in (
            info.get("SiteName"), info.get("SensorExternalId") or info.get("ChannelName")) if x) or f"Run {rid}"))
        g["response_mb"] += _response_mb(t)
        t0 = time.perf_counter()
        try:
            c = hr.cost_analysis(rid, a, b_excl)
            g["_costs"].append(c)
            if kind == "wl":
                g["_wl"].append({"incidents": c.get("totals", {}).get("incidents", 0),
                                 "leak_minutes": c.get("totals", {}).get("leak_minutes", 0)})
        except Exception:
            pass
        g["timings"]["cost_s"] += _secs(t0)
    out = []
    for kind, g in groups.items():
        tables = g.pop("_tables")
        if tables:
            big = pd.concat(tables, ignore_index=True)
            at, blocks = 0, []
            for t in tables:
                blocks.append((at, at + len(t), "", None))
                at += len(t)
            g["detection"] = detection(big, blocks)
            try:                            # AI anomaly score over all the runs of this kind
                from app.services import ai_anomaly
                g["ai"] = ai_anomaly.summary_row(ai_anomaly.analyze(big, kind, labels=g.get("_ai_labels")))
            except Exception as exc:  # noqa: BLE001
                g["ai"] = {"error": str(exc)}
        else:
            g["detection"] = {}
        g.pop("_ai_labels", None)
        costs = g.pop("_costs")
        g["cost"] = _sum_costs(costs, kind)
        wl = g.pop("_wl")
        g["wl"] = {"incidents": int(sum(_num(x.get("incidents")) for x in wl)),
                   "leak_minutes": float(sum(_num(x.get("leak_minutes")) for x in wl))} if kind == "wl" else {}
        g["timings"] = {k: round(v, 2) for k, v in g["timings"].items()}
        g["response_mb"] = round(g["response_mb"], 1)
        n = len(g["run_ids"])
        g["label"] = f"{kind.upper()} saved run{'s' if n != 1 else ''} ({n})"
        g["file"] = _join(g.pop("files"))
        g["value_column"] = _join(g.pop("value_columns"))
        g["method"] = _join(g.pop("methods"))
        g["customer"] = _join(g.pop("customers"))
        g["site"] = _join(g.pop("sites"))
        g["network_id"] = _join(g.pop("networks"))
        g["sensor_names"] = _join(g.pop("sensor_names"))
        out.append(g)
    return out


def _sum_costs(costs: list, kind: str) -> dict:
    if not costs:
        return {}
    keys = ("total", "per_year", "savings_per_year", "incidents", "leak_minutes", "gallons", "abnormal_hours", "kwh")
    tot = {k: 0.0 for k in keys}
    for c in costs:
        for k in keys:
            tot[k] += _num((c.get("totals") or {}).get(k))
    starts = [c.get("period_start") for c in costs if c.get("period_start")]
    ends = [c.get("period_end") for c in costs if c.get("period_end")]
    return {"kind": kind, "period_start": min(starts) if starts else None, "period_end": max(ends) if ends else None,
            "basis": cs.combine_basis([c.get("basis") for c in costs]),
            "rules": cs.combine_rules([c.get("rules") for c in costs]),
            **{k: round(v, 2) for k, v in tot.items() if v}}


# =============================================================== this app's own settings
def app_checks(app) -> dict:
    """Live checks of the protections this app runs with (server mode, password, limits, headers)."""
    from app.server_settings import load_settings
    mode = app.config.get("APP_MODE", "local")
    try:
        s = load_settings()
    except Exception:
        s = None
    headers = {}
    try:
        with app.test_client() as c:
            headers = dict(c.get("/login" if mode == "server" else "/").headers)
    except Exception:
        headers = {}
    h = {k.lower(): v for k, v in headers.items()}
    server = mode == "server"
    hist_on = False
    try:
        from app.services.history_db import load_history_settings
        hist_on = bool(load_history_settings().enabled)
    except Exception:
        pass
    in_place, gaps = [], []

    def ctl(ok, good, gap, standard, risk, fix):
        if ok:
            in_place.append(good)
        else:
            gaps.append({"gap": gap, "standard": standard, "risk": risk, "fix": fix})

    if server:
        in_place.append("Every page and API call needs a login (server mode); repeated wrong passwords lock the address out.")
        ctl(bool(s and s.password_hash), "The server password is stored as a hash.",
            "Plain-text password in use (no password_hash)", "ASVS: credential storage",
            "Password readable by anyone who can read the config", "Set [server] password_hash and remove password")
        gaps.append({"gap": "One shared password; every action is recorded as one user",
                     "standard": "ASVS: individual accounts and accountability",
                     "risk": "No way to tell who ran or deleted what", "fix": "Per-user accounts"})
    else:
        in_place.append("Desktop (local) mode: the app listens on this PC only; the server checks apply once deployed.")
    if server:                                           # browser security headers matter on the public server
        ctl("strict-transport-security" in h, "HSTS header set.",
            "No HSTS header", "ASVS: HTTP security headers", "Browsers may connect over plain HTTP", "Set HSTS in server mode")
        ctl("x-content-type-options" in h, "X-Content-Type-Options header set.",
            "No X-Content-Type-Options header", "ASVS: HTTP security headers", "MIME sniffing", "Add nosniff")
        ctl("x-frame-options" in h or "content-security-policy" in h, "Frame protection header set.",
            "No frame protection", "ASVS: HTTP security headers", "Clickjacking", "Add X-Frame-Options")
        ctl("content-security-policy" in h, "Content-Security-Policy header set.",
            "No Content-Security-Policy header", "ASVS: browser security headers",
            "Weaker protection if a script injection is ever found",
            "Add a CSP that allows only the app's own scripts and the chart library")
    limit = app.config.get("MAX_CONTENT_LENGTH")
    ctl(bool(limit), f"Upload size limit enforced ({(limit or 0) / 1048576:.0f} MB).",
        "Upload size limit not enforced", "ISO 25010 reliability (fault tolerance)",
        "One very large upload can use all of the server's memory", "Set MAX_CONTENT_LENGTH from max_upload_mb")
    ctl(hist_on, "History database switched on: runs and summaries can be saved and compared.",
        "History database off", "ISO 25010 maintainability (analysability)",
        "Runs and summaries cannot be kept or compared", "Set [history] enabled = true")
    in_place.append("Uploaded files are deleted after 24 hours.")
    try:
        from app.services.history_writer import build_info
        bi = build_info()
    except Exception:
        bi = {}
    return {"mode": mode, "in_place": in_place, "gaps": gaps, "build": bi.get("build"), "version": bi.get("version"),
            "commit": bi.get("commit") or bi.get("git")}


# =============================================================== the summary
def _rate_time(t):
    return "Meets" if t <= 3 else "Close" if t <= 10 else "Below"


def _worst(ratings):
    order = {"Below": 0, "Close": 1, "Meets": 2}
    r = [x for x in ratings if x in order]
    return min(r, key=lambda x: order[x]) if r else "Not measured"


def _fmt_s(v) -> str:
    return "-" if v is None else f"{v:,.2f} s"


def _money(v) -> str:
    return "-" if v in (None, "") else f"${_num(v):,.0f}"


def build_summary(sources: list, *, start=None, end=None, description: str = "", client: dict | None = None,
                  app=None, generated_by: str = "", left_out: list | None = None) -> dict:
    """sources: measured sources (measure_current / measure_runs). Returns the whole summary as data.
    left_out: why a chosen source is not in the report (e.g. no readings in the period)."""
    left_out = list(left_out or [])
    if not sources:
        raise SummaryError("Choose at least one analysis: the current TS / WL analysis or saved runs.")
    client = client or {}
    checks = app_checks(app) if app is not None else {"in_place": [], "gaps": [], "mode": "local"}
    now = datetime.now()
    customer = _join([s.get("customer") for s in sources])
    site = _join([s.get("site") for s in sources])
    network = _join([s.get("network_id") for s in sources])
    readings = sum(int(s.get("readings") or 0) for s in sources)
    sensors = sum(int(s.get("sensors") or 0) for s in sources)
    kinds = sorted({s["kind"] for s in sources})
    period = (str(_day(start) or min(filter(None, [s.get("first") for s in sources]), default="") or "")[:10],
              str(_day(end) or max(filter(None, [s.get("last") for s in sources]), default="") or "")[:10])

    # ---- 3 speed
    speed_rows, step_max = [], 0.0
    for s in sources:
        t = s["timings"]
        speed_rows.append({"case": s["label"], "readings": s["readings"], "sensors": s["sensors"],
                           "load_s": t["load_s"], "analysis_s": t["analysis_s"], "recalc_s": t["recalc_s"],
                           "cost_s": t["cost_s"]})
        step_max = max(step_max, t["load_s"], t["analysis_s"], t["cost_s"])
    speed_rating = _rate_time(step_max)
    slow = [r for r in speed_rows if max(r["load_s"], r["analysis_s"], r["cost_s"]) > 10]

    # ---- 4 page loading (browser of the person who made the summary)
    lcp, cls, lt, inp = (client.get("lcp_ms"), client.get("cls"), client.get("longest_task_ms"), client.get("inp_ms"))
    page_rows = []
    if lcp is not None:
        page_rows.append({"measure": "Largest Contentful Paint (LCP)", "threshold": "<= 2.5 s", "value": f"{_num(lcp) / 1000:.2f} s",
                          "rating": "Meets" if _num(lcp) <= 2500 else "Close" if _num(lcp) <= 4000 else "Below"})
    if cls is not None:
        page_rows.append({"measure": "Cumulative Layout Shift (CLS)", "threshold": "<= 0.1", "value": f"{_num(cls):.3f}",
                          "rating": "Meets" if _num(cls) <= 0.1 else "Close" if _num(cls) <= 0.25 else "Below"})
    if inp is not None:
        page_rows.append({"measure": "Slowest click response (INP)", "threshold": "<= 200 ms", "value": f"{_num(inp):,.0f} ms",
                          "rating": "Meets" if _num(inp) <= 200 else "Close" if _num(inp) <= 500 else "Below"})
    if lt is not None:
        page_rows.append({"measure": "Longest freeze on this page", "threshold": "<= 200 ms (INP)", "value": f"{_num(lt):,.0f} ms",
                          "rating": "Meets" if _num(lt) <= 200 else "Close" if _num(lt) <= 500 else "Below"})
    if client.get("page_kb") is not None:
        page_rows.append({"measure": "Page weight and requests", "threshold": "(no fixed threshold)",
                          "value": f"{_num(client.get('page_kb')):,.0f} KB, {int(_num(client.get('requests')))} requests",
                          "rating": "-"})
    page_rating = _worst([r["rating"] for r in page_rows])

    # ---- 5 scale
    scale_rows = []
    for s in sources:
        mem_gb = round(0.5 + s["readings"] * KB_PER_READING_MEMORY / 1048576, 1) if s["type"] == "current" else None
        mb = s.get("response_mb") or 0.0
        res = ("OK" if s["readings"] <= SAFE_READINGS * 0.5 else "OK, near the limit" if s["readings"] <= SAFE_READINGS
               else "Over the safe limit")
        scale_rows.append({"case": s["label"], "readings": s["readings"], "sensors": s["sensors"], "response_mb": mb,
                           "download_s_50": round(mb * 8 / 50, 1), "memory_gb": mem_gb, "result": res})
    biggest = max((s["readings"] for s in sources if s["type"] == "current"), default=0)
    biggest_mb = max((r["response_mb"] for r in scale_rows), default=0)
    scale_rating = ("Below" if biggest > SAFE_READINGS or biggest_mb > 100 else
                    "Close" if biggest > SAFE_READINGS * 0.5 or biggest_mb > 25 else "Meets")
    peak = peak_memory_mb()

    # ---- 6 accuracy and detection
    rc_ok = sum(s["recalc"]["ok"] for s in sources)
    rc_tot = sum(s["recalc"]["total"] for s in sources)
    rc_series = sum(s["recalc"]["series"] for s in sources)
    acc_rating = "Not measured" if not rc_tot else "Meets" if rc_ok == rc_tot else "Below"
    det_rows, det_ratings, det_notes = [], [], []
    for s in sources:
        d = s.get("detection") or {}
        if not d:
            continue
        method = (s.get("method") or "").lower()
        ext_pct = d.get("extreme_pct") or 0
        sched = d.get("schedule_share")
        r = "Meets" if ext_pct <= 3 and (sched is None or sched <= 50) else "Close" if ext_pct <= 8 else "Below"
        if "mad" in method.split(", "):
            r = "Below"
            det_notes.append(f"{s['label']}: MAD measures each reading against the median of all earlier readings but takes "
                             "the spread from only the last readings in the window; on scheduled equipment that flags "
                             "most normal readings. Use another method until it is fixed.")
        if sched is not None and sched > 50:
            det_notes.append(f"{s['label']}: {sched:.0f}% of the extreme flags fall in the hours the building schedule "
                             f"switches ({', '.join(f'{h:02d}:00' for h in d.get('schedule_hours') or [])}). "
                             "The Same-time method compares each reading with the same time on other days and avoids most of them.")
        aph = d.get("alarm_per_hour")
        if aph is not None and aph > ALARMS_PER_HOUR_MAX:
            r = _worst([r, "Close"])
            det_notes.append(f"{s['label']}: about {aph:,.1f} flag episodes an hour across {d.get('sensors')} sensors, above "
                             f"the {ALARMS_PER_HOUR_MAX} an hour that alarm-management standards treat as the most one person can manage.")
        det_ratings.append(r)
        det_rows.append({"case": s["label"], "method": s.get("method") or "-", "extreme_pct": ext_pct,
                         "change_pct": d.get("change_pct"), "schedule_share": sched,
                         "episodes_per_sensor_day": d.get("episodes_per_sensor_day"), "alarm_per_hour": aph, "rating": r})
    det_rating = _worst(det_ratings)

    # ---- 7 costs
    rates = cs.CostRates.from_settings()
    cost_rows, cost_notes = [], []
    for s in sources:
        c = s.get("cost") or {}
        if not c or c.get("error"):
            cost_rows.append({"case": s["label"], "kind": s["kind"].upper(), "period": "-", "measure": c.get("error", "not available"),
                              "total": None, "per_year": None, "savings_per_year": None})
            continue
        measure = (f"{int(_num(c.get('incidents'))):,} incidents, {_num(c.get('leak_minutes')):,.0f} leak minutes"
                   if s["kind"] == "wl" else f"{_num(c.get('abnormal_hours')):,.0f} abnormal hours, {_num(c.get('kwh')):,.0f} kWh")
        cost_rows.append({"case": s["label"], "kind": s["kind"].upper(),
                          "period": f"{str(c.get('period_start') or '')[:10]} to {str(c.get('period_end') or '')[:10]}",
                          "measure": measure, "total": c.get("total"), "per_year": c.get("per_year"),
                          "savings_per_year": c.get("savings_per_year")})
        w = s.get("wl") or {}
        if w.get("long_spell_share") and w["long_spell_share"] > 20:
            cost_notes.append(f"{s['label']}: {w['long_spell_share']:.0f}% of the leak minutes are on days with a wet spell "
                              f"of 24 hours or more (longest {w.get('longest_min', 0) / 1440:,.1f} days). The model assumes water "
                              "flows for the whole time a sensor is wet, so a sensor left wet can inflate the gallons; cap the "
                              "minutes per incident or check those sensors.")
    cost_basis = []                         # how each source's yearly cost is calculated, and the counting rules
    from app.services import cost_section as csec
    for s in sources:
        c = s.get("cost") or {}
        if c and not c.get("error") and c.get("basis"):
            res = {"kind": s["kind"], "basis": c["basis"], "rules": c.get("rules")}
            head, rows, note = csec.rules_table(res)
            _, nrows, _ = csec.rules_table(res, numbers=True)
            cost_basis.append({"case": s["label"], "kind": s["kind"], "lines": csec.basis_lines(res),
                               "rules_head": head, "rules": rows, "rules_numbers": nrows, "rules_note": note})
    cost_history = []                       # the site's cost history from the saved runs (ta.CostResult)
    try:
        from app.services.cost_results import site_history
        for s in sources:
            site_one = (s.get("site") or "").strip()
            if site_one and "," not in site_one and "+" not in site_one \
                    and not any(h["site"] == site_one and h["kind"] == s["kind"] for h in cost_history):
                rows_h = site_history(site_one, s["kind"])
                if rows_h:
                    cost_history.append({"site": site_one, "kind": s["kind"], "rows": rows_h})
    except Exception:  # noqa: BLE001
        cost_history = []
    bench = []
    rd = rates.__dict__
    for label, key, fmt, ref, assess in COST_BENCHMARKS:
        bench.append({"default": label, "value": fmt.format(_num(rd.get(key))), "reference": ref, "assessment": assess})
    total_saving = sum(_num(r.get("savings_per_year")) for r in cost_rows)
    cost_rating = "Close" if cost_notes or _num(rd.get("incident_cost")) < 1000 else "Meets"

    # ---- 8 reliability / security
    gaps = checks["gaps"]
    sec_rating = "Meets" if not gaps else "Close" if len(gaps) <= 2 else "Below"

    # ---- 1 scorecard
    def measured_speed():
        parts = [f"{r['case']}: analysis {r['analysis_s']:.2f} s, load {r['load_s']:.2f} s, costs {r['cost_s']:.2f} s"
                 for r in speed_rows]
        return "; ".join(parts)
    score = [
        {"area": "Speed of the analyses", "reference": "Nielsen: under 1 s keeps flow, 10 s holds attention",
         "measured": measured_speed(), "rating": speed_rating},
        {"area": "Page loading and responsiveness", "reference": "Core Web Vitals: LCP <= 2.5 s, INP <= 200 ms, CLS <= 0.1",
         "measured": "; ".join(f"{r['measure']} {r['value']}" for r in page_rows if r["rating"] != "-") or "Not measured (no browser figures)",
         "rating": page_rating},
        {"area": "Data volume and memory", "reference": "Should degrade gracefully, not crash",
         "measured": f"{readings:,} readings from {sensors:,} sensor series; largest response {biggest_mb:,.1f} MB"
                     + (f"; server peak memory {peak:,.0f} MB" if peak else ""), "rating": scale_rating},
        {"area": "Calculation accuracy", "reference": "Results reproducible by an independent check",
         "measured": (f"{rc_ok} of {rc_tot} recalculation checks match on {rc_series} series" if rc_tot else "Not checked"),
         "rating": acc_rating},
        {"area": "Detection quality", "reference": "EEMUA 191 / ISA-18.2 alarm load; NAB (few false positives)",
         "measured": "; ".join(f"{r['case']}: {r['extreme_pct']:.1f}% flagged" for r in det_rows) or "No flags data",
         "rating": det_rating},
        {"area": "Cost and savings model", "reference": "EPA WaterSense, Insurance Information Institute, DOE O&M guide",
         "measured": f"Estimated savings ${total_saving:,.0f} a year; ${_num(rd.get('incident_cost')):,.0f} per incident "
                     "vs about $15,400 average water damage claim", "rating": cost_rating},
        {"area": "Security and reliability", "reference": "OWASP ASVS 5.0 Level 1; ISO/IEC 25010",
         "measured": f"{len(checks['in_place'])} controls in place, {len(gaps)} gap{'s' if len(gaps) != 1 else ''}"
                     + (f" ({checks['mode']} mode)" if checks.get("mode") else ""), "rating": sec_rating},
    ]
    below = [x["area"].lower() for x in score if x["rating"] == "Below"]
    close = [x["area"].lower() for x in score if x["rating"] == "Close"]
    meets = [x["area"].lower() for x in score if x["rating"] == "Meets"]
    what = " and ".join(k.upper() for k in kinds)
    lead = (f"This {what} summary covers {readings:,} readings from {sensors:,} sensor series"
            + (f" for {customer}" if customer else "") + (f", {site}" if site else "")
            + (f" ({period[0]} to {period[1]})" if period[0] else "") + ". ")
    if below:
        lead += f"It falls short of the industry references on {', '.join(below)}"
        lead += (f", is close on {', '.join(close)}" if close else "") + "."
    elif close:
        lead += f"It meets the industry references on {len(meets)} areas and is close on {', '.join(close)}."
    else:
        lead += "It meets the industry references in every area measured."
    lead += f" The analyses run in at most {step_max:,.1f} s per step"
    lead += (f", and {rc_ok} of {rc_tot} independent recalculation checks match." if rc_tot else ".")

    tested = [
        f"Sources: " + "; ".join(f"{s['label']} - {s.get('file') or '-'}, {s.get('value_column') or '-'}" for s in sources) + ".",
        f"Customer: {customer or '-'}; site: {site or '-'}; Network Id: {network or '-'}.",
        f"Report period: {period[0] or 'all data'} to {period[1] or 'all data'}.",
        "Speed: each source was loaded and analyzed again on this server with its own parameters, timed step by step "
        "(load, analysis, independent recalculation, cost and savings).",
        "Accuracy: an independent recalculation (services/due_diligence.py) was compared with the engine's results"
        + (f" on {rc_series} series" if rc_series else "") + ".",
        "Detection: share of readings flagged, flags at the hours the schedule changes, flag episodes per sensor per day, "
        "and the alarm load they would give one reviewer.",
        "Page loading: Core Web Vitals measured in the browser that asked for this summary.",
        "Security and reliability: live checks of this app's settings and response headers.",
    ] + [f"Left out: {x}" for x in left_out]
    tested_text = (f"{len(sources)} source{'s' if len(sources) != 1 else ''} ({', '.join(s['label'] for s in sources)}), "
                   f"{readings:,} readings, {sensors:,} sensor series, re-analyzed and timed on this server; independent "
                   "recalculation, detection quality, costs, browser Core Web Vitals and security settings checked.")

    # ---- 9 recommendations
    recs = []
    if slow:
        recs.append(("Speed up the slowest steps",
                     "; ".join(f"{r['case']} takes over 10 s" for r in slow)
                     + ". Split the analysis by site or sensor group, or use a longer time step."))
    if scale_rating != "Meets":
        recs.append(("Shrink what is sent to the browser and cap very large analyses",
                     f"The largest response is about {biggest_mb:,.0f} MB uncompressed. Turn on gzip (about 6x smaller), "
                     f"send only the fields the page shows, and keep one analysis under about {SAFE_READINGS:,} readings."))
    for s in [x for x in sources if x["readings"] > SAFE_READINGS]:
        recs.append((f"Split {s['label']}", f"{s['readings']:,} readings is over the safe limit of {SAFE_READINGS:,} for one "
                                             "analysis; the server can run out of memory."))
    for n in det_notes:
        recs.append(("Reduce false flags", n))
    if acc_rating == "Below":
        recs.append(("Investigate the recalculation differences",
                     f"{rc_tot - rc_ok} of {rc_tot} checks differ: open the Due diligence report of these analyses."))
    for n in cost_notes:
        recs.append(("Tighten the water leak cost estimate", n))
    if _num(rd.get("incident_cost")) < 1000:
        recs.append(("Add a damage-avoided scenario",
                     "Show, as a clearly marked scenario, the value of a leak caught early against the about $15,400 "
                     "average water damage claim."))
    for g in gaps:
        recs.append((g["fix"], f"{g['gap']} ({g['standard']}): {g['risk']}."))
    if not page_rows:
        recs.append(("Measure the live site", "No browser figures were sent with this summary; open the summary tab "
                                              "on the live site and generate it there."))
    recommendations = [{"title": a, "text": b} for a, b in recs[:15]]

    sections = {
        "speed_lead": (f"The slowest step took {step_max:,.2f} s" + (", within the 10-second attention limit" if step_max <= 10
                       else ", over the 10-second attention limit") + ". The reference is Nielsen's three limits: 0.1 s feels "
                       "instant, 1 s keeps the user's flow, 10 s is the most a user will wait while staying on the task. "
                       "Apdex with T = 2 s for an analytics tool rates a request frustrated above 8 s."),
        "page_lead": ("Measured in the browser that asked for this summary. Google rates a page good when, at the 75th "
                      "percentile of visits, LCP is at most 2.5 s, INP at most 200 ms and CLS at most 0.1."
                      if page_rows else "No browser figures were sent with this summary."),
        "scale_lead": (f"These sources hold {readings:,} readings; the largest analysis response is about "
                       f"{biggest_mb:,.1f} MB before compression. Server memory grows by about {KB_PER_READING_MEMORY:.0f} KB "
                       f"per reading while analyzing, so one analysis should stay under about {SAFE_READINGS:,} readings "
                       "on an 8 GB server."),
        "accuracy_lead": (f"{rc_ok} of {rc_tot} independent recalculation checks match the engine's results on "
                          f"{rc_series} series." if rc_tot else "The independent recalculation could not be run on these sources."),
        "cost_lead": (f"Estimated cost and savings with the [costs] rates: savings of about ${total_saving:,.0f} a year "
                      "if the causes are fixed. All defaults are in config.ini [costs] and can be changed on the cost panels."),
        "security_lead": (f"{len(checks['in_place'])} protections are in place and {len(gaps)} gap{'s are' if len(gaps) != 1 else ' is'} "
                          f"open ({checks.get('mode', 'local')} mode). The references are OWASP ASVS 5.0 Level 1 and "
                          "the nine product-quality characteristics of ISO/IEC 25010:2023."),
    }

    # ---- executive view (C-level page): verdict, key figures, risks, top actions
    n_below, n_close = len(below), len(close)
    if n_below:
        verdict, verdict_level = "Action needed", "Below"
    elif n_close:
        verdict, verdict_level = "On track, with improvements", "Close"
    else:
        verdict, verdict_level = "Meets industry standards", "Meets"
    cost_year = sum(_num(r.get("per_year")) for r in cost_rows)
    exec_view = {
        "verdict": verdict, "verdict_level": verdict_level,
        "headline": (f"{what} analytics {'meet' if not (n_below or n_close) else 'need attention in'} "
                     + ("every area measured" if not (n_below or n_close) else
                        f"{n_below + n_close} of {len(score)} areas") + "."),
        "kpis": [
            {"label": "Overall rating", "value": verdict},
            {"label": "Estimated savings a year", "value": f"${total_saving:,.0f}"},
            {"label": "Estimated cost a year (as is)", "value": f"${cost_year:,.0f}"},
            {"label": "Readings analyzed", "value": f"{readings:,}"},
            {"label": "Sensor series", "value": f"{sensors:,}"},
            {"label": "Areas needing action", "value": f"{n_below + n_close} of {len(score)}"},
        ],
        "risks": [f"{x['area']}: {x['measured']}" for x in score if x["rating"] == "Below"][:4],
        "actions": recommendations[:3],
        "cost_chart": [{"case": r["case"], "per_year": _num(r.get("per_year")), "savings": _num(r.get("savings_per_year"))}
                       for r in cost_rows if r.get("per_year") is not None],
    }

    return {
        "title": "Analytics TS & WL Summary",
        "exec": exec_view,
        "subtitle": " - ".join(x for x in (customer, site) if x) or what,
        "generated_at": now.strftime("%Y-%m-%d %H:%M"), "generated_by": generated_by,
        "period_start": period[0], "period_end": period[1], "description": (description or "").strip()[:500],
        "customer": customer, "site": site, "network_id": network, "kinds": kinds,
        "readings": readings, "sensors": sensors, "ts_sources": sum(1 for s in sources if s["kind"] == "ts"),
        "wl_sources": sum(1 for s in sources if s["kind"] == "wl"),
        "lead": lead, "summary_text": lead, "tested_text": tested_text, "scorecard": score, "tested": tested,
        "speed_rows": speed_rows, "page_rows": page_rows, "scale_rows": scale_rows, "peak_memory_mb": peak,
        "accuracy": {"ok": rc_ok, "total": rc_tot, "series": rc_series}, "detection_rows": det_rows,
        "detection_notes": det_notes, "cost_rows": cost_rows, "cost_notes": cost_notes, "cost_benchmarks": bench,
        "cost_history": cost_history, "cost_basis": cost_basis,
        "ai_anomaly": [dict(s_["ai"], case=s_["label"]) for s_ in sources if s_.get("ai")],
        "rates": dict(rd), "security": checks, "recommendations": recommendations, "limits": LIMITS,
        "references": [{"title": a, "url": b, "source": c} for a, b, c in REFERENCES], "sections": sections,
        "ratings": {x["area"]: x["rating"] for x in score},
        "sources": [{k: v for k, v in s.items() if not k.startswith("_")} for s in sources],
        "left_out": left_out,
        "client": client,
    }


def facts_for_db(summary: dict) -> dict:
    """The numbers kept with a saved summary, for comparing similar reports later."""
    keep = ("generated_at", "period_start", "period_end", "customer", "site", "network_id", "kinds", "readings",
            "sensors", "ratings", "speed_rows", "scale_rows", "accuracy", "detection_rows", "cost_rows",
            "peak_memory_mb", "client")
    return {k: summary.get(k) for k in keep}
