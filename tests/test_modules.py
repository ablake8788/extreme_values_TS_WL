"""Add-on modules (app/modules): fault diagnosis, verified savings, alerts + work orders, water-risk record."""
from __future__ import annotations

import io
import json

import numpy as np
import pandas as pd
import pytest

from app import create_app


@pytest.fixture(scope="module")
def client():
    app = create_app()
    app.config["TESTING"] = True
    return app.test_client()


def _upload(client, df: pd.DataFrame, name: str) -> str:
    b = io.BytesIO(df.to_csv(index=False).encode())
    r = client.post("/api/upload", data={"file": (b, name)}, content_type="multipart/form-data")
    assert r.status_code == 200, r.get_json()
    return r.get_json()["token"]


def ts_frame(days=60, fix_day=None) -> pd.DataFrame:
    """Two sites, 15-minute readings. Site A: too warm in occupied hours (follows the outside temperature),
    no night setback and a frozen period; after fix_day (if given) it is healthy. Site B: healthy. Site C: no night setback."""
    rng = np.random.default_rng(1)
    ts = pd.date_range("2026-06-01", periods=days * 96, freq="15min")
    hour = np.asarray(ts.hour + ts.minute / 60, float)
    occupied = (hour >= 7) & (hour < 19)
    outside = 78 + 12 * np.sin((hour - 9) / 24 * 2 * np.pi) + rng.normal(0, 1.5, len(ts))
    rows = []
    for site in ("Site A", "Site B", "Site C"):
        if site == "Site A":
            v = np.asarray(74 + 0.5 * (outside - 78) + rng.normal(0, 0.4, len(ts)), float)   # no setback, follows outside
            if fix_day is not None:
                after = ts >= ts[0] + pd.Timedelta(days=fix_day)
                good = np.where(occupied, 72, 78) + rng.normal(0, 0.4, len(ts))
                v = np.where(after, good, v).astype(float)
            v[500:545] = 75.25                                                   # frozen ~11 h
        elif site == "Site B":
            v = np.where(occupied, 72.0, 79.0) + rng.normal(0, 0.4, len(ts))
        else:                                                                    # held at 73 day and night
            v = 73.0 + rng.normal(0, 0.4, len(ts))
        rows.append(pd.DataFrame({"DateTime": ts, "Site": site, "SensorCategory": "AHU1 temperature",
                                  "SensorID": f"ID-{site[-1]}", "AHU 1 [Fahrenheit]": np.round(v, 2),
                                  "Outside Temperature [Fahrenheit]": np.round(outside, 1),
                                  "Day/Night": np.where(occupied, "Day", "Night")}))
    return pd.concat(rows, ignore_index=True)


def wl_frame() -> pd.DataFrame:
    days = pd.date_range("2025-01-01", periods=90, freq="D")
    rows = []
    for floor in range(1, 4):
        for k in range(4):
            name = f"F{floor}-sensor{k}"
            for i, d in enumerate(days):
                inc = mins = longest = opened = 0
                if name == "F1-sensor0" and i % 15 == 3:        # repeat leaker, short leaks
                    inc, mins, longest = 1, 20, 20
                if name == "F2-sensor1" and i == 88:             # long leak in the last days
                    inc, mins, longest = 1, 300, 300
                if name == "F3-sensor2" and i == 89:             # open on the last day
                    inc, mins, longest, opened = 1, 30, 30, 1
                rows.append({"Customer": "Acme", "Address": "1 Main St", "Site": "Tower", "Sensor group": f"Floor {floor}",
                             "Sensor name": name, "DateTime": d, "Leak minutes": mins, "Leak incidents": inc,
                             "Longest leak (min)": longest, "Open leaks": opened})
    return pd.DataFrame(rows)


@pytest.fixture(scope="module")
def ts_token(client):
    return _upload(client, ts_frame(), "ts.csv")


@pytest.fixture(scope="module")
def wl_token(client):
    return _upload(client, wl_frame(), "wl.csv")


def body(token, vc="AHU 1 [Fahrenheit]", **kw):
    return {"token": token, "value_column": vc, "timestamp_column": "DateTime", "filters": {}, **kw}


def test_module_list(client):
    keys = [m["key"] for m in client.get("/api/modules").get_json()["modules"]]
    assert keys == ["fdd", "mv", "alerts", "wl_risk"]


