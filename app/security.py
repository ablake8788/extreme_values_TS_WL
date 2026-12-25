"""
security.py - login and server protections for web deployment.

init_security(app) is called from create_app(). In local mode (your PC and
the .exe) it does nothing. In server mode it:
  - requires a login for every page and /api call (password from settings)
  - locks an address out for a few minutes after repeated wrong passwords
  - uses secure session cookies and standard security headers
  - trusts GoDaddy's proxy headers (https, client address)
  - deletes uploaded files older than upload_max_age_hours
  - adds a "Log out" button to the app page
  - two roles: the admin password opens everything; the client password
    opens the analytics and all its reports, without the admin and
    maintenance parts (CLIENT_BLOCKED on the server, CLIENT_HIDDEN on the page)
  - users with their own user name, password and role are kept in the history
    database (ta.AppUser, services/user_store.py) and managed on the Security
    tab by admins. The passwords in config.local.ini keep working next to them
    (admin password = admin, client password = client), so the app can always
    be opened, also when the database is down.
"""
from __future__ import annotations

import hmac
import re
import secrets
import time
from datetime import timedelta
from html import escape
from pathlib import Path

from flask import Response, current_app, jsonify, redirect, request, session
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash

from .server_settings import ServerSettings, load_settings

OPEN_PATHS = {"/login", "/login/check", "/logout", "/healthz"}
CHANGE_PATH = "/account/change-password"          # a temporary password: only this page until it is changed
# what a user with a temporary password may still reach
MUST_CHANGE_OK = {CHANGE_PATH, "/api/account", "/api/account/password", "/logout"}
FORM_MAX_AGE = 2 * 3600  # a sign-in form stays valid for 2 hours
_failures: dict[str, list[float]] = {}

# ------------------------------------------------------------------ roles
ADMIN, CLIENT = "admin", "client"
# Server side: a client gets 403 for these (path prefixes). Everything else is the same as admin.
CLIENT_BLOCKED = (
    "/api/converter/",                      # TS / WL Utility: file converter, save to history database
    "/api/wl/inspect", "/api/wl/export/",   # WL Utility: check an export, download its readings
    "/api/wl/use_converted",
    "/api/source/",                         # Live system (ScyllaDB / InfluxDB); not the API, see CLIENT_ALLOWED
    "/api/due-diligence", "/api/evaluation",  # reports on the app itself
    "/api/history/cost-results/refresh",    # database upkeep (ta.CostResult)
    "/api/ai-report/open-folder",           # opens a folder on the server
    "/static/build_info.json",              # build information
    "/api/security/",                       # Security tab: users and roles
)
# Exceptions to the list above. API (JSON): routes/source.py gives a client only the sites of their customers.
CLIENT_ALLOWED = ("/api/source/api/",)
# The tab pages a client can be given (user_store.CLIENT_TABS) and what each one needs on the server.
# A client without a page gets 403 for its paths (and the tab is hidden).
PAGE_PATHS = {
    "analysis": ("/api/upload", "/api/source/api/load/ts"),              # TS Analysis: upload a file, API
    "wl_analysis": ("/api/wl/upload", "/api/source/api/load/wl"),        # WL Analysis: water leak file, API
    "summary": ("/api/summary/", "/api/history/summary-chart"),          # Analytics Summary
}
USER_RECHECK_SECONDS = 300   # a database user who is disabled or changed is signed out / updated within 5 minutes
# Page side: what a client does not see (the same parts as CLIENT_BLOCKED).
CLIENT_HIDDEN = ", ".join([
    '#talTabs [data-tab="utility"]', '#talTabs [data-tab="wl_utility"]', "#utilityPanel", "#wlUtilityPanel",
    ".source-live", "#liveSource",
    "#dueDiligencePanel", "#evaluationPanel",
    '[data-su="costfill"]', 'label.su-check:has([data-su="costall"])', '[data-su="costmsg"]',
    '[data-act="folder"]',
    'body > button[aria-label="Build information"]',
    '#talTabs [data-tab="security"]', "#securityPanel", '#talTabs [data-tab="activity"]', "#activityPanel",
])
_last_cleanup = [0.0]


