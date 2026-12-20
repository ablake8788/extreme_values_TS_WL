"""Users and roles in the database: sign-in, the Security tab API, and what clients cannot reach.
The database itself is replaced by fakes (no SQL Server needed)."""
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest

from app import create_app
from app.services import user_store
from app.services.user_store import UserStoreError

KEYS = ["APP_MODE", "APP_PASSWORD", "APP_PASSWORD_HASH", "APP_SECRET_KEY", "APP_DOMAIN",
        "APP_SECURE_COOKIES", "APP_CONFIG_LOCAL", "APP_CLIENT_PASSWORD"]

USERS = {
    "maria": {"AppUserId": 7, "UserName": "maria", "RoleName": "client", "IsActive": True, "pw": "maria-password-1"},
    "boss": {"AppUserId": 8, "UserName": "boss", "RoleName": "admin", "IsActive": True, "pw": "boss-password-1"},
    "tsonly": {"AppUserId": 9, "UserName": "tsonly", "RoleName": "client", "IsActive": True, "pw": "ts-password-11",
               "AllowedTabs": ["analysis", "history"]},
    "wlonly": {"AppUserId": 10, "UserName": "wlonly", "RoleName": "client", "IsActive": True, "pw": "wl-password-11",
               "AllowedTabs": ["wl_analysis", "wl_history", "summary"]},
}


@pytest.fixture(autouse=True)
def env(monkeypatch, tmp_path):
    for k in KEYS:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("APP_CONFIG_LOCAL", str(tmp_path / "none.ini"))
    import app.security as sec
    sec._failures.clear()
    users = {k: dict(v) for k, v in USERS.items()}

    def authenticate(name, pw):
        u = users.get(name)
        return {k: v for k, v in u.items() if k != "pw"} if u and u["IsActive"] and u["pw"] == pw else None

    def get_user(uid):
        return next(({k: v for k, v in u.items() if k != "pw"} for u in users.values() if u["AppUserId"] == uid), None)

    monkeypatch.setattr(user_store, "enabled", lambda: True)
    monkeypatch.setattr(user_store, "authenticate", authenticate)
    monkeypatch.setattr(user_store, "get_user", get_user)
    yield users


def app_client(monkeypatch):
    monkeypatch.setenv("APP_MODE", "server")
    monkeypatch.setenv("APP_PASSWORD", "s3cret-pass")
    monkeypatch.setenv("APP_SECRET_KEY", "x" * 32)
    return create_app().test_client()


def login(c, user, pw):
    token = re.search(r'name="csrf" value="([^"]+)"', c.get("/login").data.decode()).group(1)
    return c.post("/login", data={"username": user, "password": pw, "csrf": token, "next": "/"})


def test_database_user_signs_in_with_their_role(monkeypatch):
    c = app_client(monkeypatch)
    assert login(c, "maria", "maria-password-1").status_code == 302
    with c.session_transaction() as s:
        assert (s["tal_role"], s["tal_user"], s["tal_uid"]) == ("client", "maria", 7)
    assert c.post("/api/security/users", json={}).status_code == 403
    assert c.post("/api/converter/inspect", json={}).status_code == 403
    page = c.get("/").data.decode()
    assert page.index("TAL_ROLE") < page.index("security_admin.js")     # role known before the scripts run


def test_database_admin_reaches_security(monkeypatch):
    monkeypatch.setattr(user_store, "list_users", lambda: [{"AppUserId": 8, "UserName": "boss"}])
    c = app_client(monkeypatch)
    login(c, "boss", "boss-password-1")
    r = c.get("/api/security/users")
    assert r.status_code == 200 and r.get_json()["users"][0]["UserName"] == "boss"
    assert "TAL_ROLE" not in c.get("/").data.decode()


def test_wrong_database_password_fails(monkeypatch):
    c = app_client(monkeypatch)
    r = login(c, "maria", "nope-nope-nope")
    assert r.status_code == 401 and "user name or password is not correct" in r.data.decode()


def test_database_down_still_lets_the_config_admin_in(monkeypatch):
    def down(*a):
        raise UserStoreError("database down")
    monkeypatch.setattr(user_store, "authenticate", down)
    c = app_client(monkeypatch)
    assert login(c, "maria", "maria-password-1").status_code == 401
    assert login(c, "", "s3cret-pass").status_code == 302


def test_disabled_user_is_signed_out_and_role_change_applies(monkeypatch, env):
    import app.security as sec
    c = app_client(monkeypatch)
    login(c, "maria", "maria-password-1")
    env["maria"]["RoleName"] = "admin"
    with c.session_transaction() as s:
        s["tal_checked"] = 0                                  # as if the check is due
    c.get("/")
    with c.session_transaction() as s:
        assert s["tal_role"] == "admin"
    env["maria"]["IsActive"] = False
    with c.session_transaction() as s:
        s["tal_checked"] = 0
    r = c.get("/")
    assert r.status_code == 302 and "/login" in r.headers["Location"]
    assert sec.USER_RECHECK_SECONDS <= 600


