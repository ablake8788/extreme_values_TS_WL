"""
security_admin.py - the Security tab (admins only): the app's users in the database.

  GET  /api/security/status                 user database there? roles, minimum password length, who you are
  GET  /api/security/users                  all users (never the password hash)
  POST /api/security/users                  add: user_name, password, role, display_name, email, tabs
  POST /api/security/users/<id>             change: role, active, display_name, email, tabs
                                            {"active": false} = Deactivate (logical delete), {"active": true} = Activate
                                            tabs: the client's pages, e.g. ["analysis", "history"] = TS only
                                            customers: the client's customers, e.g. ["La-Z-Boy"] - they see
                                            only those customers' runs and summaries, and their own
  POST /api/security/users/<id>/password    new password: password
  GET  /api/security/activity               activity log: ?from=&to=&user=&action=&q=&limit= (newest first)
  GET  /api/security/activity.csv           the same as a CSV file (Excel)
  POST /api/security/activity/reset         {"confirm": true} - empty the activity log (the monthly log files are kept)

Clients never reach these (security.py CLIENT_BLOCKED). Bodies must be JSON, so a form on
another site cannot post here with the sign-in cookie.
"""
from __future__ import annotations

import csv
import io

from flask import Blueprint, Response, g, jsonify, request, session

from app.services import user_store
from app.services.user_store import UserStoreError

security_admin_bp = Blueprint("security_admin", __name__, url_prefix="/api/security")


def _me() -> str:
    return session.get("tal_user") or "local"


def _body() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise UserStoreError("Send the details as JSON.")
    return data


@security_admin_bp.errorhandler(UserStoreError)
def _bad(exc):
    return jsonify({"error": str(exc)}), 400


def _customer_names(st: dict) -> list[str]:
    if not st.get("ready"):
        return []
    try:
        return user_store.customer_names()
    except Exception:                                   # noqa: BLE001 - the list is a convenience only
        return []


@security_admin_bp.get("/status")
def status():
    out = user_store.status()
    out.update(roles=list(user_store.ROLES), min_password=user_store.MIN_PASSWORD,
               client_tabs=[{"key": k, "label": v} for k, v in user_store.CLIENT_ACCESS.items()],
               customers=_customer_names(out),
               me=_me(), my_id=session.get("tal_uid"))
    return jsonify(out)


@security_admin_bp.get("/users")
def users():
    return jsonify({"users": user_store.list_users()})


@security_admin_bp.post("/users")
def add_user():
    d = _body()
    user = user_store.create_user(d.get("user_name"), d.get("password"), d.get("role"),
                                  d.get("display_name", ""), d.get("email", ""), by=_me(), tabs=d.get("tabs"),
                                  customers=d.get("customers"))
    return jsonify({"user": user}), 201


@security_admin_bp.post("/users/<int:user_id>")
def change_user(user_id: int):
    d = _body()
    user = user_store.update_user(user_id, by=_me(), self_id=session.get("tal_uid"),
                                  role=d.get("role"), active=d.get("active"),
                                  display_name=d.get("display_name"), email=d.get("email"), tabs=d.get("tabs"),
                                  customers=d.get("customers"))
    if [k for k in d if d.get(k) is not None] == ["active"]:   # the Activate / Deactivate button
        g.act_detail = f"{user.get('UserName')} {'activated' if user.get('IsActive') else 'deactivated'}"
    return jsonify({"user": user})


def _activity_rows():
    from app.services import activity_log
    a = request.args
    try:
        limit = int(a.get("limit") or 500)
    except ValueError:
        limit = 500
    return activity_log.read(a.get("from"), a.get("to"), a.get("user"), a.get("action"), a.get("q"), limit)


@security_admin_bp.get("/activity")
def activity():
    from app.services import activity_log
    try:
        rows = _activity_rows()
    except Exception as exc:                            # noqa: BLE001
        msg = str(exc)
        if "ActivityLog" in msg or "Invalid object" in msg:
            msg = ("The activity log table is not in the database yet. Run "
                   ".venv\\Scripts\\python.exe -m app.services.db_upgrade (version 1.8).")
        return jsonify({"error": msg[:300], "actions": activity_log.action_names()}), 400
    try:
        users = activity_log.user_names()
    except Exception:                                   # noqa: BLE001 - the list is a convenience only
        users = sorted({r.get("UserName") for r in rows if r.get("UserName")})
    a = request.args
    try:                                                # entries per action, for the Action list
        counts = activity_log.action_counts(a.get("from"), a.get("to"), a.get("user"), a.get("q"))
    except Exception:                                   # noqa: BLE001 - the list works without the counts
        counts = None
    names = sorted(set(activity_log.action_names()) | set(counts or {}))
    return jsonify({"rows": rows, "actions": names, "action_counts": counts, "users": users})


ACTIVITY_COLUMNS = [("At", "Time (local)"), ("UserName", "User"), ("RoleName", "Role"), ("Action", "Action"),
                    ("Area", "Area"), ("SiteName", "Site"), ("Customer", "Customer"), ("SensorName", "Sensor"),
                    ("FileName", "File"), ("AnalysisRunId", "Run"), ("ReportName", "Report"), ("StatusCode", "Result"),
                    ("DurationMs", "ms"), ("Detail", "Detail"), ("IpAddress", "IP address")]


@security_admin_bp.post("/activity/reset")
def activity_reset():
    from flask import g
    from app.services import activity_log
    if _body().get("confirm") is not True:
        raise UserStoreError("Confirm the reset first.")
    try:
        n = activity_log.reset()
    except Exception as exc:                            # noqa: BLE001
        return jsonify({"error": f"The activity log was not reset: {str(exc)[:250]}"}), 400
    g.act_detail = f"{n} entries removed"               # shown in the "Reset activity log" entry
    return jsonify({"removed": n})


@security_admin_bp.get("/activity.csv")
def activity_csv():
    try:
        rows = _activity_rows()
    except Exception as exc:                            # noqa: BLE001
        return jsonify({"error": str(exc)[:300]}), 400
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([h for _, h in ACTIVITY_COLUMNS])
    for r in rows:
        w.writerow(["" if r.get(k) is None else r.get(k) for k, _ in ACTIVITY_COLUMNS])
    return Response("\ufeff" + buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=activity_log.csv"})


@security_admin_bp.post("/users/<int:user_id>/password")
def new_password(user_id: int):
    user_store.set_password(user_id, _body().get("password"), by=_me())
    return jsonify({"ok": True})