def init_security(app):
    settings = load_settings()
    app.config["APP_MODE"] = settings.mode
    if not settings.is_server:
        return app
    settings.validate()

    app.secret_key = settings.secret_key
    app.config.update(
        SESSION_COOKIE_NAME="tswl_session",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=settings.secure_cookies,
        PERMANENT_SESSION_LIFETIME=timedelta(hours=settings.session_hours),
    )
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    app.extensions["tal_settings"] = settings

    app.add_url_rule("/login", "tal_login", _login_view, methods=["GET", "POST"])
    app.add_url_rule("/login/check", "tal_login_check", _login_check_view)
    app.add_url_rule("/logout", "tal_logout", _logout_view, methods=["GET", "POST"])
    app.add_url_rule(CHANGE_PATH, "tal_change_password", _change_view, methods=["GET", "POST"])
    app.add_url_rule("/healthz", "tal_health", lambda: ("ok", 200, {"Content-Type": "text/plain"}))
    app.before_request(_guard)
    app.after_request(_after)
    return app


# ------------------------------------------------------------------ guard
def _settings() -> ServerSettings:
    return current_app.extensions["tal_settings"]


def _form_signer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(current_app.secret_key, salt="tal-login-form")


def _guard():
    _cleanup_uploads()
    if request.path in OPEN_PATHS or request.path.startswith("/static/img/"):   # the logo shows on the sign-in page
        return None
    if session.get("tal_auth") and not _user_still_ok():
        session.clear()
    if session.get("tal_auth") and session.get("tal_must_change") and request.path not in MUST_CHANGE_OK \
            and not request.path.startswith("/static/"):
        if request.path.startswith("/api/"):
            return jsonify({"error": "Choose your own password first (your password is temporary)."}), 403
        return redirect(CHANGE_PATH + "?next=" + _safe_next(request.path))
    if session.get("tal_auth"):
        if role() == CLIENT and _client_blocked():
            if request.path.startswith("/api/") or request.path.startswith("/static/"):
                return jsonify({"error": "This part of the app is not available for your account."}), 403
            return ("This page is not available for your account.", 403, {"Content-Type": "text/plain"})
        return None
    if request.path.startswith("/api/"):
        return jsonify({"error": "Your session has ended. Please log in again."}), 401
    return redirect("/login?next=" + _safe_next(request.path))


def role() -> str:
    """admin or client. Sessions from before roles existed were signed in with the admin password."""
    return CLIENT if session.get("tal_role") == CLIENT else ADMIN


def tabs() -> list[str]:
    """The tab pages of the signed-in client (all of them for the shared client password)."""
    from .services.user_store import CLIENT_TABS
    have = session.get("tal_tabs")
    return [k for k in CLIENT_TABS if k in have] if isinstance(have, list) and have else list(CLIENT_TABS)


def api_allowed() -> bool:
    """May the signed-in client load from the API ("API load" on the Security tab)? No list saved = everything."""
    have = session.get("tal_tabs")
    return "api" in have if isinstance(have, list) and have else True


def client_scope():
    """None = no limit on the data (admins, local mode). For a client: {"customers": [...], "user": name} -
    they see the runs and summaries of these customers (ta.AppUserCustomer) and the ones they saved themselves.
    The shared client password from config.local.ini has no customers: only what it saved itself."""
    try:
        if not session.get("tal_auth") or role() != CLIENT:
            return None
    except RuntimeError:                                                 # no request (tests, command line)
        return None
    custs = session.get("tal_customers")
    return {"customers": [str(c) for c in custs] if isinstance(custs, list) else [],
            "user": session.get("tal_user") or ""}


def customer_allowed(scope, customer) -> bool:
    """Is this customer one of the client's? (None = no limit.) No customer name = no."""
    if scope is None:
        return True
    cust = str(customer or "").strip().lower()
    return bool(cust) and cust in {c.strip().lower() for c in scope["customers"]}


