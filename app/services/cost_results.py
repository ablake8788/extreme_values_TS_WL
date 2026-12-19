"""cost_results.py - the cost and savings of each saved run in ta.CostResult (for reporting).

Table and views: database/reports/05_cost_results_v1_4.sql. Rows per run: one 'Run' row (the whole run)
and one 'Month' row per month of the run, with the same figures as the Cost and savings panel and the
"Cost and savings figures" section of the reports (services/cost_savings.py, [costs] rates).

    from_job(job)                 the figures of a run being saved (history_writer, no extra database reads)
    save(cur, run_id, res)        replaces the run's rows (no-op when the table is not there)
    refresh(run_ids=None, missing_only=True)   fills older runs (button on the Summary tab /
                                  tools/backfill_cost_results.py); missing_only=False recalculates all
A failure here never stops a save: the run is kept, only its cost rows are missing.
"""
from __future__ import annotations

import calendar
import json
import logging
from datetime import date

log = logging.getLogger(__name__)

COLUMNS = ("AnalysisRunId, PeriodType, PeriodStart, PeriodEnd, MonthStart, Kind, Days, Sensors, Incidents, "
           "LeakMinutes, Gallons, WaterCost, IncidentCost, AbnormalHours, AbnormalShare, Kwh, TotalCost, "
           "CostPerYear, Savings, SavingsPerYear, RatesJson, AppBuild")


def _d(v) -> date | None:
    try:
        return date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


def _f(v):
    try:
        x = float(v)
        return None if x != x else round(x, 6)
    except (TypeError, ValueError):
        return None


def _i(v):
    x = _f(v)
    return None if x is None else int(round(x))


def rows(run_id: int, res: dict, build: int | None = None) -> list[tuple]:
    """The ta.CostResult rows of one run's cost analysis (cost_savings.water_leak_costs / ts_costs)."""
    if not res or res.get("error") or not res.get("totals"):
        return []
    T = res["totals"]
    wl = res.get("kind") == "wl"
    kind = "WL" if wl else "TS"
    a, b = _d(res.get("period_start")), _d(res.get("period_end"))
    if not a or not b:
        return []
    per_year = _f(T.get("per_year")) or 0.0
    save_year = _f(T.get("savings_per_year")) or 0.0
    save_share = (save_year / per_year) if per_year else 0.0         # savings as a share of the cost
    rates = json.dumps(res.get("rates") or {})
    total = _f(T.get("total")) or 0.0
    out = [(run_id, "Run", a, b, None, kind, _f(res.get("days")), _i(T.get("sensors")),
            _i(T.get("incidents")) if wl else None, _f(T.get("leak_minutes")) if wl else None,
            _f(T.get("gallons")) if wl else None, _f(T.get("water_cost")) if wl else None,
            _f(T.get("incident_cost")) if wl else None,
            None if wl else _f(T.get("abnormal_hours")), None if wl else _f(T.get("abnormal_share")),
            None if wl else _f(T.get("kwh")), round(total, 2), round(per_year, 2), round(total * save_share, 2),
            round(save_year, 2), rates, build)]
    for m in res.get("by_month") or []:
        try:
            y, mo = (int(x) for x in str(m.get("month"))[:7].split("-"))
        except (TypeError, ValueError):
            continue
        first, last = date(y, mo, 1), date(y, mo, calendar.monthrange(y, mo)[1])
        s, e = max(first, a), min(last, b)
        if s > e:
            continue
        cost = _f(m.get("total") if wl else m.get("cost")) or 0.0
        out.append((run_id, "Month", s, e, first, kind, None, None,
                    _i(m.get("incidents")) if wl else None, _f(m.get("leak_minutes")) if wl else None,
                    _f(m.get("gallons")) if wl else None, _f(m.get("water_cost")) if wl else None,
                    _f(m.get("incident_cost")) if wl else None,
                    None if wl else _f(m.get("abnormal_hours")), None if wl else _f(m.get("abnormal_share")),
                    None if wl else _f(m.get("kwh")), round(cost, 2), None, round(cost * save_share, 2), None, rates, build))
    return out


def table_ready(cur) -> bool:
    cur.execute("SELECT OBJECT_ID(N'ta.CostResult', N'U')")
    row = cur.fetchone()
    return bool(row and row[0])


def save(cur, run_id: int, res: dict, build: int | None = None) -> int:
    """Replaces the run's cost rows; returns how many were written (0 when the table is not there)."""
    if not table_ready(cur):
        return 0
    data = rows(run_id, res, build)
    cur.execute("DELETE FROM ta.CostResult WHERE AnalysisRunId = ?", run_id)
    if data:
        cur.executemany(f"INSERT INTO ta.CostResult ({COLUMNS}) VALUES ({', '.join(['?'] * 22)})", data)
    return len(data)


