"""My account (the user menu): own name, email and password for signed-in users - admins and clients."""
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest

from app import create_app
from app.services import user_store
from app.services.user_store import UserStoreError

KEYS = ["APP_MODE", "APP_PASSWORD", "APP_PASSWORD_HASH", "APP_SECRET_KEY", "APP_DOMAIN", "APP_SECURE_COOKIES",
        "APP_CONFIG_LOCAL", "APP_CLIENT_PASSWORD"]


@pytest.fixture
def db(monkeypatch, tmp_path):
    for k in KEYS:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("APP_CONFIG_LOCAL", str(tmp_path / "none.ini"))
    import app.security as sec
    sec._failures.clear()
    users = {"maria": {"AppUserId": 7, "UserName": "maria", "RoleName": "client", "IsActive": True, "pw": "maria-password-1",
                       "AllowedTabs": ["analysis", "history"], "Customers": ["La-Z-Boy"], "DisplayName": "", "Email": "",
                       "LastLoginAt": "2026-12-20 10:00"}}
    strip = lambda u: {k: v for k, v in u.items() if k != "pw"}                   # noqa: E731
    by_id = lambda uid: next((u for u in users.values() if u["AppUserId"] == uid), None)   # noqa: E731
    monkeypatch.setattr(user_store, "enabled", lambda: True)
    monkeypatch.setattr(user_store, "exists", lambda n: n in users)
    monkeypatch.setattr(user_store, "authenticate", lambda n, p: strip(users[n]) if n in users and users[n]["pw"] == p else None)
    monkeypatch.setattr(user_store, "get_user", lambda uid: strip(by_id(uid)) if by_id(uid) else None)

    def change(uid, cur, new, by=""):
        u = by_id(uid)
        if u["pw"] != cur:
            raise UserStoreError("The current password is not correct.")
        if len(new or "") < user_store.MIN_PASSWORD:
            raise UserStoreError("The password needs at least 10 characters.")
        u["pw"] = new
    monkeypatch.setattr(user_store, "change_own_password", change)

    def update(uid, by="", self_id=None, **ch):
        u = by_id(uid)
        u["DisplayName"], u["Email"] = ch.get("display_name") or "", ch.get("email") or ""
        return strip(u)
    monkeypatch.setattr(user_store, "update_user", update)
    monkeypatch.setenv("APP_MODE", "server")
    monkeypatch.setenv("APP_PASSWORD", "s3cret-pass")
    monkeypatch.setenv("APP_SECRET_KEY", "x" * 32)
    return users


def login(c, user, pw):
    token = re.search(r'name="csrf" value="([^"]+)"', c.get("/login").data.decode()).group(1)
    return c.post("/login", data={"username": user, "password": pw, "csrf": token, "next": "/"})


def test_client_sees_own_account_and_menu_script(db):
    c = create_app().test_client()
    login(c, "maria", "maria-password-1")
    d = c.get("/api/account").get_json()
    assert d["account"] and d["user"] == "maria" and d["role"] == "client"
    assert d["pages"] == ["TS Analysis", "TS History"] and d["customers"] == ["La-Z-Boy"]
    assert "/static/js/account.js" in c.get("/").data.decode()


def test_change_own_password(db):
    c = create_app().test_client()
    login(c, "maria", "maria-password-1")
    r = c.post("/api/account/password", json={"current": "wrong-one-123", "new": "new-password-22", "confirm": "new-password-22"})
    assert r.status_code == 400 and "current password" in r.get_json()["error"]
    r = c.post("/api/account/password", json={"current": "maria-password-1", "new": "new-password-22", "confirm": "other-one-2222"})
    assert r.status_code == 400 and "confirmation" in r.get_json()["error"]
    r = c.post("/api/account/password", json={"current": "maria-password-1", "new": "new-password-22", "confirm": "new-password-22"})
    assert r.status_code == 200
    assert db["maria"]["pw"] == "new-password-22"
    c2 = create_app().test_client()
    assert login(c2, "maria", "new-password-22").status_code == 302


