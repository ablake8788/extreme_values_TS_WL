"""Analytics TS & WL Summary tab - the server side.

    GET  /api/summary/runs?customer=&site=     saved history runs (TS and WL) to build a summary from
    POST /api/summary/generate                 {start, end, description, current: [{kind, body}], runs: [ids],
                                                client: {lcp_ms, cls, inp_ms, longest_task_ms, page_kb, requests},
                                                format: both | docx | xlsx}
                                               -> the summary (preview) + Word / Excel files (tokens for
                                                  /api/ai-report/open|file|print|copy/<token> and Email)
    POST /api/summary/save                     {token} -> saves the summary with that file to ta.SummaryReport
                                               (the second file of the same summary is added to the same row)
    GET  /api/summary/list?start=&end=&customer=&site=&network=&q=&similar_to=
                                               saved summaries, newest first
    GET  /api/summary/<id>                     one saved summary (ratings and figures)
    POST /api/summary/<id>/file/<docx|xlsx>    a saved summary's file, ready to open / download / print / email
"""
from __future__ import annotations

import json
import secrets
from pathlib import Path

from flask import Blueprint, current_app, jsonify, request, session

summary_bp = Blueprint("summary", __name__, url_prefix="/api/summary")


def _err(exc, code=400):
    return jsonify({"error": str(exc)[:600]}), code


def _store_error(exc):
    from app.services.history_db import HistoryDbError
    from app.services.summary_store import SummaryStoreError
    if isinstance(exc, (SummaryStoreError, HistoryDbError)):
        return _err(exc, 400)
    return _err("Could not use the history database: " + str(exc)[:300], 502)


def _batch_path(batch: str) -> Path:
    from app.routes.ai_report import _report_dir
    return _report_dir() / f"{batch}.summary.json"


def _token_batch(token: str) -> str | None:
    from app.routes.ai_report import _report_dir
    try:
        return (_report_dir() / f"{token}.sumbatch").read_text(encoding="utf-8").strip()
    except OSError:
        return None


def _file_reply(name: str, blob: bytes, saved: str = "") -> dict:
    from app.ai_settings import load_ai_settings
    from app.routes import ai_report as ar
    token = ar._store(blob, name)
    return {"token": token, "filename": name, "size": len(blob), "saved_to": saved,
            "kind": Path(name).suffix.lstrip(".").lower()}


def _where() -> dict:
    from app.ai_settings import load_ai_settings
    from app.routes import ai_report as ar
    s = load_ai_settings()
    return {"can_open": ar._can_open(),
            "folder": str(s.output_folder) if (ar._mode() == "local" and s.output_folder) else ""}


# ------------------------------------------------------------------ sources
@summary_bp.get("/runs")
def runs():
    """Saved runs (newest first) with customer, site, Network Id and their data range."""
    from app.services import history_reader as hr
    from app.services.cost_savings import kind_of
    try:
        v12 = hr.schema_v12()
        extra = "se.Customer, se.NetworkId, se.SensorExternalId, se.SensorCategory, " if v12 else ""
        rows = hr._query(
            "SELECT TOP (1000) ar.AnalysisRunId, ar.RunAtUtc, ar.RunBy, ar.ValueColumn, ar.BaselineMethod, si.SiteName, "
            f"se.ChannelName, sf.FileName, {extra}"
            "x.Readings, x.FirstReading, x.LastReading "
            "FROM ta.AnalysisRun AS ar "
            "JOIN ta.SourceFile AS sf ON sf.SourceFileId = ar.SourceFileId "
            "JOIN ta.Sensor AS se ON se.SensorId = ar.SensorId "
            "JOIN ta.Site AS si ON si.SiteId = se.SiteId "
            "OUTER APPLY (SELECT COUNT(*) AS Readings, MIN(r.ReadingTime) AS FirstReading, MAX(r.ReadingTime) AS LastReading "
            "             FROM ta.AnalysisResult AS r WHERE r.AnalysisRunId = ar.AnalysisRunId) AS x "
            "ORDER BY ar.RunAtUtc DESC, ar.AnalysisRunId DESC")
    except Exception as exc:
        from app.routes.history import _read_error
        return _read_error(exc)
    cust = (request.args.get("customer") or "").strip().lower()
    site = (request.args.get("site") or "").strip().lower()
    from app.security import client_kinds, client_scope, scope_allows
    kinds = client_kinds()                     # a TS-only or WL-only client sees only those runs
    scope = client_scope()                     # a client sees only their customers' runs and their own
    out = []
    for r in rows:
        d = hr._row(r)
        d["RunAt"] = hr._local(r.get("RunAtUtc"))
        d["kind"] = kind_of(d.get("ValueColumn") or "")
        if str(d["kind"]).lower() not in kinds:
            continue
        if not scope_allows(scope, d.get("Customer"), d.get("RunBy")):
            continue
        if cust and cust not in str(d.get("Customer") or "").lower():
            continue
        if site and site not in str(d.get("SiteName") or "").lower():
            continue
        out.append(d)
    return jsonify({"runs": out})


