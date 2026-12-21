"""Tests for local vs server (web) mode, the login, and passenger_wsgi."""
import importlib
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest

from app import create_app
from app.server_settings import ServerConfigError, load_settings

KEYS = ["APP_MODE", "APP_PASSWORD", "APP_PASSWORD_HASH", "APP_SECRET_KEY", "APP_DOMAIN",
        "APP_SECURE_COOKIES", "APP_CONFIG_LOCAL"]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch, tmp_path):
    for k in KEYS:
        monkeypatch.delenv(k, raising=False)
    # never read the private config.local.ini on this PC
    monkeypatch.setenv("APP_CONFIG_LOCAL", str(tmp_path / "none.ini"))
    import app.security as sec
    sec._failures.clear()
    yield


def server_client(monkeypatch, password="s3cret-pass"):
    monkeypatch.setenv("APP_MODE", "server")
    monkeypatch.setenv("APP_PASSWORD", password)
    monkeypatch.setenv("APP_SECRET_KEY", "x" * 32)
    return create_app().test_client()


def login(client, password):
    import re
    page = client.get("/login").data.decode()
    token = re.search(r'name="csrf" value="([^"]+)"', page).group(1)
    return client.post("/login", data={"password": password, "csrf": token, "next": "/"})


def test_local_mode_has_no_login():
    app = create_app()
    assert app.config["APP_MODE"] == "local"
    c = app.test_client()
    assert c.get("/").status_code == 200
    assert c.get("/login").status_code == 404


def test_server_mode_requires_login(monkeypatch):
    c = server_client(monkeypatch)
    r = c.get("/")
    assert r.status_code == 302 and "/login" in r.headers["Location"]
    r = c.post("/api/analyze", json={})
    assert r.status_code == 401 and "log in" in r.get_json()["error"]
    assert c.get("/healthz").data == b"ok"


def test_wrong_then_right_password(monkeypatch):
    c = server_client(monkeypatch)
    r = login(c, "wrong")
    assert r.status_code == 401 and b"not correct" in r.data
    r = login(c, "s3cret-pass")
    assert r.status_code == 302 and "/login/check" in r.headers["Location"]
    r = c.get(r.headers["Location"])
    assert r.status_code == 302 and r.headers["Location"].endswith("/")
    page = c.get("/")
    assert page.status_code == 200 and b"tal-logout" in page.data
    assert c.post("/logout").status_code == 302
    assert c.get("/").status_code == 302


def test_lockout_after_repeated_failures(monkeypatch):
    c = server_client(monkeypatch)
    for _ in range(5):
        login(c, "nope")
    r = login(c, "s3cret-pass")
    assert b"Too many attempts" in r.data


def test_missing_password_refuses_to_start(monkeypatch):
    monkeypatch.setenv("APP_MODE", "server")
    monkeypatch.setenv("APP_SECRET_KEY", "x" * 32)
    with pytest.raises(ServerConfigError, match="password"):
        create_app()


def test_ini_settings_and_env_override(monkeypatch, tmp_path):
    ini = tmp_path / "local.ini"
    ini.write_text("[app]\nmode = server\n[server]\npassword = from-ini\nsecret_key = " + "y" * 20 + "\n")
    monkeypatch.setenv("APP_CONFIG_LOCAL", str(ini))
    s = load_settings()
    assert s.mode == "server" and s.password == "from-ini" and not s.secure_cookies
    monkeypatch.setenv("APP_PASSWORD", "from-env")
    monkeypatch.setenv("APP_DOMAIN", "analytics.example.com")
    s = load_settings()
    assert s.password == "from-env" and s.secure_cookies


def test_passenger_wsgi_starts_in_server_mode(monkeypatch):
    monkeypatch.setenv("APP_PASSWORD", "p")
    monkeypatch.setenv("APP_SECRET_KEY", "z" * 32)
    sys.modules.pop("passenger_wsgi", None)
    mod = importlib.import_module("passenger_wsgi")
    assert mod.application.config["APP_MODE"] == "server"
    os.environ.pop("APP_MODE", None)


def test_form_works_without_cookie_and_reports_lost_cookie(monkeypatch):
    import re
    c = server_client(monkeypatch)
    page = c.get("/login").data.decode()
    token = re.search(r'name="csrf" value="([^"]+)"', page).group(1)
    c.delete_cookie("tswl_session")                     # browser lost the cookie
    r = c.post("/login", data={"password": "s3cret-pass", "csrf": token, "next": "/"})
    assert r.status_code == 302                       # the form is still accepted
    c.delete_cookie("tswl_session")                     # and the sign-in cookie is lost too
    r = c.get(r.headers["Location"])
    assert r.status_code == 401 and b"did not keep the sign-in" in r.data and b"Diagnostics" in r.data