def test_security_api_add_change_password(monkeypatch):
    calls = {}
    monkeypatch.setattr(user_store, "create_user", lambda *a, **k: calls.setdefault("create", (a, k)) and {"UserName": a[0]})
    monkeypatch.setattr(user_store, "update_user", lambda uid, **k: calls.setdefault("update", (uid, k)) and {"UserName": "x"})
    monkeypatch.setattr(user_store, "set_password", lambda uid, pw, by="": calls.setdefault("pw", (uid, pw, by)))
    c = app_client(monkeypatch)
    login(c, "boss", "boss-password-1")
    r = c.post("/api/security/users", json={"user_name": "acme", "password": "x" * 12, "role": "client"})
    assert r.status_code == 201 and calls["create"][0][:3] == ("acme", "x" * 12, "client") and calls["create"][1]["by"] == "boss"
    assert c.post("/api/security/users/7", json={"active": False}).status_code == 200
    assert calls["update"][0] == 7 and calls["update"][1]["active"] is False and calls["update"][1]["self_id"] == 8
    assert c.post("/api/security/users/7/password", json={"password": "y" * 12}).status_code == 200
    assert calls["pw"] == (7, "y" * 12, "boss")
    # a plain form post (another site) is refused
    assert c.post("/api/security/users", data={"user_name": "evil"}).status_code == 400


@pytest.mark.parametrize("kw, text", [
    (dict(user_name="a b", password="x" * 12, role="client"), "User name"),
    (dict(user_name="acme", password="short", role="client"), "at least"),
    (dict(user_name="acme", password="x" * 12, role="root"), "admin or client"),
    (dict(user_name="acme", password="x" * 12, role="client", email="nope"), "email"),
])
def test_create_user_checks_before_the_database(kw, text):
    with pytest.raises(UserStoreError, match=text):
        user_store.create_user(**kw)


# ------------------------------------------------------------------ client pages (TS, WL or both)
def test_ts_only_client(monkeypatch):
    c = app_client(monkeypatch)
    login(c, "tsonly", "ts-password-11")
    page = c.get("/").data.decode()
    assert 'window.TAL_TABS = ["analysis", "history"]' in page
    assert '#talTabs [data-tab="wl_analysis"]' in page and '#talTabs [data-tab="summary"]' in page   # hidden
    for path in ("/wl", "/wl?view=history"):
        assert c.get(path).status_code == 403, path
    assert c.post("/api/wl/upload").status_code == 403
    assert c.get("/api/history/runs?kind=wl").status_code == 403
    assert c.get("/api/history/runs?kind=ts").status_code != 403
    assert c.get("/api/summary/runs").status_code == 403
    assert c.post("/api/upload").status_code != 403                  # TS Analysis is theirs
    assert c.post("/api/analyze", json={}).status_code != 403


def test_wl_only_client(monkeypatch):
    c = app_client(monkeypatch)
    login(c, "wlonly", "wl-password-11")
    assert c.post("/api/upload").status_code == 403                  # no TS Analysis
    assert c.get("/api/history/runs?kind=ts").status_code == 403
    assert c.get("/wl").status_code == 200 and c.get("/wl?view=history").status_code == 200
    assert c.get("/api/history/runs?kind=wl").status_code != 403
    assert c.post("/api/wl/upload").status_code != 403


def test_client_without_pages_set_gets_all_client_pages(monkeypatch):
    c = app_client(monkeypatch)
    login(c, "maria", "maria-password-1")
    assert c.get("/wl").status_code == 200 and c.post("/api/upload").status_code != 403


def test_page_change_applies_to_a_signed_in_client(monkeypatch, env):
    c = app_client(monkeypatch)
    login(c, "tsonly", "ts-password-11")
    env["tsonly"]["AllowedTabs"] = ["wl_analysis"]
    with c.session_transaction() as s:
        s["tal_checked"] = 0
    c.get("/")
    assert c.post("/api/upload").status_code == 403 and c.get("/wl").status_code == 200


def test_client_kinds(monkeypatch):
    import app.security as sec
    c = app_client(monkeypatch)
    app = c.application
    for tabs, want in ((["analysis"], {"ts"}), (["wl_history"], {"wl"}), (["history", "wl_analysis"], {"ts", "wl"}),
                       (["summary"], {"ts", "wl"})):
        with app.test_request_context("/"):
            from flask import session
            session.update(tal_auth=True, tal_role="client", tal_tabs=tabs)
            assert sec.client_kinds() == want, tabs


def test_tabs_are_checked():
    assert user_store._check_tabs(["history", "analysis", "nonsense"]) == "analysis,history"
    assert user_store._check_tabs(list(user_store.CLIENT_TABS)) == ""            # all = NULL
    assert user_store._check_tabs(None) is None
    with pytest.raises(UserStoreError, match="at least one page"):
        user_store._check_tabs([])
    assert user_store.tabs_list(None) == list(user_store.CLIENT_TABS)
    assert user_store.tabs_list("wl_history,wl_analysis") == ["wl_analysis", "wl_history"]