def test_wrong_current_passwords_lock_out(db):
    c = create_app().test_client()
    login(c, "maria", "maria-password-1")
    for _ in range(5):
        c.post("/api/account/password", json={"current": "bad-guess-1234", "new": "new-password-22"})
    r = c.post("/api/account/password", json={"current": "maria-password-1", "new": "new-password-22"})
    assert r.status_code == 400 and "Too many" in r.get_json()["error"]


def test_change_own_name_and_email(db):
    c = create_app().test_client()
    login(c, "maria", "maria-password-1")
    r = c.post("/api/account", json={"display_name": "Maria Lopez", "email": "maria@la-z-boy.com"})
    assert r.status_code == 200 and r.get_json()["display_name"] == "Maria Lopez"


def test_shared_config_sign_in_has_no_account(db):
    c = create_app().test_client()
    login(c, "anyone", "s3cret-pass")
    d = c.get("/api/account").get_json()
    assert d["account"] is False and d["user"] == "Artak" and "config.local.ini" in d["note"]
    assert c.post("/api/account/password", json={"current": "s3cret-pass", "new": "x" * 12}).status_code == 400


def test_not_signed_in_cannot_use_it(db):
    c = create_app().test_client()
    assert c.get("/api/account").status_code == 401


# ------------------------------------------------------------------ temporary password: change it at the first sign-in
def _change_form(c, nxt="/"):
    page = c.get("/account/change-password?next=" + nxt).data.decode()
    return page, re.search(r'name="csrf" value="([^"]+)"', page).group(1)


def test_temporary_password_must_be_changed_first(db):
    db["maria"]["MustChangePassword"] = True
    c = create_app().test_client()
    r = login(c, "maria", "maria-password-1")
    assert r.status_code == 302
    r = c.get("/")
    assert r.status_code == 302 and "/account/change-password" in r.headers["Location"]
    assert c.post("/api/analyze", json={}).status_code == 403                       # nothing else until changed
    assert c.get("/api/account").status_code == 200                                  # the user menu still works
    page, token = _change_form(c)
    assert "Choose your own password" in page and "maria" in page
    r = c.post("/account/change-password", data={"current": "wrong-temp-12", "new": "my-own-password-1",
                                                 "again": "my-own-password-1", "csrf": token, "next": "/"})
    assert r.status_code == 400 and "current password is not correct" in r.data.decode()
    page, token = _change_form(c)
    r = c.post("/account/change-password", data={"current": "maria-password-1", "new": "my-own-password-1",
                                                 "again": "my-own-password-1", "csrf": token, "next": "/"})
    assert r.status_code == 302 and r.headers["Location"].endswith("/")
    assert c.get("/").status_code == 200
    assert db["maria"]["pw"] == "my-own-password-1"


def test_confirmation_must_match_on_the_change_page(db):
    db["maria"]["MustChangePassword"] = True
    c = create_app().test_client()
    login(c, "maria", "maria-password-1")
    _, token = _change_form(c)
    r = c.post("/account/change-password", data={"current": "maria-password-1", "new": "my-own-password-1",
                                                 "again": "something-else-1", "csrf": token, "next": "/"})
    assert r.status_code == 400 and "not the same" in r.data.decode()


def test_no_temporary_password_no_detour(db):
    c = create_app().test_client()
    login(c, "maria", "maria-password-1")
    assert c.get("/").status_code == 200
    r = c.get("/account/change-password")
    assert r.status_code == 302                                                       # nothing to change: back to the app


def test_own_change_clears_the_temporary_mark(monkeypatch):
    calls = []
    monkeypatch.setattr(user_store, "password_matches", lambda uid, pw: pw == "temp-password-1")
    monkeypatch.setattr(user_store, "set_password", lambda uid, pw, by="", temporary=True: calls.append(temporary))
    user_store.change_own_password(7, "temp-password-1", "my-own-password-1", by="maria")
    assert calls == [False]
    with pytest.raises(UserStoreError, match="different"):
        user_store.change_own_password(7, "temp-password-1", "temp-password-1")
