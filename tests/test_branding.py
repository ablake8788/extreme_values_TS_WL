"""The Titanium Analytics logo and copyright line on reports and pages (services/branding.py)."""
import io
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from docx import Document
from openpyxl import Workbook, load_workbook

from app.services import branding
from app.services.branding import COPYRIGHT


def _docx(footer_text="Report | Site A") -> bytes:
    doc = Document()
    doc.add_heading("Report", 0)
    doc.add_paragraph("Body")
    doc.sections[0].footer.paragraphs[0].text = footer_text
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_word_gets_logo_and_copyright_once():
    out = branding.brand_docx(_docx())
    doc = Document(io.BytesIO(out))
    footer = [p.text for p in doc.sections[0].footer.paragraphs]
    assert footer[0] == "Report | Site A" and footer[-1] == COPYRIGHT      # existing footer kept
    assert doc.sections[0].header._element.xpath(".//pic:pic")             # the logo picture
    assert branding.brand_docx(out) == out                                  # twice = no change


def test_word_first_page_footer_too():
    doc = Document()
    doc.sections[0].different_first_page_header_footer = True
    doc.add_paragraph("x")
    buf = io.BytesIO(); doc.save(buf)
    d = Document(io.BytesIO(branding.brand_docx(buf.getvalue())))
    assert d.sections[0].first_page_footer.paragraphs[-1].text == COPYRIGHT
    assert d.sections[0].footer.paragraphs[-1].text == COPYRIGHT


def test_brand_file_leaves_other_files_and_bad_files_alone():
    assert branding.brand_file("a.xlsx", b"xyz") == b"xyz"
    assert branding.brand_file("a.docx", b"not a docx") == b"not a docx"


def test_excel_print_footer_and_bottom_logo():
    wb = Workbook()
    ws = wb.active
    ws.title = "Report"
    ws.append(["a", 1])
    wb.create_sheet("Data").append(["t", "v"])
    branding.brand_workbook(wb, skip=("Data",))
    buf = io.BytesIO(); wb.save(buf)
    wb2 = load_workbook(io.BytesIO(buf.getvalue()))
    rep, data = wb2["Report"], wb2["Data"]
    assert COPYRIGHT in rep.oddFooter.center.text and COPYRIGHT in data.oddFooter.center.text
    assert any(c.value == COPYRIGHT for c in rep["A"])
    assert not any(c.value == COPYRIGHT for c in data["A"])
    assert len(rep._images) == 1


def test_print_view_has_logo_and_copyright():
    from app.services.print_view import docx_to_html
    page = docx_to_html(_docx(), "Report")
    assert "class='brand'" in page and "Copyright protected" in page


def test_stored_reports_are_branded(tmp_path, monkeypatch):
    from app import create_app
    from app.config import Config
    from app.routes import ai_report as ar
    monkeypatch.setattr(Config, "UPLOAD_DIR", tmp_path)
    with create_app().app_context():
        token = ar._store(_docx(), "x.docx")
        doc = Document(str(ar._report_path(token)))
    assert doc.sections[0].footer.paragraphs[-1].text == COPYRIGHT


def test_pages_show_logo_and_copyright(monkeypatch, tmp_path):
    for k in ("APP_MODE", "APP_PASSWORD", "APP_SECRET_KEY", "APP_CLIENT_PASSWORD"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("APP_CONFIG_LOCAL", str(tmp_path / "none.ini"))
    monkeypatch.setenv("APP_MODE", "server")
    monkeypatch.setenv("APP_PASSWORD", "s3cret-pass")
    monkeypatch.setenv("APP_SECRET_KEY", "x" * 32)
    from app import create_app
    c = create_app().test_client()
    login = c.get("/login").data.decode()
    assert "titanium_logo_web.png" in login and "Copyright protected. All rights reserved." in login
    assert c.get("/static/img/titanium_logo_web.png").status_code == 200       # before signing in
    token = re.search(r'name="csrf" value="([^"]+)"', login).group(1)
    c.post("/login", data={"password": "s3cret-pass", "csrf": token, "next": "/"})
    assert "Copyright protected. All rights reserved." in c.get("/").data.decode()


def test_excel_logo_goes_under_the_charts():
    from openpyxl.drawing.image import Image as XlImage
    wb = Workbook()
    ws = wb.active
    ws.append(["a"])
    pic = XlImage(io.BytesIO(branding.logo_bytes()))
    pic.width, pic.height = 400, 400                     # about 20 rows, from B3
    ws.add_image(pic, "B3")
    branding.brand_workbook(wb)
    logo = ws._images[-1]
    assert int(logo.anchor[1:]) > 3 + 20
