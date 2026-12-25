"""
account.py - "My account" for the signed-in user (admins and clients): the user menu at the top right.

  GET  /api/account            who you are: user name, name, email, role, pages, customers, last sign-in
  POST /api/account            change your own name and email: {"display_name", "email"}
  POST /api/account/password   change your own password: {"current", "new"}

Database users only (ta.AppUser). The shared passwords in config.local.ini (admin "Alex" and the shared
client sign-in) have no account to change here: they are changed in config.local.ini on the server.
Wrong current passwords count towards the same lockout as the sign-in page.
"""
from __future__ import annotations

import time

from flask import Blueprint, current_app, jsonify, request, session

from app.services import user_store
from app.services.user_store import UserStoreError

account_bp = Blueprint("account", __name__, url_prefix="/api/account")


def _uid():
    return session.get("tal_uid")


def _body() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise UserStoreError("Send the details as JSON.")
    return data


@account_bp.errorhandler(UserStoreError)
def _bad(exc):
    return jsonify({"error": str(exc)}), 400


@account_bp.get("")
def me():
    role = session.get("tal_role") or ("local" if current_app.config.get("APP_MODE") != "server" else "")
    out = {"user": session.get("tal_user") or "local", "role": role, "account": False,
           "min_password": user_store.MIN_PASSWORD, "pages": [], "customers": []}
    if role == "client":
        from app.security import api_allowed, tabs
        out["pages"] = [user_store.CLIENT_TABS[k] for k in tabs()] + (["API load"] if api_allowed() else [])
        out["customers"] = list(session.get("tal_customers") or [])
    if _uid():
        try:
            u = user_store.get_user(_uid())
        except Exception:                               # noqa: BLE001 - database down: show what the session knows
            u = None
        if u:
            out.update(account=True, display_name=u.get("DisplayName") or "", email=u.get("Email") or "",
                       last_login=u.get("LastLoginAt"), user=u["UserName"], role=u["RoleName"])
            if u["RoleName"] == "client":
                out["pages"] = [user_store.CLIENT_ACCESS[k] for k in u.get("AllowedTabs") or []]
                out["customers"] = u.get("Customers") or []
    if not out["account"]:
        out["note"] = ("This sign-in uses a shared password from config.local.ini on the server, not a personal "
                       "account, so it cannot be changed here. Ask the administrator for a personal user.")
    return jsonify(out)


@account_bp.post("")
def update_me():
    if not _uid():
        raise UserStoreError("This sign-in has no personal account to change.")
    d = _body()
    u = user_store.update_user(_uid(), by=session.get("tal_user") or "", self_id=_uid(),
                               display_name=d.get("display_name", ""), email=d.get("email", ""))
    return jsonify({"display_name": u.get("DisplayName") or "", "email": u.get("Email") or ""})


@account_bp.post("/password")
def change_password():
    from app import security
    if not _uid():
        raise UserStoreError("This sign-in has no personal account; its password is set in config.local.ini on the server.")
    wait = security._locked_for() if current_app.config.get("APP_MODE") == "server" else 0
    if wait:
        raise UserStoreError(f"Too many wrong passwords. Try again in {max(1, round(wait / 60))} minute(s).")
    d = _body()
    if str(d.get("new") or "") != str(d.get("confirm", d.get("new")) or ""):
        raise UserStoreError("The new password and its confirmation are not the same.")
    try:
        user_store.change_own_password(_uid(), d.get("current"), d.get("new"), by=session.get("tal_user") or "")
    except UserStoreError as exc:
        if "current password" in str(exc):
            security._failures.setdefault(security._client(), []).append(time.time())
            time.sleep(0.4)
        raise
    session["tal_must_change"] = False                  # a temporary password is replaced now
    return jsonify({"ok": True})