def test_switch_off(monkeypatch):
    from app import modules
    monkeypatch.setattr(modules, "enabled", lambda k: k != "fdd")
    c = create_app().test_client()
    assert "fdd" not in [m["key"] for m in c.get("/api/modules").get_json()["modules"]]
    assert c.post("/api/modules/fdd", json={}).status_code == 404


def test_fdd_finds_faults_on_bad_site_only(client, ts_token):
    r = client.post("/api/modules/fdd", json=body(ts_token)).get_json()
    assert r["available"]
    by = {s["site"]: s for s in r["sensors"]}
    rules_a = {f["rule"] for f in by["Site A"]["faults"]}
    assert {"follows_outside", "too_hot", "stuck"} <= rules_a
    assert "no_setback" in {f["rule"] for f in by["Site C"]["faults"]}
    assert not [f for f in by["Site B"]["faults"] if f["severity"] == "High"]
    assert by["Site A"]["health"] < by["Site B"]["health"]
    for f in r["faults"]:
        assert 0 < f["confidence"] <= 0.97 and f["causes"] and f["actions"]
    assert r["totals"]["annual_cost"] > 0


def test_fdd_refuses_wl(client, wl_token):
    r = client.post("/api/modules/fdd", json=body(wl_token, "Leak minutes")).get_json()
    assert r["available"] is False


def test_fdd_files(client, ts_token):
    r = client.post("/api/modules/fdd/files", json=body(ts_token, format="both")).get_json()
    kinds = sorted(x["kind"] for x in r["reports"])
    assert kinds == ["docx", "xlsx"]
    f = client.get(f"/api/ai-report/file/{r['reports'][0]['token']}")
    assert f.status_code == 200 and len(f.data) > 1000


def test_mv_savings_after_fix(client):
    tok = _upload(client, ts_frame(days=70, fix_day=40), "mv.csv")
    r = client.post("/api/modules/mv", json=body(tok, fix_date="2026-07-11",
                                                 filters={"Site": "Site A"})).get_json()
    assert r["available"], r
    t = r["total"]
    assert t["baseline_days"] >= 30 and t["reporting_days"] >= 25
    assert t["avoided"] > 0 and t["avoided_pct"] > 50 and t["savings"] > 0
    assert r["series"]["fix_index"] == t["baseline_days"]
    s = client.post("/api/modules/mv", json=body(tok, filters={"Site": "Site A"})).get_json()   # suggested date
    assert s["fix_date_suggested"] and abs((pd.Timestamp(s["fix_date"]) - pd.Timestamp("2026-07-11")).days) <= 3
    f = client.post("/api/modules/mv/files", json=body(tok, fix_date="2026-07-11", format="docx")).get_json()
    assert f["reports"][0]["kind"] == "docx"


def test_mv_g14_statistics():
    from app.modules.mv import engine
    assert engine.t90(1000) == 1.645 and engine.t90(10) == 1.812
    m = {"cv_rmse": 0.2, "n": 100, "p": 3, "actual": np.ones(30)}
    assert 0 < engine.uncertainty(m, 20, 100) < 1


def test_alerts_wl(client, wl_token):
    r = client.post("/api/modules/alerts", json=body(wl_token, "Leak minutes")).get_json()
    rules = {a["rule"]: a for a in r["alerts"]}
    assert rules["wl_open"]["severity"] == "Critical" and "F3-sensor2" in rules["wl_open"]["sensor"]
    assert "F2-sensor1" in rules["wl_long"]["sensor"]
    assert "F1-sensor0" in rules["wl_repeat"]["sensor"]
    assert r["alerts"][0]["severity"] == "Critical"
    hi = client.post("/api/modules/alerts", json=body(wl_token, "Leak minutes", min_severity="High")).get_json()
    assert {a["severity"] for a in hi["alerts"]} <= {"Critical", "High"}


def test_alerts_ts_include_fdd(client, ts_token):
    r = client.post("/api/modules/alerts", json=body(ts_token)).get_json()
    assert any(a["rule"].startswith("fdd_") for a in r["alerts"])
    assert len({a["id"] for a in r["alerts"]}) == len(r["alerts"])


@pytest.mark.parametrize("profile,first", [("generic", "WorkOrderID"), ("servicenow", "correlation_id"), ("maximo", "WONUM")])
def test_work_orders(client, wl_token, profile, first):
    r = client.post("/api/modules/alerts/workorders",
                    json=body(wl_token, "Leak minutes", profile=profile, format="csv")).get_json()
    f = client.get(f"/api/ai-report/file/{r['reports'][0]['token']}")
    assert f.status_code == 200
    text = f.data.decode("utf-8-sig")
    assert text.splitlines()[0].split(",")[0] == first
    assert r["count"] >= 3