def test_tampered_form_token_rejected(monkeypatch):
    c = server_client(monkeypatch)
    r = c.post("/login", data={"password": "s3cret-pass", "csrf": "forged", "next": "/"})
    assert r.status_code == 401 and b"not valid" in r.data


def test_login_page_has_an_empty_user_name_field(monkeypatch):
    c = server_client(monkeypatch)
    page = c.get("/login").data.decode()
    assert 'name="username"' in page and 'value=""' in page and "Artak" not in page
    assert page.index('name="username"') < page.index('name="password"')


def test_config_admin_password_signs_in_as_artak_with_any_user_name(monkeypatch):
    import re
    c = server_client(monkeypatch)
    page = c.get("/login").data.decode()
    token = re.search(r'name="csrf" value="([^"]+)"', page).group(1)
    r = c.post("/login", data={"username": "someone else", "password": "s3cret-pass", "csrf": token, "next": "/"})
    assert r.status_code == 302
    with c.session_transaction() as s:
        assert s["tal_auth"] is True and s["tal_user"] == "Artak"


def test_wrong_password_keeps_the_typed_user_name(monkeypatch):
    import re
    c = server_client(monkeypatch)
    page = c.get("/login").data.decode()
    token = re.search(r'name="csrf" value="([^"]+)"', page).group(1)
    r = c.post("/login", data={"username": "Maria <b>", "password": "wrong", "csrf": token, "next": "/"})
    body = r.data.decode()
    assert r.status_code == 401 and "That user name or password is not correct." in body
    assert 'value="Maria &lt;b&gt;"' in body                      # shown again, safely escaped


# ------------------------------------------------------------------ client role
def client_role_app(monkeypatch):
    monkeypatch.setenv("APP_CLIENT_PASSWORD", "client-pass")
    return server_client(monkeypatch)


def test_client_password_signs_in_as_client(monkeypatch):
    c = client_role_app(monkeypatch)
    assert login(c, "client-pass").status_code == 302
    with c.session_transaction() as s:
        assert s["tal_role"] == "client"
    page = c.get("/").data.decode()
    assert "window.TAL_ROLE = 'client'" in page and 'data-tab="utility"' in page   # hidden by the style


def test_admin_password_is_still_admin(monkeypatch):
    c = client_role_app(monkeypatch)
    login(c, "s3cret-pass")
    with c.session_transaction() as s:
        assert s["tal_role"] == "admin"
    assert "TAL_ROLE" not in c.get("/").data.decode()
    assert c.post("/api/evaluation", json={}).status_code != 403


def test_client_is_kept_out_of_admin_and_maintenance(monkeypatch):
    c = client_role_app(monkeypatch)
    login(c, "client-pass")
    for path in ("/api/converter/inspect", "/api/source/load", "/api/due-diligence", "/api/evaluation",
                 "/api/history/cost-results/refresh", "/api/ai-report/open-folder", "/api/wl/inspect",
                 "/api/wl/use_converted"):
        r = c.post(path, json={})
        assert r.status_code == 403, path
    for path in ("/api/converter/settings", "/api/source/status", "/api/wl/export/abc", "/static/build_info.json"):
        assert c.get(path).status_code == 403, path
    r = c.get("/wl?view=utility")
    assert r.status_code == 403


def test_client_keeps_the_analytics(monkeypatch):
    c = client_role_app(monkeypatch)
    login(c, "client-pass")
    assert c.get("/").status_code == 200
    assert c.get("/wl").status_code == 200
    assert c.get("/wl?view=history").status_code == 200
    for path in ("/api/analyze", "/api/report", "/api/insights", "/api/history/save-analysis", "/api/summary/generate"):
        assert c.post(path, json={}).status_code != 403, path


def test_no_client_password_means_no_client_login(monkeypatch):
    c = server_client(monkeypatch)
    assert login(c, "").status_code == 401


def test_client_password_must_differ(monkeypatch):
    monkeypatch.setenv("APP_CLIENT_PASSWORD", "s3cret-pass")
    with pytest.raises(ServerConfigError):
        server_client(monkeypatch)


@pytest.mark.parametrize("name, shown", [(None, "Artak"), ("Alex", "Alex"), ("  ", "Artak")])
def test_admin_name_setting(monkeypatch, name, shown):
    """[server] admin_name (APP_ADMIN_NAME) is the name for the config admin password; default Artak."""
    if name is not None:
        monkeypatch.setenv("APP_ADMIN_NAME", name)
    c = server_client(monkeypatch)
    login(c, "s3cret-pass")
    with c.session_transaction() as s:
        assert s["tal_user"] == shown