def scope_allows(scope, customer, saved_by) -> bool:
    """May a client with this scope see a run / summary of this customer, saved by this user?"""
    if scope is None:
        return True
    if saved_by and scope["user"] and str(saved_by) == scope["user"]:
        return True
    cust = str(customer or "").strip().lower()
    return bool(cust) and cust in {c.strip().lower() for c in scope["customers"]}


_RUN_PATH = re.compile(r"^/api/history/runs/(\d+)/")
_SUMMARY_PATH = re.compile(r"^/api/summary/(\d+)(/|$)")


def _data_blocked() -> bool:
    """For a client: does this request open a run or saved summary of another customer?"""
    sc = client_scope()
    if sc is None:
        return False
    path, ids = request.path, []
    m = _RUN_PATH.match(path)
    if m:
        ids = [int(m.group(1))]
    elif request.method == "POST" and path in ("/api/history/summary-chart", "/api/history/save-report", "/api/summary/generate"):
        body = request.get_json(silent=True) or {}
        raw = body.get("run_ids") or body.get("runs") or ([body["run_id"]] if body.get("run_id") else [])
        try:
            ids = [int(x) for x in (raw if isinstance(raw, list) else [raw])]
        except (TypeError, ValueError):
            return True
    if ids:
        from .services import history_reader as hr
        try:
            return hr.allowed_run_ids(ids) != set(ids)
        except Exception:                                                # noqa: BLE001 - cannot check: refuse
            return True
    m = _SUMMARY_PATH.match(path)
    if m:
        from .services import summary_store as st
        try:
            own = st.owner(int(m.group(1)))
        except Exception:                                                # noqa: BLE001
            return True
        return own is None or not scope_allows(sc, own[0], own[1])
    return False


def client_kinds() -> set[str]:
    """Which saved runs the signed-in user may see: {"ts", "wl"} for admins and local mode;
    for a client, TS if they have a TS page, WL if they have a WL page."""
    try:
        if not session.get("tal_auth") or role() != CLIENT:
            return {"ts", "wl"}
    except RuntimeError:                                                 # no request (tests, command line)
        return {"ts", "wl"}
    have = set(tabs())
    out = set()
    if {"analysis", "history"} & have:
        out.add("ts")
    if {"wl_analysis", "wl_history"} & have:
        out.add("wl")
    return out or {"ts", "wl"}                                           # Summary only: everything it shows


def _page_blocked() -> bool:
    """For a client: does this request belong to a tab page they were not given?"""
    have, path = set(tabs()), request.path
    for page, prefixes in PAGE_PATHS.items():
        if page not in have and any(path == p.rstrip("/") or path.startswith(p) for p in prefixes):
            return True
    if path == "/wl":                                                    # the WL tabs' frames
        view = request.args.get("view") or "analysis"
        return ("wl_history" if view == "history" else "wl_analysis") not in have
    if path.startswith("/api/history/") and path not in ("/api/history/status",):
        kind = (request.args.get("kind") or "").lower()
        if kind == "ts":
            return "history" not in have
        if kind == "wl":
            return "wl_history" not in have
        if path.startswith("/api/history/save-"):                        # Save to history: from an Analysis page
            return not ({"analysis", "wl_analysis"} & have)
        if path.startswith("/api/history/filters") or path == "/api/history/runs":
            return not {"history", "wl_history"} <= have                 # all runs = both histories
        return not ({"history", "wl_history", "summary"} & have)        # one run: any history page
    return False


def _user_still_ok() -> bool:
    """Database users: still there and active? Their role may have changed. Checked every few minutes."""
    uid = session.get("tal_uid")
    if not uid or time.time() - session.get("tal_checked", 0) < USER_RECHECK_SECONDS:
        return True
    from .services import user_store
    try:
        user = user_store.get_user(uid)
    except Exception:                               # noqa: BLE001 - database down: keep the sign-in for now
        return True
    if not user or not user["IsActive"]:
        return False
    session["tal_role"] = user["RoleName"]
    session["tal_tabs"] = user.get("AllowedTabs")
    session["tal_customers"] = user.get("Customers") or []
    session["tal_must_change"] = bool(user.get("MustChangePassword"))
    session["tal_checked"] = time.time()
    return True