def test_notify_teams_and_dedupe(client, wl_token, monkeypatch, tmp_path):
    from app.modules.alerts import delivery, engine, routes
    sent = []
    cfg = dict(engine.settings(), teams_webhook_url="https://example.invalid/hook")
    monkeypatch.setattr(engine, "settings", lambda: cfg)
    monkeypatch.setattr(routes, "_poster", lambda: (lambda url, payload, timeout: sent.append(payload) or 200))
    monkeypatch.setattr(delivery, "_log_path", lambda: tmp_path / "sent.jsonl")
    r = client.post("/api/modules/alerts/notify", json=body(wl_token, "Leak minutes", channel="teams")).get_json()
    assert r["sent"] >= 3 and sent[0]["attachments"][0]["contentType"] == "application/vnd.microsoft.card.adaptive"
    again = client.post("/api/modules/alerts/notify", json=body(wl_token, "Leak minutes", channel="teams")).get_json()
    assert again["sent"] == 0
    re = client.post("/api/modules/alerts/notify", json=body(wl_token, "Leak minutes", channel="teams", resend=True)).get_json()
    assert re["sent"] == r["sent"]


def test_notify_without_address(client, wl_token, monkeypatch):
    from app.modules.alerts import engine
    cfg = dict(engine.settings(), teams_webhook_url="", webhook_url="")
    monkeypatch.setattr(engine, "settings", lambda: cfg)
    r = client.post("/api/modules/alerts/notify", json=body(wl_token, "Leak minutes", channel="webhook"))
    assert r.status_code == 400 and "webhook_url" in r.get_json()["error"]


def test_modules_open_to_clients():
    from app import security
    assert not [p for p in security.CLIENT_BLOCKED if p.startswith("/api/modules")]
    assert "modulesPanel" not in security.CLIENT_HIDDEN


def test_wl_risk(client, wl_token):
    r = client.post("/api/modules/wl_risk", json=body(wl_token, "Leak minutes")).get_json()
    assert r["available"]
    b = r["buildings"][0]
    assert b["building"] == "Tower" and b["sensors"] == 12 and b["open_leaks_now"] == 1
    assert b["parts"]["monitoring"] == 100 and b["repeat_leakers"] == 1
    assert 0 <= b["score"] <= 100 and b["grade"] in "ABCDE"
    assert len(r["integrity"]["incident_log_sha256"]) == 64 and len(r["integrity"]["file_sha256"]) == 64
    r2 = client.post("/api/modules/wl_risk", json=body(wl_token, "Leak minutes")).get_json()
    assert r2["integrity"]["incident_log_sha256"] == r["integrity"]["incident_log_sha256"]   # repeatable
    f = client.post("/api/modules/wl_risk/files", json=body(wl_token, "Leak minutes", format="both")).get_json()
    assert sorted(x["kind"] for x in f["reports"]) == ["docx", "xlsx"]


def test_wl_risk_refuses_ts(client, ts_token):
    assert client.post("/api/modules/wl_risk", json=body(ts_token)).get_json()["available"] is False


def test_bad_token_is_a_400(client):
    r = client.post("/api/modules/fdd", json=body("nope.csv"))
    assert r.status_code == 400 and "upload" in r.get_json()["error"].lower()


# ------------------------------------------------------------------ "What this means" + AI report chapter
@pytest.fixture
def no_openai(monkeypatch):
    from app import ai_settings
    real = ai_settings.load_ai_settings
    monkeypatch.setattr(ai_settings, "load_ai_settings", lambda: real().__class__(api_key=""))


def test_explain_mv_auto_date_is_not_proof(client, no_openai):
    tok = _upload(client, ts_frame(days=70, fix_day=40), "mv2.csv")
    r = client.post("/api/modules/mv/explain", json=body(tok, filters={"Site": "Site A"})).get_json()["explain"]
    assert r["source"] == "built-in" and "not proof" in r["headline"]
    assert r["what_it_means"] and r["measured_vs_estimated"] and r["next_steps"]
    real = client.post("/api/modules/mv/explain", json=body(tok, fix_date="2026-07-11", filters={"Site": "Site A"})).get_json()["explain"]
    assert "not proof" not in real["headline"]


