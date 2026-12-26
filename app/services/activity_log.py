"""
activity_log.py - who did what, when, on which site / file / run / report.

init_activity(app) is called from create_app(). After every request that is an action (sign-in,
upload, analysis, reports, downloads, email, history, summary, Security tab ...) one entry is written:

  - to the history database, table ta.ActivityLog (version 1.8), in a background thread, so a
    request never waits for it and a database problem never breaks the app;
  - to logs\\activity_YYYY-MM.log (one tab-separated line per action) - also without the database.

Admins see the log on the Security tab (Activity log): /api/security/activity (routes/security_admin.py).
Status calls, page assets and other reads that change nothing are not logged.
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
import queue
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from flask import g, request, session

log = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[2]
LOG_DIR: Path | None = None                 # None = <app folder>\logs (tests: a temporary folder)


def _log_dir() -> Path:
    if LOG_DIR:
        return LOG_DIR
    if "PYTEST_CURRENT_TEST" in os.environ:     # never write test runs into the real logs folder
        return Path(tempfile.gettempdir()) / "tal_activity_tests"
    return ROOT / "logs"

# (method, path pattern, action, area) - the first match wins; paths not listed are not logged
ACTIONS = [
    ("POST", r"^/login$", "Sign in", "Sign-in"),
    ("*", r"^/logout$", "Sign out", "Sign-in"),
    ("POST", r"^/api/upload$", "Upload file", "TS"),
    ("POST", r"^/api/wl/upload$", "Upload file", "WL"),
    ("POST", r"^/api/source/load$", "Load live data", "TS"),
    ("POST", r"^/api/source/api/load/ts$", "Load API data", "TS"),
    ("POST", r"^/api/source/api/load/wl$", "Load API data", "WL"),
    ("POST", r"^/api/analyze$", "Run analysis", None),
    ("POST", r"^/api/analyze/view$", "Change results view", None),
    ("POST", r"^/api/report$", "Generate report and chart", None),
    ("POST", r"^/api/report/files$", "Report files (Word / Excel)", None),
    ("POST", r"^/api/ai-report$", "AI report", None),
    ("GET", r"^/api/ai-report/file/", "Download report", None),
    ("GET", r"^/api/ai-report/print/", "Print report", None),
    ("POST", r"^/api/ai-report/(open|copy)/", "Open / save report copy", None),
    ("POST", r"^/api/due-diligence$", "Due diligence report", None),
    ("POST", r"^/api/evaluation$", "Evaluation report", None),
    ("POST", r"^/api/insights$", "Trends and forecast", None),
    ("POST", r"^/api/insights-report$", "Trends report", None),
    ("POST", r"^/api/ask$", "Ask AI", None),
    ("POST", r"^/api/ask-report$", "Questions report", None),
    ("POST", r"^/api/chart3d$", "3D chart", None),
    ("POST", r"^/api/reset$", "Reset", None),
    ("POST", r"^/api/costs$", "Cost and savings", None),
    ("POST", r"^/api/costs/files$", "Cost report (Word / Excel)", None),
    ("POST", r"^/api/email/send", "Email", None),
    ("POST", r"^/api/history/save-analysis$", "Save to history", "History"),
    ("POST", r"^/api/history/save-report$", "Save report to history", "History"),
    ("GET", r"^/api/history/runs$", "View history runs", "History"),
    ("POST", r"^/api/history/runs/\d+/report$", "Open history run report", "History"),
    ("POST", r"^/api/history/runs/\d+/costs$", "History run costs", "History"),
    ("POST", r"^/api/history/summary-chart$", "History chart (several runs)", "History"),
    ("POST", r"^/api/history/cost-results/refresh$", "Update cost results", "History"),
    ("POST", r"^/api/summary/generate$", "Generate summary report", "Summary"),
    ("POST", r"^/api/summary/save$", "Save summary report", "Summary"),
    ("GET", r"^/api/summary/\d+$", "Open saved summary", "Summary"),
    ("POST", r"^/api/summary/\d+/file/", "Download saved summary", "Summary"),
    ("POST", r"^/api/converter/(convert|save_db|use)$", "File converter", "Utility"),
    ("POST", r"^/api/wl/(inspect|use_converted)$", "WL file check", "Utility"),
    ("GET", r"^/api/wl/export/", "WL export download", "Utility"),
    ("POST", r"^/api/security/activity/reset$", "Reset activity log", "Security"),
    ("POST", r"^/api/account/password$", "Change own password", "Account"),
    ("POST", r"^/account/change-password$", "Change temporary password", "Account"),
    ("POST", r"^/api/account$", "Change own name / email", "Account"),
    ("POST", r"^/api/security/users$", "Add user", "Security"),
    ("POST", r"^/api/security/users/\d+$", "Change user", "Security"),   # Activate / Deactivate: detail says which
    ("POST", r"^/api/security/users/\d+/password$", "Set user password", "Security"),
]
_COMPILED = [(m, re.compile(p), a, ar) for m, p, a, ar in ACTIONS]
_RUN_IN_PATH = re.compile(r"/runs/(\d+)/")
_SKIP_BODY_KEYS = {"password", "csrf"}

_queue: "queue.Queue[dict]" = queue.Queue(maxsize=5000)
_worker: list[threading.Thread] = []
_db_off_until = [0.0]                       # after a database error: file only for a minute


def _match(method: str, path: str):
    for m, rx, action, area in _COMPILED:
        if (m == "*" or m == method) and rx.search(path):
            return action, area
    return None


def _cut(v, n):
    v = "" if v is None else str(v)
    return v[:n] if v else None


def _first(*vals):
    for v in vals:
        if v not in (None, "", [], {}):
            return v
    return None


def _area_of(area, body: dict) -> str | None:
    if area:
        return area
    if request.args.get("wl") or str(body.get("kind") or "").lower() == "wl" or (request.referrer or "").find("/wl") >= 0:
        return "WL"
    return "TS"


def _response_json(response) -> dict:
    try:
        if response.mimetype == "application/json" and not response.direct_passthrough \
                and (response.content_length or 0) < 3_000_000:
            d = json.loads(response.get_data(as_text=True) or "{}")
            return d if isinstance(d, dict) else {}
    except Exception:                       # noqa: BLE001
        pass
    return {}


def _report_names(rj: dict) -> str | None:
    names = [r.get("filename") for r in (rj.get("reports") or []) if isinstance(r, dict) and r.get("filename")]
    if rj.get("filename"):
        names.insert(0, rj["filename"])
    names = list(dict.fromkeys(names))
    return "; ".join(names) if names else None


def _downloaded_name(path: str) -> str | None:
    try:
        from app.routes import ai_report as ar
        token = path.rstrip("/").rsplit("/", 1)[-1]
        p = ar._report_path(token)
        return ar._display_name(p) if p else None
    except Exception:                       # noqa: BLE001
        return None


def _entry(response) -> dict | None:
    if request.method in ("HEAD", "OPTIONS"):
        return None
    hit = _match(request.method, request.path)
    if not hit:
        return None
    action, area = hit
    body = request.get_json(silent=True) if request.is_json else None
    body = body if isinstance(body, dict) else {}
    form = {k: v for k, v in request.form.items() if k not in _SKIP_BODY_KEYS} if request.form else {}
    rj = _response_json(response)
    status = response.status_code
    user, role, uid = g.get("act_user"), g.get("act_role"), g.get("act_uid")
    if action == "Sign in":
        user = session.get("tal_user") or _cut(request.form.get("username"), 80)
        role = session.get("tal_role") if session.get("tal_auth") else None
        uid = session.get("tal_uid")
        if not (status in (302, 303) and session.get("tal_auth")):
            action = "Sign in failed"
    upload = request.files.get("file") if request.files else None
    run_m = _RUN_IN_PATH.search(request.path)
    hist = rj.get("history") if isinstance(rj.get("history"), dict) else {}
    run_ids = body.get("run_ids") or body.get("runs") or hist.get("run_ids")
    run_id = _first(run_m and run_m.group(1), body.get("run_id"), form.get("run_id"), hist.get("run_id"))
    detail = []
    if isinstance(run_ids, list) and len(run_ids) > 1:
        detail.append("runs " + ", ".join(str(x) for x in run_ids[:20]))
    for k in ("value_column", "format", "period", "scope", "kind", "role", "active"):
        v = _first(body.get(k), form.get(k), request.args.get(k))
        if v not in (None, ""):
            detail.append(f"{k} {v}")
    if body.get("tabs") is not None:
        detail.append("pages " + ",".join(map(str, body.get("tabs") or [])))
    if body.get("customers") is not None:
        detail.append("customers " + ",".join(map(str, body.get("customers") or [])))
    if action in ("Add user",) and body.get("user_name"):
        detail.append("user " + str(body["user_name"]))
    if g.get("act_detail"):
        detail.append(str(g.act_detail))
    if status >= 400:
        err = rj.get("error") or (response.get_data(as_text=True)[:200] if response.mimetype == "text/plain" else "")
        detail.append(f"refused/failed: {err}" if err else "refused/failed")
    report = _report_names(rj) or (_downloaded_name(request.path) if action in ("Download report", "Print report") else None)
    started = g.get("act_t0")
    return {
        "AtUtc": datetime.now(timezone.utc).replace(tzinfo=None),
        "UserName": _cut(user, 80), "RoleName": _cut(role, 20), "AppUserId": uid,
        "Action": action[:60], "Area": _area_of(area, body),
        "Method": request.method, "Path": _cut(request.full_path.rstrip("?"), 300), "StatusCode": status,
        "DurationMs": int((time.perf_counter() - started) * 1000) if started else None,
        "SiteName": _cut(_first(body.get("location"), body.get("site"), form.get("location"), form.get("site"),
                                request.args.get("site")), 200),
        "Customer": _cut(_first(body.get("customer"), form.get("customer"), request.args.get("customer")), 200),
        "FileName": _cut(_first(upload.filename if upload else None, body.get("file_base"), body.get("filename"),
                                body.get("original_name"), form.get("file_base"), rj.get("filename") if action.startswith("Upload") else None), 260),
        "AnalysisRunId": int(run_id) if str(run_id or "").isdigit() else None,
        "ReportName": _cut(report, 260),
        "Detail": _cut("; ".join(detail), 1000),
        "IpAddress": _cut(request.remote_addr, 45),
        "UserAgent": _cut(request.user_agent.string if request.user_agent else None, 300),
    }


# ------------------------------------------------------------------ writing
_COLS = ("AtUtc", "UserName", "RoleName", "AppUserId", "Action", "Area", "Method", "Path", "StatusCode", "DurationMs",
         "SiteName", "Customer", "FileName", "AnalysisRunId", "ReportName", "Detail", "IpAddress", "UserAgent")


def _write_file(e: dict) -> None:
    try:
        folder = _log_dir()
        folder.mkdir(parents=True, exist_ok=True)
        line = "\t".join("" if e.get(c) is None else str(e[c]).replace("\t", " ").replace("\n", " ") for c in _COLS)
        with open(folder / f"activity_{e['AtUtc']:%Y-%m}.log", "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:                       # noqa: BLE001 - logging must never break the app
        pass


def _write_db(batch: list[dict]) -> None:
    if time.time() < _db_off_until[0]:
        return
    try:
        from app.services.history_db import connect, load_history_settings
        s = load_history_settings()
        if not s.enabled:
            return
        cn = connect(s)
        try:
            cur = cn.cursor()
            if cur.execute("SELECT OBJECT_ID(N'ta.ActivityLog', N'U')").fetchone()[0] is None:
                _db_off_until[0] = time.time() + 600       # table not there yet (db_upgrade 1.8)
                return
            cur.fast_executemany = True
            cur.executemany(f"INSERT INTO ta.ActivityLog ({', '.join(_COLS)}) VALUES ({', '.join('?' * len(_COLS))})",
                            [tuple(e.get(c) for c in _COLS) for e in batch])
            cn.commit()
        finally:
            cn.close()
    except Exception as exc:                # noqa: BLE001
        _db_off_until[0] = time.time() + 60
        log.warning("Activity log not written to the database: %s", str(exc)[:200])


def _run_worker() -> None:
    while True:
        e = _queue.get()
        batch = [e]
        time.sleep(0.3)                     # gather what came in meanwhile
        while not _queue.empty() and len(batch) < 200:
            batch.append(_queue.get_nowait())
        _write_db(batch)


def record(e: dict) -> None:
    """Keep one entry: the file at once, the database in the background."""
    _write_file(e)
    if not _worker:
        t = threading.Thread(target=_run_worker, name="activity-log", daemon=True)
        t.start()
        _worker.append(t)
    try:
        _queue.put_nowait(e)
    except queue.Full:
        pass


# ------------------------------------------------------------------ Flask hooks
def init_activity(app):
    @app.before_request
    def _act_start():
        g.act_t0 = time.perf_counter()
        if session.get("tal_auth"):
            g.act_user, g.act_role, g.act_uid = session.get("tal_user"), session.get("tal_role", "admin"), session.get("tal_uid")
        else:
            mode = app.config.get("APP_MODE", "local")
            g.act_user, g.act_role, g.act_uid = ("local", "local", None) if mode != "server" else (None, None, None)

    @app.after_request
    def _act_end(response):
        if app.config.get("TESTING_NO_ACTIVITY"):
            return response
        try:
            e = _entry(response)
            if e:
                record(e)
        except Exception:                   # noqa: BLE001 - logging must never break a request
            log.exception("activity log entry failed")
        return response
    return app


# ------------------------------------------------------------------ reading (Security tab)
def reset() -> int:
    """Empties ta.ActivityLog (the Activity log tab). Returns how many entries were removed.
    The monthly files logs\\activity_YYYY-MM.log are kept; the reset itself is logged right after."""
    from app.services.history_db import connect, load_history_settings
    s = load_history_settings()
    if not s.enabled:
        raise RuntimeError("The history database is switched off ([history] enabled = false).")
    cn = connect(s)
    try:
        cur = cn.cursor()
        n = cur.execute("SELECT COUNT_BIG(*) FROM ta.ActivityLog").fetchone()[0]
        cur.execute("DELETE FROM ta.ActivityLog")
        cn.commit()
        return int(n)
    finally:
        cn.close()


def user_names() -> list[str]:
    """Everyone for the User filter: the users of the Security tab and every name in the log."""
    from app.services import history_reader as hr
    rows = hr._query("SELECT DISTINCT UserName AS N FROM ta.ActivityLog WHERE UserName IS NOT NULL AND UserName <> '' "
                     "UNION SELECT UserName FROM ta.AppUser")
    return sorted({str(r["N"]) for r in rows if r.get("N")}, key=str.lower)


def read(start=None, end=None, user=None, action=None, text=None, limit: int = 500) -> list[dict]:
    """The newest entries first, from ta.vw_ActivityLog (local times)."""
    from app.services import history_reader as hr
    limit = max(1, min(int(limit or 500), 5000))
    a, b = hr._utc_bounds(hr._day(start), hr._day(end))
    like = lambda v: f"%{v.strip()}%" if v and str(v).strip() else None    # noqa: E731
    u, t = (user.strip() if user and str(user).strip() else None), like(text)
    act = (action or "").strip() or None
    rows = hr._query(
        f"SELECT TOP ({limit}) ActivityLogId, AtUtc, UserName, RoleName, Action, Area, StatusCode, DurationMs, SiteName, "
        "Customer, SensorName, FileName, AnalysisRunId, ReportName, Detail, IpAddress FROM ta.vw_ActivityLog "
        "WHERE (? IS NULL OR AtUtc >= ?) AND (? IS NULL OR AtUtc < ?) AND (? IS NULL OR UserName = ?) "
        "  AND (? IS NULL OR Action = ?) "
        "  AND (? IS NULL OR SiteName LIKE ? OR Customer LIKE ? OR FileName LIKE ? OR ReportName LIKE ? OR Detail LIKE ? "
        "       OR SensorName LIKE ?) "
        "ORDER BY AtUtc DESC, ActivityLogId DESC",
        a, a, b, b, u, u, act, act, t, t, t, t, t, t, t)
    out = []
    for r in rows:
        d = hr._row(r)
        d["At"] = hr._local(r.get("AtUtc"))
        out.append(d)
    return out


def action_counts(start=None, end=None, user=None, text=None) -> dict[str, int]:
    """Entries per action for the same dates, user and search text as read() - all of them, not only the rows shown."""
    from app.services import history_reader as hr
    a, b = hr._utc_bounds(hr._day(start), hr._day(end))
    u = user.strip() if user and str(user).strip() else None
    t = f"%{text.strip()}%" if text and str(text).strip() else None
    rows = hr._query(
        "SELECT Action, COUNT(*) AS N FROM ta.vw_ActivityLog "
        "WHERE (? IS NULL OR AtUtc >= ?) AND (? IS NULL OR AtUtc < ?) AND (? IS NULL OR UserName = ?) "
        "  AND (? IS NULL OR SiteName LIKE ? OR Customer LIKE ? OR FileName LIKE ? OR ReportName LIKE ? OR Detail LIKE ? "
        "       OR SensorName LIKE ?) "
        "GROUP BY Action",
        a, a, b, b, u, u, t, t, t, t, t, t, t)
    return {str(r["Action"]): int(r["N"] or 0) for r in rows if r.get("Action")}


def action_names() -> list[str]:
    return sorted({"Sign in failed", *(a for _, _, a, _ in ACTIONS)})
