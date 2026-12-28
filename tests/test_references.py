"""The "References" section of every report (services/references.py via branding.brand_file)."""
import io

from docx import Document
from openpyxl import Workbook, load_workbook

from app.services import references
from app.services.branding import brand_file


def _docx(*paras):
    d = Document()
    d.add_heading("Report", 0)
    for p in paras:
        d.add_paragraph(p)
    b = io.BytesIO()
    d.save(b)
    return b.getvalue()


def test_methods_follow_the_report_text():
    r = references.build("Baseline method: bollinger. Mann-Kendall p = 0.01, Theil-Sen slope. ASHRAE Guideline 14, CV(RMSE).")
    text = " ".join(r["methods"] + r["sources"])
    assert "Bollinger bands" in text and "Mann, H. B. (1945)" in text and "Sen, P. K. (1968)" in text
    assert "Guideline 14-2014" in text and "Reddy" in text
    assert "Isolation Forest" not in text and "Katipamula" not in text        # not used -> not cited
    assert all(s.startswith(f"[{i}]") for i, s in enumerate(r["sources"], 1))  # numbered in order


def test_no_false_openai_or_insurance():
    r = references.build("Plain wording (no OpenAI API key set). The savings are too uncertain to claim.")
    text = " ".join(r["methods"])
    assert "OpenAI language model" not in text and "Leak-risk" not in text


def test_word_report_gets_references_once():
    blob = brand_file("x.docx", _docx("Extreme readings with Bollinger bands", "Isolation Forest AI anomaly score"))
    paras = [p.text for p in Document(io.BytesIO(blob)).paragraphs]
    assert paras.count("References") == 1
    i = paras.index("References")
    assert "How this report was built" in paras[i:] and "Sources" in paras[i:]
    assert any("Liu, F. T." in p for p in paras[i:])
    again = references.add_to_docx(blob)                                     # already there: unchanged
    assert [p.text for p in Document(io.BytesIO(again)).paragraphs].count("References") == 1


def test_excel_report_gets_a_references_sheet():
    wb = Workbook()
    ws = wb.active
    ws.title = "Report"
    ws.append(["Mann-Kendall trend", 1])
    wb.create_sheet("Data").append(["Timestamp", "Value"])
    b = io.BytesIO()
    wb.save(b)
    out = brand_file("x.xlsx", b.getvalue())
    wb2 = load_workbook(io.BytesIO(out))
    assert wb2.sheetnames == ["Report", "Data", "References"]
    vals = [c.value for c in wb2["References"]["B"] if c.value]
    assert any("Mann, H. B." in v for v in vals) and any("Titanium Analytics" in v for v in vals)
    assert brand_file("x.xlsx", out) == out or load_workbook(io.BytesIO(brand_file("x.xlsx", out))).sheetnames.count("References") == 1
