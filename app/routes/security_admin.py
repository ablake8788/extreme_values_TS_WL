"""
security_admin.py - the Security tab (admins only): the app's users in the database.

  GET  /api/security/status                 user database there? roles, minimum password length, who you are
  GET  /api/security/users                  all users (never the password hash)
  POST /api/security/users                  add: user_name, password, role, display_name, email, tabs
  POST /api/security/users/<id>             change: role, active, display_name, email, tabs
                                            tabs: the client's pages, e.g. ["analysis", "history"] = TS only
  POST /api/security/users/<id>/password    new password: password

Clients never reach these (security.py CLIENT_BLOCKED). Bodies must be JSON, so a form on
another site cannot post here with the sign-in cookie.
"""
from __future__ import annotations

from flask import Blueprint, jsonify, request, session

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


@security_admin_bp.get("/status")
def status():
    out = user_store.status()
    out.update(roles=list(user_store.ROLES), min_password=user_store.MIN_PASSWORD,
               client_tabs=[{"key": k, "label": v} for k, v in user_store.CLIENT_TABS.items()],
               me=_me(), my_id=session.get("tal_uid"))
    return jsonify(out)


@security_admin_bp.get("/users")
def users():
    return jsonify({"users": user_store.list_users()})


@security_admin_bp.post("/users")
def add_user():
    d = _body()
    user = user_store.create_user(d.get("user_name"), d.get("password"), d.get("role"),
                                  d.get("display_name", ""), d.get("email", ""), by=_me(), tabs=d.get("tabs"))
    return jsonify({"user": user}), 201


@security_admin_bp.post("/users/<int:user_id>")
def change_user(user_id: int):
    d = _body()
    user = user_store.update_user(user_id, by=_me(), self_id=session.get("tal_uid"),
                                  role=d.get("role"), active=d.get("active"),
                                  display_name=d.get("display_name"), email=d.get("email"), tabs=d.get("tabs"))
    return jsonify({"user": user})


@security_admin_bp.post("/users/<int:user_id>/password")
def new_password(user_id: int):
    user_store.set_password(user_id, _body().get("password"), by=_me())
    return jsonify({"ok": True})