def _client_blocked() -> bool:
    path = request.path
    if path.startswith("/api/source/api/") and not api_allowed():
        return True
    if not path.startswith(CLIENT_ALLOWED) and any(path == p.rstrip("/") or path.startswith(p) for p in CLIENT_BLOCKED):
        return True
    if path == "/wl" and request.args.get("view") == "utility":         # WL Utility page
        return True
    return _page_blocked() or _data_blocked()


def _safe_next(path: str) -> str:
    if not path or not path.startswith("/") or path.startswith("//") or path.startswith("/login"):
        return "/"
    return path


def _after(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    if _settings().secure_cookies:
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
    if (session.get("tal_auth") and response.mimetype == "text/html"
            and not response.direct_passthrough and request.path not in OPEN_PATHS and request.path != CHANGE_PATH):
        body = response.get_data()
        if b"</body>" in body and b"tal-logout" not in body:
            if role() == CLIENT and b"<head>" in body:    # in <head>: the page's scripts see TAL_ROLE before they run
                body = body.replace(b"<head>", b"<head>" + _client_snippet(), 1)
            response.set_data(body.replace(b"</body>", _LOGOUT_SNIPPET + _account_script() + b"</body>", 1))
    return response


def _account_script() -> bytes:
    """The user menu at the top right (static/js/account.js): icon, My account, change password, Log out."""
    try:
        v = int((Path(current_app.static_folder) / "js" / "account.js").stat().st_mtime)
    except OSError:
        v = 0
    return f'<script src="/static/js/account.js?v={v}" defer></script>'.encode("ascii")


_LOGOUT_SNIPPET = (
    b'<form method="post" action="/logout" class="tal-logout" style="position:fixed;top:14px;right:16px;'
    b'z-index:60;margin:0"><button type="submit" style="height:32px;padding:0 14px;border-radius:6px;'
    b'border:1px solid rgba(255,255,255,.35);background:rgba(255,255,255,.08);color:#fff;font:600 13px '
    b'\'Segoe UI\',Arial,sans-serif;cursor:pointer">Log out</button></form>'
)


def _client_snippet() -> bytes:
    import json
    from .services.user_store import CLIENT_TABS
    hidden = [CLIENT_HIDDEN] + [f'#talTabs [data-tab="{k}"]' for k in CLIENT_TABS if k not in tabs()]
    if not api_allowed():                                               # only "Upload file" is left: no choice to show
        hidden += [".source-toggle", "#apiSource"]
    return ("<style>" + ", ".join(hidden) + " { display: none !important; }</style>"
            f"<script>window.TAL_ROLE = 'client'; window.TAL_TABS = {json.dumps(tabs())};</script>").encode("utf-8")


# ------------------------------------------------------------------ login
def _client() -> str:
    return request.remote_addr or "unknown"


def _locked_for() -> int:
    s = _settings()
    now = time.time()
    recent = [t for t in _failures.get(_client(), []) if now - t < s.lockout_minutes * 60]
    _failures[_client()] = recent
    if len(recent) >= s.max_login_attempts:
        return int(s.lockout_minutes * 60 - (now - recent[0])) + 1
    return 0


def _matches(given: str, plain: str, hashed: str) -> bool:
    if hashed:
        try:
            return check_password_hash(hashed, given)
        except (ValueError, TypeError):
            return False
    if not plain:
        return False
    return hmac.compare_digest(given.encode("utf-8"), plain.encode("utf-8"))


def _role_for(given: str) -> str | None:
    """admin for the admin password, client for the client password, None otherwise."""
    s = _settings()
    if _matches(given, s.password, s.password_hash):
        return ADMIN
    if _matches(given, s.client_password, s.client_password_hash):
        return CLIENT
    return None


def _password_ok(given: str) -> bool:
    return _role_for(given) is not None


def _sign_in(user_name: str, given: str):
    """(role, user name, database user id, pages, customers) for a right sign-in, else None.
    A user name that belongs to a database user signs in only with that user's own password - never with
    the passwords in config.local.ini. Any other user name: the admin / client password from config.local.ini
    (also when the database is down)."""
    from .services import user_store
    if user_name and user_store.enabled():
        try:
            if user_store.exists(user_name):
                user = user_store.authenticate(user_name, given)
                if not user:
                    return None
                return (user["RoleName"], user["UserName"], user["AppUserId"], user.get("AllowedTabs"),
                        user.get("Customers") or [], bool(user.get("MustChangePassword")))
        except Exception as exc:                    # noqa: BLE001 - database down: only the config passwords work
            current_app.logger.warning("User database sign-in not available: %s", str(exc)[:200])
    who = _role_for(given)
    if who:
        return who, (admin_name() if who == ADMIN else "Client"), None, None, [], False
    return None


# The user name is checked for the users in the database (Security tab). With the
# admin password from config.local.ini, whatever is typed there, the signed-in user is DEFAULT_USER.
DEFAULT_USER = "Alex"          # used when [server] admin_name is not set


def admin_name() -> str:
    """The name shown for the admin password from config.local.ini ([server] admin_name, default Alex)."""
    try:
        return getattr(_settings(), "admin_name", "") or DEFAULT_USER
    except Exception:                                   # noqa: BLE001
        return DEFAULT_USER


def _render_login(nxt: str, error: str = "", status: int = 200, detail: str = "", user: str = "") -> Response:
    # The form carries its own signed, time-limited token, so it does not
    # depend on a cookie surviving between showing and submitting the form.
    token = _form_signer().dumps(secrets.token_hex(8))
    extra = f'<p class="err" role="alert">{escape(error)}</p>' if error else ""
    if detail:
        extra += f'<p class="detail">{escape(detail)}</p>'
    html = (_LOGIN_HTML.replace("{{csrf}}", token).replace("{{next}}", escape(nxt))
            .replace("{{user}}", escape((user or "")[:80])).replace("{{error}}", extra))
    return Response(html, status=status, mimetype="text/html")


def _login_view():
    nxt = _safe_next(request.values.get("next", "/"))
    if session.get("tal_auth"):
        return redirect(nxt)
    if request.method != "POST":
        return _render_login(nxt)
    typed = request.form.get("username", "").strip()      # shown again on errors
    wait = _locked_for()
    if wait:
        return _render_login(nxt, f"Too many attempts. Try again in {max(1, round(wait / 60))} minute(s).", 401, user=typed)
    try:
        _form_signer().loads(request.form.get("csrf", ""), max_age=FORM_MAX_AGE)
    except SignatureExpired:
        return _render_login(nxt, "The form expired. Please try again.", 401, user=typed)
    except BadSignature:
        return _render_login(nxt, "The form was not valid. Please try again.", 401, user=typed)
    found = _sign_in(typed, request.form.get("password", ""))
    if found:
        who, name, uid, pages, customers, must_change = found
        session.clear()
        session.permanent = True
        session["tal_auth"] = True
        session["tal_role"] = CLIENT if who == CLIENT else ADMIN
        session["tal_user"] = name
        if pages:
            session["tal_tabs"] = pages
        session["tal_customers"] = customers
        if must_change:
            session["tal_must_change"] = True
        if uid:
            session["tal_uid"] = uid
            session["tal_checked"] = time.time()
        _failures.pop(_client(), None)
        # Confirm the browser really kept the sign-in before going on.
        return redirect("/login/check?next=" + nxt)
    _failures.setdefault(_client(), []).append(time.time())
    time.sleep(0.4)
    return _render_login(nxt, "That user name or password is not correct.", 401, user=typed)


def _login_check_view():
    nxt = _safe_next(request.args.get("next", "/"))
    if session.get("tal_auth"):
        return redirect(nxt)
    # Password was right, but the browser did not send the sign-in cookie back.
    s = _settings()
    detail = (f"Diagnostics: address={request.host_url} scheme={request.scheme} "
              f"secure_cookies={s.secure_cookies} forwarded_proto={request.headers.get('X-Forwarded-Proto', '-')} "
              f"cookie_received={'yes' if request.cookies else 'no'}")
    msg = ("Your password was accepted, but your browser did not keep the sign-in. "
           "Open the site at https://" + (s.domain or request.host) + " (with the padlock), "
           "allow cookies for it, and try again.")
    return _render_login(nxt, msg, 401, detail)


def _render_change(nxt: str, error: str = "", status: int = 200) -> Response:
    token = _form_signer().dumps(secrets.token_hex(8))
    extra = f'<p class="err" role="alert">{escape(error)}</p>' if error else ""
    from .services.user_store import MIN_PASSWORD
    html = (_CHANGE_HTML.replace("{{csrf}}", token).replace("{{next}}", escape(nxt))
            .replace("{{user}}", escape(session.get("tal_user") or "")).replace("{{min}}", str(MIN_PASSWORD))
            .replace("{{error}}", extra))
    return Response(html, status=status, mimetype="text/html")


def _change_view():
    """Choose your own password: shown after signing in with a temporary password (set by an admin)."""
    nxt = _safe_next(request.values.get("next", "/"))
    if not session.get("tal_auth"):
        return redirect("/login?next=" + nxt)
    if not session.get("tal_must_change"):
        return redirect(nxt)
    if request.method != "POST":
        return _render_change(nxt)
    wait = _locked_for()
    if wait:
        return _render_change(nxt, f"Too many attempts. Try again in {max(1, round(wait / 60))} minute(s).", 401)
    try:
        _form_signer().loads(request.form.get("csrf", ""), max_age=FORM_MAX_AGE)
    except (SignatureExpired, BadSignature):
        return _render_change(nxt, "The form expired. Please try again.", 401)
    cur, new, again = (request.form.get(k, "") for k in ("current", "new", "again"))
    if new != again:
        return _render_change(nxt, "The new password and its confirmation are not the same.", 400)
    from .services import user_store
    try:
        user_store.change_own_password(session.get("tal_uid"), cur, new, by=session.get("tal_user") or "")
    except user_store.UserStoreError as exc:
        if "current password" in str(exc):
            _failures.setdefault(_client(), []).append(time.time())
            time.sleep(0.4)
        return _render_change(nxt, str(exc), 400)
    except Exception:                                  # noqa: BLE001
        return _render_change(nxt, "The password could not be changed right now. Please try again.", 500)
    session["tal_must_change"] = False
    return redirect(nxt)


def _logout_view():
    session.clear()
    return redirect("/login")


# ------------------------------------------------------------------ uploads
def _cleanup_uploads():
    now = time.time()
    if now - _last_cleanup[0] < 600:
        return
    _last_cleanup[0] = now
    try:
        from .config import Config
        folder = Path(Config.UPLOAD_DIR)
    except Exception:
        return
    max_age = _settings().upload_max_age_hours * 3600
    if not folder.is_dir():
        return
    for f in folder.iterdir():
        try:
            if f.is_file() and now - f.stat().st_mtime > max_age:
                f.unlink()
        except OSError:
            pass


_LOGIN_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>Sign in - Extreme &amp; Change Analytics Lab</title>
<style>
  :root { --g:#1f2a33; --line:#d5dbe1; --signal:#2f6fed; --muted:#5d6975; }
  * { box-sizing: border-box; }
  body { margin:0; min-height:100vh; display:grid; grid-template-rows:auto 1fr auto; background:#edf0f3; color:var(--g);
         font-family:"Segoe UI Variable Text","Segoe UI",system-ui,Arial,sans-serif; }
  header { color:#eef2f5; border-bottom:3px solid var(--signal);
           background:repeating-linear-gradient(90deg,rgba(255,255,255,.035) 0 1px,transparent 1px 3px),
                      linear-gradient(180deg,#334350,var(--g)); }
  header > div { max-width:1100px; margin:0 auto; padding:20px 24px; display:flex; align-items:center; gap:16px; }
  .mark { width:44px; height:44px; border-radius:9px; display:grid; place-items:center;
          background:linear-gradient(145deg,#b9c3cc,#7e8a96 55%,#aab5bf); color:var(--g);
          font:700 19px Bahnschrift,"Segoe UI",Arial,sans-serif; box-shadow:inset 0 1px 0 rgba(255,255,255,.6); }
  header small { display:block; color:#a9b6c2; font:13px Bahnschrift,"Segoe UI",Arial,sans-serif; }
  header strong { font:600 20px Bahnschrift,"Segoe UI",Arial,sans-serif; }
  main { display:grid; place-items:start center; padding:56px 16px; }
  form { width:100%; max-width:380px; background:#fff; border:1px solid var(--line); border-radius:6px; padding:28px; }
  h1 { font:600 21px Bahnschrift,"Segoe UI",Arial,sans-serif; margin:0 0 4px; }
  p.sub { margin:0 0 20px; color:var(--muted); font-size:13.5px; }
  label + input + label, input + label { margin-top:14px; }
  label { display:block; font-size:12.5px; font-weight:600; color:#3a4753; margin-bottom:6px; }
  input[type=password], input[type=text] { width:100%; height:40px; padding:0 12px; border:1px solid var(--line); border-radius:6px; font:inherit; font-size:15px; }
  input[type=password]:focus, input[type=text]:focus { outline:none; border-color:var(--signal); box-shadow:0 0 0 3px rgba(47,111,237,.18); }
  button { margin-top:16px; width:100%; height:42px; border:0; border-radius:6px; background:var(--signal); color:#fff;
           font:600 15px "Segoe UI",Arial,sans-serif; cursor:pointer; }
  button:hover { background:#2159c9; }
  .err { margin:0 0 14px; padding:9px 12px; border-radius:6px; background:#fde5e3; color:#a1261c; font-size:13.5px; }
  .detail { margin:-6px 0 14px; font:11.5px Consolas,monospace; color:#5d6975; word-break:break-all; }
  .logo { height:64px; width:auto; display:block; border-radius:8px; box-shadow:0 2px 8px rgba(0,0,0,.35);
          margin-left:-12px; margin-right:30px; }
  footer { text-align:center; padding:18px 16px 24px; color:#5d6975; font-size:12.5px; }
</style></head>
<body>
<header><div><img class="logo" src="/static/img/titanium_logo_web.png" alt="Titanium Analytics"><div><small>Titanium Analytics</small><strong>Extreme &amp; Change Analytics Lab</strong></div></div></header>
<main>
<form method="post" action="/login">
  <h1>Sign in</h1>
  <p class="sub">Enter your user name and the access password to continue.</p>
  {{error}}
  <label for="username">User name</label>
  <input type="text" id="username" name="username" value="{{user}}" autocomplete="username" maxlength="80" spellcheck="false" autofocus>
  <label for="password">Password</label>
  <input type="password" id="password" name="password" autocomplete="current-password" required>
  <input type="hidden" name="csrf" value="{{csrf}}">
  <input type="hidden" name="next" value="{{next}}">
  <button type="submit">Sign in</button>
</form>
</main>
<footer>&copy; 2026 Titanium Analytics. Copyright protected. All rights reserved.</footer>
</body></html>
"""

_CHANGE_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>Choose your password - Extreme &amp; Change Analytics Lab</title>
<style>
  :root { --g:#1f2a33; --line:#d5dbe1; --signal:#2f6fed; --muted:#5d6975; }
  * { box-sizing: border-box; }
  body { margin:0; min-height:100vh; display:grid; grid-template-rows:auto 1fr auto; background:#edf0f3; color:var(--g);
         font-family:"Segoe UI Variable Text","Segoe UI",system-ui,Arial,sans-serif; }
  header { color:#eef2f5; border-bottom:3px solid var(--signal);
           background:repeating-linear-gradient(90deg,rgba(255,255,255,.035) 0 1px,transparent 1px 3px),
                      linear-gradient(180deg,#334350,var(--g)); }
  header > div { max-width:1100px; margin:0 auto; padding:20px 24px; display:flex; align-items:center; gap:16px; }
  .mark { width:44px; height:44px; border-radius:9px; display:grid; place-items:center;
          background:linear-gradient(145deg,#b9c3cc,#7e8a96 55%,#aab5bf); color:var(--g);
          font:700 19px Bahnschrift,"Segoe UI",Arial,sans-serif; box-shadow:inset 0 1px 0 rgba(255,255,255,.6); }
  header small { display:block; color:#a9b6c2; font:13px Bahnschrift,"Segoe UI",Arial,sans-serif; }
  header strong { font:600 20px Bahnschrift,"Segoe UI",Arial,sans-serif; }
  main { display:grid; place-items:start center; padding:56px 16px; }
  form { width:100%; max-width:380px; background:#fff; border:1px solid var(--line); border-radius:6px; padding:28px; }
  h1 { font:600 21px Bahnschrift,"Segoe UI",Arial,sans-serif; margin:0 0 4px; }
  p.sub { margin:0 0 20px; color:var(--muted); font-size:13.5px; }
  label + input + label, input + label { margin-top:14px; }
  label { display:block; font-size:12.5px; font-weight:600; color:#3a4753; margin-bottom:6px; }
  input[type=password], input[type=text] { width:100%; height:40px; padding:0 12px; border:1px solid var(--line); border-radius:6px; font:inherit; font-size:15px; }
  input[type=password]:focus, input[type=text]:focus { outline:none; border-color:var(--signal); box-shadow:0 0 0 3px rgba(47,111,237,.18); }
  button { margin-top:16px; width:100%; height:42px; border:0; border-radius:6px; background:var(--signal); color:#fff;
           font:600 15px "Segoe UI",Arial,sans-serif; cursor:pointer; }
  button:hover { background:#2159c9; }
  .err { margin:0 0 14px; padding:9px 12px; border-radius:6px; background:#fde5e3; color:#a1261c; font-size:13.5px; }
  .detail { margin:-6px 0 14px; font:11.5px Consolas,monospace; color:#5d6975; word-break:break-all; }
  .logo { height:64px; width:auto; display:block; border-radius:8px; box-shadow:0 2px 8px rgba(0,0,0,.35);
          margin-left:-12px; margin-right:30px; }
  footer { text-align:center; padding:18px 16px 24px; color:#5d6975; font-size:12.5px; }
</style></head>
<body>
<header><div><img class="logo" src="/static/img/titanium_logo_web.png" alt="Titanium Analytics"><div><small>Titanium Analytics</small><strong>Extreme &amp; Change Analytics Lab</strong></div></div></header>
<main>
<form method="post" action="/account/change-password">
  <h1>Choose your own password</h1>
  <p class="sub">You signed in as <b>{{user}}</b> with a temporary password. Choose your own password to continue.</p>
  {{error}}
  <label for="current">Temporary password (the one you just used)</label>
  <input type="password" id="current" name="current" autocomplete="current-password" required autofocus>
  <label for="new">New password</label>
  <input type="password" id="new" name="new" autocomplete="new-password" minlength="{{min}}" required>
  <p class="sub" style="margin:6px 0 0;font-size:12.5px">At least {{min}} characters, different from the temporary one. Only you will know it.</p>
  <label for="again">New password again</label>
  <input type="password" id="again" name="again" autocomplete="new-password" minlength="{{min}}" required>
  <input type="hidden" name="csrf" value="{{csrf}}">
  <input type="hidden" name="next" value="{{next}}">
  <button type="submit">Save my password and continue</button>
  <p class="sub" style="margin:14px 0 0;text-align:center"><a href="/logout" style="color:#5d6975">Log out instead</a></p>
</form>
</main>
<footer>&copy; 2026 Titanium Analytics. Copyright protected. All rights reserved.</footer>
</body></html>
"""

