"""Cost and savings figures: a section in every report of the TS and WL sides."""
import io
import json

import pandas as pd
import pytest
from docx import Document
from openpyxl import load_workbook

from app import create_app
from app.config import Config
from app.services import cost_section
from tests.test_summary import _uploads


def _docx_section(c, rep):
    blob = c.get(f"/api/ai-report/file/{rep['token']}").data
    txt = [p.text for p in Document(io.BytesIO(blob)).paragraphs]
    assert cost_section.TITLE in txt, rep["filename"]
    return txt[txt.index(cost_section.TITLE) + 1]


def _xlsx_sheet(c, rep):
    wb = load_workbook(io.BytesIO(c.get(f"/api/ai-report/file/{rep['token']}").data))
    assert "Cost and savings" in wb.sheetnames, rep["filename"]
    return wb["Cost and savings"]["A3"].value


@pytest.mark.parametrize("side", ["ts", "wl"])
def test_every_report_has_the_cost_section(tmp_path, monkeypatch, side):
    monkeypatch.setattr(Config, "UPLOAD_DIR", tmp_path)
    c = create_app().test_client()
    ts, wl = _uploads(c, tmp_path)
    body = (ts if side == "ts" else wl)["body"]
    word = "abnormal" if side == "ts" else "leak incidents"
    d = c.post("/api/report/files", json=dict(body, format="both")).get_json()           # Generate report & chart
    for rep in d["reports"]:
        text = _docx_section(c, rep) if rep["kind"] == "docx" else _xlsx_sheet(c, rep)
        assert word in text
    for url in ("/api/due-diligence", "/api/evaluation", "/api/insights-report"):
        r = c.post(url, json=body)
        assert r.status_code == 200, (url, r.get_json())
        assert word in _docx_section(c, r.get_json()["reports"][0])
    if side == "wl":            # the small WL test file has too few days for an AI report (24 readings)
        return
    rows = c.post("/api/analyze", json=body).get_json()["rows"]                             # AI report (built-in text)
    csv = pd.DataFrame(rows).to_csv(index=False).encode()
    r = c.post("/api/ai-report", data={"file": (io.BytesIO(csv), "results.csv"), "location": "Test", "format": "both",
                                       "analysis": json.dumps(body)})
    assert r.status_code == 200, r.get_json()
    for rep in r.get_json()["reports"]:
        text = _docx_section(c, rep) if rep["kind"] == "docx" else _xlsx_sheet(c, rep)
        assert word in text


def test_cost_failure_never_stops_the_report():
    res = cost_section.for_analysis({"token": "gone", "value_column": "Leak minutes"})
    assert res.get("error")
    doc = Document()
    doc.add_paragraph("Report body")
    buf = io.BytesIO()
    doc.save(buf)
    out = Document(io.BytesIO(cost_section.add_to_docx(buf.getvalue(), res)))
    texts = [p.text for p in out.paragraphs]
    assert texts[0] == "Report body" and cost_section.TITLE in texts
    assert any("could not be calculated" in t for t in texts)
    assert cost_section.for_run(-1).get("error")
