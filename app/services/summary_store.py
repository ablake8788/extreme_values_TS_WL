"""Saved Analytics TS & WL Summary reports - table ta.SummaryReport in the history database
(database/reports/04_summary_reports_v1_3.sql).

    save(summary, name, content, summary_id=None)  -> SummaryReportId (adds the Word or Excel file)
    list_reports(start, end, customer, site, network, text, similar_to) -> rows for the tab's list
    get(summary_id)                                -> one row with its ratings and figures
    file(summary_id, kind)                         -> (file name, bytes) of the Word / Excel file
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta

from app.services.analytics_summary import facts_for_db

LIST_MAX = 500
SETUP = ("The summary reports table is missing: run database\\reports\\04_summary_reports_v1_3.sql "
         "in the database tool once (it adds ta.SummaryReport).")


class SummaryStoreError(RuntimeError):
    pass


def _settings():
    from app.services.history_db import load_history_settings
    s = load_history_settings()
    if not s.enabled:
        raise SummaryStoreError("The history database is switched off ([history] enabled = true in config.ini "
                                "turns it on).")
    return s


def _connect():
    from app.services.history_db import connect
    return connect(_settings())


def _query(sql: str, *params) -> list[dict]:
    cn = _connect()
    try:
        cur = cn.cursor()
        cur.execute(sql, *params)
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]
    finally:
        cn.close()


def _execute(sql: str, *params):
    """Runs one statement and commits; returns the first column of the first row, if any."""
    cn = _connect()
    try:
        cur = cn.cursor()
        cur.execute(sql, *params)
        out = None
        try:
            row = cur.fetchone()
            out = row[0] if row else None
        except Exception:
            out = None
        cn.commit()
        return out
    finally:
        cn.close()


def table_ready() -> bool:
    rows = _query("SELECT OBJECT_ID(N'ta.SummaryReport', N'U') AS T")
    return bool(rows and rows[0].get("T"))


def _need_table():
    if not table_ready():
        raise SummaryStoreError(SETUP)


def _d(v):
    if not v:
        return None
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def _cut(v, n):
    v = (v or "").strip()
    return v[:n] if v else None


def save(summary: dict, name: str, content: bytes, summary_id: int | None = None, user: str | None = None) -> int:
    """Saves the summary (first file) or adds the other file (Word / Excel) to a saved one."""
    _need_table()
    is_word = name.lower().endswith(".docx")
    col_name, col_data = ("WordFileName", "WordContent") if is_word else ("ExcelFileName", "ExcelContent")
    if summary_id:
        _execute(f"UPDATE ta.SummaryReport SET {col_name} = ?, {col_data} = ? WHERE SummaryReportId = ?",
                 name, content, int(summary_id))
        return int(summary_id)
    try:
        from app.services.history_writer import build_info
        bi = build_info()
    except Exception:
        bi = {}
    savings = sum(float(r.get("savings_per_year") or 0) for r in summary.get("cost_rows") or [])
    gen = None
    try:
        gen = datetime.strptime(summary.get("generated_at") or "", "%Y-%m-%d %H:%M")
    except ValueError:
        pass
    new_id = _execute(
        "INSERT INTO ta.SummaryReport (GeneratedLocal, GeneratedBy, Customer, SiteName, NetworkId, Description, "
        "SummaryText, TestedText, OverallRating, PeriodStart, PeriodEnd, TsSources, WlSources, Readings, Sensors, "
        f"SavingsPerYear, RatingsJson, FactsJson, SourcesJson, {col_name}, {col_data}, AppBuild, AppVersion) "
        "OUTPUT INSERTED.SummaryReportId "
        "VALUES (?, COALESCE(?, SUSER_SNAME()), ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        gen, _cut(user, 128), _cut(summary.get("customer"), 200), _cut(summary.get("site"), 200),
        _cut(summary.get("network_id"), 200), _cut(summary.get("description"), 500), summary.get("summary_text"),
        summary.get("tested_text"), _cut((summary.get("exec") or {}).get("verdict"), 40),
        _d(summary.get("period_start")), _d(summary.get("period_end")), int(summary.get("ts_sources") or 0),
        int(summary.get("wl_sources") or 0), int(summary.get("readings") or 0), int(summary.get("sensors") or 0),
        round(savings, 2), json.dumps(summary.get("ratings") or {}),
        json.dumps(facts_for_db(summary), default=str),
        json.dumps([{k: s.get(k) for k in ("type", "kind", "label", "file", "value_column", "run_ids", "readings", "sensors")}
                    for s in summary.get("sources") or []], default=str),
        name, content, bi.get("build"), _cut(str(bi.get("version") or ""), 20))
    if not new_id:
        raise SummaryStoreError("The database did not return the new report number.")
    return int(new_id)


LIST_COLUMNS = ("SummaryReportId, GeneratedAtUtc, GeneratedLocal, GeneratedBy, Customer, SiteName, NetworkId, "
                "Description, SummaryText, TestedText, OverallRating, PeriodStart, PeriodEnd, TsSources, WlSources, "
                "Readings, Sensors, SavingsPerYear, WordFileName, ExcelFileName")


def _row(r: dict) -> dict:
    out = {}
    for k, v in r.items():
        if isinstance(v, (datetime, date)):
            out[k] = v.isoformat(sep=" ")[:19] if isinstance(v, datetime) else v.isoformat()
        elif v.__class__.__name__ == "Decimal":
            out[k] = float(v)
        else:
            out[k] = v
    out["Date"] = out.get("GeneratedLocal") or out.get("GeneratedAtUtc")
    return out


def list_reports(start=None, end=None, customer=None, site=None, network=None, text=None,
                 similar_to: int | None = None) -> list[dict]:
    """Saved summaries, newest first. similar_to: those with the same customer, site or Network Id as that report."""
    _need_table()
    if similar_to:
        ref = _query("SELECT Customer, SiteName, NetworkId FROM ta.SummaryReport WHERE SummaryReportId = ?", int(similar_to))
        if not ref:
            raise SummaryStoreError(f"Summary report #{similar_to} is not in the database.")
        r = ref[0]
        rows = _query(
            f"SELECT TOP ({LIST_MAX}) {LIST_COLUMNS} FROM ta.SummaryReport "
            "WHERE (Customer = ? AND ? IS NOT NULL) OR (SiteName = ? AND ? IS NOT NULL) OR (NetworkId = ? AND ? IS NOT NULL) "
            "ORDER BY GeneratedAtUtc DESC, SummaryReportId DESC",
            r["Customer"], r["Customer"], r["SiteName"], r["SiteName"], r["NetworkId"], r["NetworkId"])
        return [_row(x) for x in rows]
    a = datetime.combine(_d(start), datetime.min.time()) if _d(start) else None
    b = datetime.combine(_d(end) + timedelta(days=1), datetime.min.time()) if _d(end) else None
    like = lambda v: f"%{v.strip()}%" if v and v.strip() else None
    c, s, n, t = like(customer), like(site), like(network), like(text)
    rows = _query(
        f"SELECT TOP ({LIST_MAX}) {LIST_COLUMNS} FROM ta.SummaryReport "
        "WHERE (? IS NULL OR COALESCE(GeneratedLocal, GeneratedAtUtc) >= ?) "
        "  AND (? IS NULL OR COALESCE(GeneratedLocal, GeneratedAtUtc) < ?) "
        "  AND (? IS NULL OR Customer LIKE ?) AND (? IS NULL OR SiteName LIKE ?) AND (? IS NULL OR NetworkId LIKE ?) "
        "  AND (? IS NULL OR Description LIKE ? OR SummaryText LIKE ? OR TestedText LIKE ?) "
        "ORDER BY GeneratedAtUtc DESC, SummaryReportId DESC",
        a, a, b, b, c, c, s, s, n, n, t, t, t, t)
    return [_row(x) for x in rows]


def owner(summary_id: int) -> tuple[str | None, str | None] | None:
    """(Customer, GeneratedBy) of a saved summary, or None when it is not there."""
    _need_table()
    rows = _query("SELECT Customer, GeneratedBy FROM ta.SummaryReport WHERE SummaryReportId = ?", int(summary_id))
    return (rows[0]["Customer"], rows[0]["GeneratedBy"]) if rows else None


def get(summary_id: int) -> dict:
    _need_table()
    rows = _query(f"SELECT {LIST_COLUMNS}, RatingsJson, FactsJson, SourcesJson FROM ta.SummaryReport "
                  "WHERE SummaryReportId = ?", int(summary_id))
    if not rows:
        raise SummaryStoreError(f"Summary report #{summary_id} is not in the database.")
    r = _row(rows[0])
    for k in ("RatingsJson", "FactsJson", "SourcesJson"):
        try:
            r[k] = json.loads(r[k]) if r.get(k) else None
        except (TypeError, ValueError):
            r[k] = None
    return r


def file(summary_id: int, kind: str) -> tuple[str, bytes]:
    _need_table()
    col_name, col_data = ("WordFileName", "WordContent") if kind == "docx" else ("ExcelFileName", "ExcelContent")
    rows = _query(f"SELECT {col_name} AS N, {col_data} AS C FROM ta.SummaryReport WHERE SummaryReportId = ?", int(summary_id))
    if not rows or not rows[0].get("C"):
        raise SummaryStoreError(f"Summary report #{summary_id} has no {'Word' if kind == 'docx' else 'Excel'} file saved.")
    return rows[0]["N"], bytes(rows[0]["C"])