def from_job(job) -> dict:
    """Cost and savings of a run being saved: WL from its readings file (the run's sensor and dates),
    TS from the analysis table."""
    import pandas as pd

    from app.services import cost_savings as cs
    rates = cs.CostRates.from_settings()
    t = job.table
    if cs.kind_of(job.value_column) == "wl":
        from app.services.data_loader import _filter_mask, read_table
        df = read_table(str(job.path))
        m = _filter_mask(df, job.filters or None)
        if m is not None:
            df = df[m]
        ts = pd.to_datetime(t["Timestamp"], errors="coerce").dropna()
        if len(ts):
            dt = pd.to_datetime(df["DateTime"], errors="coerce")
            df = df[(dt >= ts.min().normalize()) & (dt < ts.max().normalize() + pd.Timedelta(days=1))]
        return cs.water_leak_costs(df, rates)
    from app.services.report_generator import series_blocks
    return cs.ts_costs(t, job.value_column, rates, series_blocks(t) or None)


def _build() -> int | None:
    try:
        from app.services.history_writer import build_info
        b = build_info().get("build")
        return int(b) if str(b).isdigit() else None
    except Exception:
        return None


def refresh(run_ids: list | None = None, missing_only: bool = True, limit: int = 5000) -> dict:
    """Fills ta.CostResult for saved runs (all, or the ones given) from the database
    (history_reader.cost_analysis): {"done", "skipped", "failed", "errors"}."""
    from app.services import history_reader as hr
    from app.services.history_db import connect, load_history_settings
    settings = load_history_settings()
    cn = connect(settings)
    try:
        cur = cn.cursor()
        if not table_ready(cur):
            raise RuntimeError("The cost results table is missing: run database\\reports\\05_cost_results_v1_4.sql "
                               "in the database tool once (it adds ta.CostResult).")
        if run_ids:
            ids = [int(x) for x in run_ids][:limit]
        else:
            cur.execute(f"SELECT TOP ({int(limit)}) ar.AnalysisRunId FROM ta.AnalysisRun AS ar "
                        "WHERE ar.Status = 'ResultsLoaded' "
                        + ("AND NOT EXISTS (SELECT 1 FROM ta.CostResult AS c WHERE c.AnalysisRunId = ar.AnalysisRunId) "
                           if missing_only else "")
                        + "ORDER BY ar.AnalysisRunId")
            ids = [int(r[0]) for r in cur.fetchall()]
    finally:
        cn.close()
    out = {"done": 0, "skipped": 0, "failed": 0, "rows": 0, "errors": []}
    build = _build()
    for rid in ids:
        try:
            res = hr.cost_analysis(rid)
            data = rows(rid, res, build)
            if not data:
                out["skipped"] += 1
                continue
            cn = connect(settings)
            try:
                cur = cn.cursor()
                out["rows"] += save(cur, rid, res, build)
                cn.commit()
            finally:
                cn.close()
            out["done"] += 1
        except Exception as exc:  # noqa: BLE001 - one run must not stop the others
            out["failed"] += 1
            if len(out["errors"]) < 10:
                out["errors"].append(f"run #{rid}: {exc}")
    return out


# =============================================================== the site's cost history (in the reports)
_UNAVAILABLE = {"until": 0.0}


def site_history(site: str, kind: str, months: int = 12) -> list[dict]:
    """The last months of cost and savings for a site from the saved runs (ta.vw_CostBySiteMonth),
    oldest first - shown in every report's Cost and savings figures section. [] when the history
    database is off, the table is not there or the site has no saved runs (never raises)."""
    import time
    site = (site or "").strip()
    if not site or "," in site or time.time() < _UNAVAILABLE["until"]:
        return []
    try:
        from app.services.history_db import connect, load_history_settings
        settings = load_history_settings()
        if not settings.enabled:
            return []
        cn = connect(settings)
        try:
            cur = cn.cursor()
            if not table_ready(cur):
                _UNAVAILABLE["until"] = time.time() + 300
                return []
            cur.execute(f"SELECT TOP ({int(months)}) MonthStart, Sensors, Runs, Incidents, LeakMinutes, Gallons, "
                        "AbnormalHours, Kwh, TotalCost, Savings FROM ta.vw_CostBySiteMonth "
                        "WHERE SiteName = ? AND Kind = ? ORDER BY MonthStart DESC",
                        site, "WL" if str(kind).lower() == "wl" else "TS")
            cols = [d[0] for d in cur.description]
            out = [dict(zip(cols, r)) for r in cur.fetchall()]
        finally:
            cn.close()
    except Exception as exc:  # noqa: BLE001 - no database: the reports are built without the history
        log.info("Cost history not read: %s", exc)
        _UNAVAILABLE["until"] = time.time() + 300          # do not wait for an offline server on every report
        return []
    for r in out:
        for k, v in list(r.items()):
            if v.__class__.__name__ == "Decimal":
                r[k] = float(v)
            elif hasattr(v, "isoformat"):
                r[k] = v.isoformat()[:10]
    return list(reversed(out))