# ------------------------------------------------------------------ generate
@summary_bp.post("/generate")
def generate():
    from app.ai_settings import load_ai_settings
    from app.routes import ai_report as ar
    from app.services import analytics_summary as asum
    from app.services.summary_report import build_docx, build_xlsx

    data = request.get_json(force=True, silent=True) or {}
    start, end = data.get("start") or None, data.get("end") or None
    fmt = str(data.get("format") or "both").lower()
    if fmt not in ("docx", "xlsx", "both"):
        return _err("format must be docx, xlsx or both.")
    sources, left_out = [], []
    period = f"{start or 'the first reading'} to {end or 'the last reading'}"
    try:
        for c in data.get("current") or []:
            kind = "wl" if str(c.get("kind")).lower() == "wl" else "ts"
            if not c.get("body"):
                continue
            try:
                sources.append(asum.measure_current(c["body"], kind, start, end))
            except asum.SummaryError as exc:          # e.g. no readings in the period: leave this one out
                left_out.append(str(exc))
        if data.get("runs"):
            for g in asum.measure_runs(data["runs"], start, end):
                if g.get("readings"):
                    sources.append(g)
                else:
                    left_out.append(f"{g['label']}: no saved readings from {period}.")
        if not sources and not left_out:
            raise asum.SummaryError("Choose at least one analysis: the current TS / WL analysis, a file uploaded "
                                    "on this tab, or saved runs.")
        if not sources:
            why = " ".join(left_out)
            raise asum.SummaryError(f"Nothing to report for {period}. {why} "
                                    "Change From / To (empty = all data) or choose other analyses.".replace("  ", " "))
        summary = asum.build_summary(sources, start=start, end=end, description=data.get("description") or "",
                                     client=data.get("client") or {}, app=current_app._get_current_object(),
                                     generated_by=session.get("tal_user") or "", left_out=left_out)
    except asum.SummaryError as exc:
        return _err(exc)
    except Exception as exc:
        from app.services.history_db import HistoryDbError
        from app.services.history_reader import HistoryReadError
        if isinstance(exc, (HistoryReadError, HistoryDbError)):
            return _err(exc)
        current_app.logger.exception("summary failed")
        return _err(f"Could not build the summary: {exc}", 500)
    import re
    where = re.sub(r"[^A-Za-z0-9]+", "_", (summary.get("site") or summary.get("customer") or "all").split(" +")[0])[:40]
    base = f"Analytics_Summary_{where.strip('_') or 'all'}"
    tag = ar.period_tag(summary.get("period_start") or None, summary.get("period_end") or None)
    base = f"{base}_{tag}" if tag else base
    try:
        files = []
        if fmt in ("docx", "both"):
            files.append((base + ".docx", build_docx(summary)))
        if fmt in ("xlsx", "both"):
            files.append((base + ".xlsx", build_xlsx(summary)))
    except Exception as exc:
        current_app.logger.exception("summary files failed")
        return _err(f"Could not build the summary files: {exc}", 500)
    s = load_ai_settings()
    batch = secrets.token_hex(8)
    _batch_path(batch).write_text(json.dumps({"summary": summary, "summary_id": None}, default=str), encoding="utf-8")
    reports = []
    for name, blob in files:
        saved = ar._save_copy(s.output_folder, name, blob) if ar._mode() == "local" else ""
        r = _file_reply(name, blob, saved)
        (ar._report_dir() / f"{r['token']}.sumbatch").write_text(batch, encoding="utf-8")
        reports.append(r)
    preview = {k: summary.get(k) for k in ("title", "subtitle", "generated_at", "period_start", "period_end", "customer",
                                           "site", "network_id", "description", "lead", "tested_text", "scorecard",
                                           "exec", "recommendations", "readings", "sensors", "left_out")}
    return jsonify({"summary": preview, "reports": reports, "base_name": base, "batch": batch, **_where()})


@summary_bp.post("/save")
def save():
    from app.routes import ai_report as ar
    from app.services import summary_store as st
    data = request.get_json(force=True, silent=True) or {}
    token = str(data.get("token") or "")
    batch = _token_batch(token)
    path = ar._report_path(token)
    if not batch or not path or not _batch_path(batch).exists():
        return _err("This summary is no longer available. Generate it again.", 404)
    state = json.loads(_batch_path(batch).read_text(encoding="utf-8"))
    name = ar._display_name(path)
    try:
        sid = st.save(state["summary"], name, path.read_bytes(), state.get("summary_id"), session.get("tal_user"))
    except Exception as exc:
        return _store_error(exc)
    state["summary_id"] = sid
    _batch_path(batch).write_text(json.dumps(state, default=str), encoding="utf-8")
    return jsonify({"summary_id": sid})


# ------------------------------------------------------------------ saved summaries
@summary_bp.get("/list")
def list_saved():
    from app.services import summary_store as st
    a = request.args
    try:
        sim = int(a.get("similar_to")) if (a.get("similar_to") or "").isdigit() else None
        rows = st.list_reports(a.get("start"), a.get("end"), a.get("customer"), a.get("site"), a.get("network"),
                               a.get("q"), sim)
    except Exception as exc:
        return _store_error(exc)
    from app.security import client_scope, scope_allows
    scope = client_scope()                     # a client sees only their customers' summaries and their own
    rows = [r for r in rows if scope_allows(scope, r.get("Customer"), r.get("GeneratedBy"))]
    return jsonify({"reports": rows})


@summary_bp.get("/<int:summary_id>")
def one(summary_id: int):
    from app.services import summary_store as st
    try:
        return jsonify(st.get(summary_id))
    except Exception as exc:
        return _store_error(exc)


@summary_bp.post("/<int:summary_id>/file/<kind>")
def saved_file(summary_id: int, kind: str):
    from app.services import summary_store as st
    if kind not in ("docx", "xlsx"):
        return _err("kind must be docx or xlsx.")
    try:
        name, blob = st.file(summary_id, kind)
    except Exception as exc:
        return _store_error(exc)
    return jsonify({**_file_reply(name, blob), **_where()})
