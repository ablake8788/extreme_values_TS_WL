"""Activity log: which requests are logged, with which user, site, file, run and report."""
import io
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest

from app import create_app
from app.services import activity_log as al

KEYS = ["APP_MODE", "APP_PASSWORD", "APP_PASSWORD_HASH", "APP_SECRET_KEY", "APP_DOMAIN", "APP_SECURE_COOKIES",
        "APP_CONFIG_LOCAL", "APP_CLIENT_PASSWORD"]


@pytest.fixture
def got(monkeypatch, tmp_path):
    for k in KEYS:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("APP_CONFIG_LOCAL", str(tmp_path / "none.ini"))
    import app.security as sec
    sec._failures.clear()
    out = []
    monkeypatch.setattr(al, "record", out.append)
    return out


def server(monkeypatch):
    monkeypatch.setenv("APP_MODE", "server")
    monkeypatch.setenv("APP_PASSWORD", "s3cret-pass")
    monkeypatch.setenv("APP_CLIENT_PASSWORD", "client-pass-1")
    monkeypatch.setenv("APP_SECRET_KEY", "x" * 32)
    return create_app().test_client()


def login(c, user, pw):
    token = re.search(r'name="csrf" value="([^"]+)"', c.get("/login").data.decode()).group(1)
    return c.post("/login", data={"username": user, "password": pw, "csrf": token, "next": "/"})


def test_sign_in_and_failed_sign_in(monkeypatch, got):
    c = server(monkeypatch)
    login(c, "Maria", "wrong-password")
    login(c, "anyone", "s3cret-pass")
    acts = [(e["Action"], e["UserName"], e["StatusCode"]) for e in got]
    assert ("Sign in failed", "Maria", 401) in acts
    assert any(a == "Sign in" and u == "Alex" for a, u, _ in acts)
    assert all(e["IpAddress"] for e in got)


def test_actions_carry_user_site_file_and_run(monkeypatch, got):
    c = server(monkeypatch)
    login(c, "x", "s3cret-pass")
    got.clear()
    c.post("/api/upload", data={"file": (io.BytesIO(b"a,b\n1,2\n"), "Jensen_Beach.csv")}, content_type="multipart/form-data")
    c.post("/api/analyze", json={"location": "Jensen Beach", "value_column": "AHU 1"})
    c.post("/api/history/runs/42/report", json={"location": "Jensen Beach"})
    c.get("/api/history/status")                                   # a status read: not logged
    by = {e["Action"]: e for e in got}
    assert by["Upload file"]["FileName"] == "Jensen_Beach.csv" and by["Upload file"]["UserName"] == "Alex"
    assert by["Run analysis"]["SiteName"] == "Jensen Beach" and "value_column AHU 1" in by["Run analysis"]["Detail"]
    assert by["Open history run report"]["AnalysisRunId"] == 42
    assert not any("status" in (e["Path"] or "") for e in got)


def test_refused_client_request_is_logged_with_the_user(monkeypatch, got):
    c = server(monkeypatch)
    login(c, "x", "client-pass-1")
    got.clear()
    r = c.post("/api/converter/convert", json={})
    assert r.status_code == 403
    e = [x for x in got if x["Action"] == "File converter"][0]
    assert e["UserName"] == "Client" and e["RoleName"] == "client" and e["StatusCode"] == 403
    assert "refused" in e["Detail"]


def test_local_mode_user_is_local(monkeypatch, got):
    c = create_app().test_client()
    c.post("/api/reset", json={})
    e = [x for x in got if x["Action"] == "Reset"][0]
    assert e["UserName"] == "local" and e["RoleName"] == "local"


def test_sign_out_keeps_who_it_was(monkeypatch, got):
    c = server(monkeypatch)
    login(c, "x", "s3cret-pass")
    c.post("/logout")
    e = [x for x in got if x["Action"] == "Sign out"][0]
    assert e["UserName"] == "Alex"


def test_file_line_is_written(monkeypatch, tmp_path):
    from datetime import datetime
    monkeypatch.setattr(al, "LOG_DIR", tmp_path)
    monkeypatch.setattr(al, "_write_db", lambda batch: None)
    al.record({"AtUtc": datetime(2026, 12, 20, 9, 0), "UserName": "maria", "Action": "Run analysis", "SiteName": "A\tB"})
    line = (tmp_path / "activity_2026-12.log").read_text(encoding="utf-8")
    assert "maria\t" in line and "Run analysis" in line and "A B" in line


def test_activity_page_is_admin_only(monkeypatch, got):
    c = server(monkeypatch)
    login(c, "x", "client-pass-1")
    assert c.get("/api/security/activity").status_code == 403
    assert c.get("/api/security/activity.csv").status_code == 403


def test_reset_needs_admin_and_confirmation_and_is_logged(monkeypatch, got):
    monkeypatch.setattr(al, "reset", lambda: 5)
    c = server(monkeypatch)
    login(c, "x", "client-pass-1")
    assert c.post("/api/security/activity/reset", json={"confirm": True}).status_code == 403
    c.post("/logout")
    login(c, "x", "s3cret-pass")
    assert c.post("/api/security/activity/reset", json={}).status_code == 400            # not confirmed
    got.clear()
    r = c.post("/api/security/activity/reset", json={"confirm": True})
    assert r.status_code == 200 and r.get_json()["removed"] == 5
    e = [x for x in got if x["Action"] == "Reset activity log"][-1]
    assert e["UserName"] == "Alex" and "5 entries removed" in e["Detail"]


def test_action_list_has_the_row_counts(monkeypatch, got):
    from app.services import history_reader as hr
    seen = []

    def q(sql, *p):
        assert sql.count("?") == len(p)
        seen.append((sql, p))
        if "GROUP BY Action" in sql:
            return [{"Action": "Sign in", "N": 1234}, {"Action": "An old action", "N": 2}]
        return []
    monkeypatch.setattr(hr, "_query", q)
    c = server(monkeypatch)
    login(c, "Alex", "s3cret-pass")
    d = c.get("/api/security/activity?from=2026-12-01&user=Alex1&action=Sign%20in&q=Store").get_json()
    assert d["action_counts"] == {"Sign in": 1234, "An old action": 2}
    assert {"Sign in", "An old action"} <= set(d["actions"])
    sql, p = next(x for x in seen if "GROUP BY Action" in x[0])
    assert "Alex1" in p and "%Store%" in p and "Sign in" not in p       # every action is counted, whichever is chosen


def test_action_list_works_without_the_counts(monkeypatch, got):
    from app.services import history_reader as hr

    def q(sql, *p):
        if "GROUP BY Action" in sql:
            raise RuntimeError("timeout")
        return []
    monkeypatch.setattr(hr, "_query", q)
    c = server(monkeypatch)
    login(c, "Alex", "s3cret-pass")
    r = c.get("/api/security/activity")
    assert r.status_code == 200 and r.get_json()["action_counts"] is None and "Sign in" in r.get_json()["actions"]