def test_explain_fdd_and_wl(client, ts_token, wl_token, no_openai):
    f = client.post("/api/modules/fdd/explain", json=body(ts_token)).get_json()["explain"]
    assert "fault" in f["headline"].lower()
    w = client.post("/api/modules/wl_risk/explain", json=body(wl_token, "Leak minutes")).get_json()["explain"]
    assert "Leak-risk score" in w["headline"]


def test_explain_openai_numbers_checked(monkeypatch, ts_token, client):
    """OpenAI wording is used, but a sentence with a number that is not in the facts is removed."""
    from app import ai_settings
    from app.services import report_ai

    real = ai_settings.load_ai_settings
    monkeypatch.setattr(ai_settings, "load_ai_settings", lambda: real().__class__(api_key="sk-test", model="m"))

    class R:
        status_code = 200

        def json(self):
            return {"choices": [{"message": {"content": json.dumps({
                "headline": "Faults were found.", "what_it_means": ["Something costs 987654 dollars.", "Fix the unit."],
                "measured_vs_estimated": ["Costs are estimates."], "reliability": "Rules on readings.",
                "next_steps": ["Check the sensor."]})}}]}

    monkeypatch.setattr(report_ai, "post_openai", lambda payload, key, timeout: R())
    e = client.post("/api/modules/fdd/explain", json=body(ts_token)).get_json()["explain"]
    assert e["source"] == "openai" and e["what_it_means"] == ["Fix the unit."]
    assert any("987654" in x for x in e["removed_sentences"])


def test_reports_include_explanation(client, ts_token, no_openai):
    from docx import Document
    r = client.post("/api/modules/fdd/files", json=body(ts_token, format="docx")).get_json()
    blob = client.get(f"/api/ai-report/file/{r['reports'][0]['token']}").data
    text = "\n".join(p.text for p in Document(io.BytesIO(blob)).paragraphs)
    assert "What this means" in text and "How far to trust it" in text
    given = {"headline": "GIVEN HEADLINE", "what_it_means": ["x"], "measured_vs_estimated": [], "reliability": "", "next_steps": []}
    r = client.post("/api/modules/fdd/files", json=body(ts_token, format="docx", explanation=given)).get_json()
    blob = client.get(f"/api/ai-report/file/{r['reports'][0]['token']}").data
    assert "GIVEN HEADLINE" in "\n".join(p.text for p in Document(io.BytesIO(blob)).paragraphs)


def test_ai_report_has_diagnostic_chapter(client, wl_token, no_openai):
    from docx import Document
    from openpyxl import load_workbook
    d = client.post("/api/analyze", json=body(wl_token, "Leak minutes")).get_json()
    csv = pd.DataFrame(d["rows"]).to_csv(index=False).encode()
    r = client.post("/api/ai-report", data={"file": (io.BytesIO(csv), "results.csv"), "location": "Tower",
                                            "format": "both", "include_data": "0", "scope": "analysis",
                                            "analysis": json.dumps(body(wl_token, "Leak minutes"))},
                    content_type="multipart/form-data")
    assert r.status_code == 200, r.get_json()
    reps = {x["kind"]: x for x in r.get_json()["reports"]}
    doc = Document(io.BytesIO(client.get(f"/api/ai-report/file/{reps['docx']['token']}").data))
    heads = [p.text for p in doc.paragraphs if p.style.name.startswith("Heading")]
    assert "Diagnostic" in heads and "Water-risk score" in heads and "Alerts" in heads
    wb = load_workbook(io.BytesIO(client.get(f"/api/ai-report/file/{reps['xlsx']['token']}").data), read_only=True)
    assert "Diagnostic" in wb.sheetnames


def test_ai_report_from_saved_file_has_no_chapter(client, wl_token, no_openai):
    from docx import Document
    d = client.post("/api/analyze", json=body(wl_token, "Leak minutes")).get_json()
    csv = pd.DataFrame(d["rows"]).to_csv(index=False).encode()
    r = client.post("/api/ai-report", data={"file": (io.BytesIO(csv), "results.csv"), "location": "Tower",
                                            "format": "docx", "scope": "file"}, content_type="multipart/form-data")
    doc = Document(io.BytesIO(client.get(f"/api/ai-report/file/{r.get_json()['reports'][0]['token']}").data))
    assert "Diagnostic" not in [p.text for p in doc.paragraphs if p.style.name.startswith("Heading")]
