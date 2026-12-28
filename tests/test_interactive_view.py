"""Interactive view of the Word reports (services/interactive_view.py, /api/ai-report/view/<token>)."""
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


@pytest.fixture(scope="module")
def payload(client):
    ts = pd.date_range("2026-06-01", periods=30 * 96, freq="15min")
    rng = np.random.default_rng(5)
    df = pd.concat([pd.DataFrame({"DateTime": ts, "Site": "A", "SensorID": sid,
                                  "AHU 1 [Fahrenheit]": 72 + rng.normal(0, 0.5, len(ts))}) for sid in ("S1", "S2")])
    r = client.post("/api/upload", data={"file": (io.BytesIO(df.to_csv(index=False).encode()), "v.csv")},
                    content_type="multipart/form-data")
    return {"token": r.get_json()["token"], "value_column": "AHU 1 [Fahrenheit]", "filters": {}}


def _docx_token(d):
    return next(x["token"] for x in d["reports"] if x["filename"].endswith(".docx"))


def test_statistical_report_view_has_ridges_and_text(client, payload):
    d = client.post("/api/report/files", json=dict(payload, format="docx")).get_json()
    t = _docx_token(d)
    page = client.get(f"/api/ai-report/view/{t}").get_data(as_text=True)
    assert page.startswith("<!DOCTYPE html>") and "Interactive charts" in page
    assert "TAL_ridge3d.mount" in page and "TAL_viewCharts" in page
    data = json.loads(page.split("var CH = ", 1)[1].split(";\n", 1)[0])
    assert data[0]["type"] == "ridge" and len(data[0]["data"]["lanes"]) == 2
    assert "<article>" in page and "<table>" in page and "data:image/png;base64," in page   # report text, tables, pictures


def test_view_download_and_file_for_email(client, payload):
    d = client.post("/api/report/files", json=dict(payload, format="docx")).get_json()
    t = _docx_token(d)
    r = client.get(f"/api/ai-report/view/{t}?download=1")
    assert "attachment" in r.headers["Content-Disposition"] and ".html" in r.headers["Content-Disposition"]
    f = client.post(f"/api/ai-report/view/{t}/file").get_json()
    assert f["kind"] == "html" and f["filename"].endswith(".html")
    assert client.get(f"/api/ai-report/file/{f['token']}").status_code == 200


def test_view_without_charts_and_bad_token(client, payload):
    from app.routes import ai_report as ar
    from docx import Document
    doc = Document()
    doc.add_heading("Plain report", 1)
    doc.add_paragraph("Hello")
    b = io.BytesIO()
    doc.save(b)
    t = ar._store(b.getvalue(), "plain.docx")
    page = client.get(f"/api/ai-report/view/{t}").get_data(as_text=True)
    assert "Plain report" in page and "Interactive charts" not in page
    assert client.get("/api/ai-report/view/0000000000000000").status_code == 404


def test_verified_savings_view_has_line_chart(client, payload):
    d = client.post("/api/modules/mv/files", json=dict(payload, fix_date="2026-06-15", format="docx")).get_json()
    page = client.get(f"/api/ai-report/view/{_docx_token(d)}").get_data(as_text=True)
    data = json.loads(page.split("var CH = ", 1)[1].split(";\n", 1)[0])
    assert [c["type"] for c in data] == ["line", "ridge"] and data[0]["spec"]["marker"]["index"] > 0
