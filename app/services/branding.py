"""
branding.py - the Titanium Analytics logo and copyright line on every report.

  Word  (.docx)  brand_docx(blob): the logo in the page header and the copyright line in the page
                 footer of every page. Applied to the finished file where reports are kept
                 (routes/ai_report.py _store / _save_copy, history_writer.save_reports), so every
                 Word report gets it, also ones added later. Running it twice changes nothing.
  Excel (.xlsx)  brand_workbook(wb, skip=...): the copyright line in the print footer of every sheet,
                 and the logo + copyright line under the content of each report sheet. Called by each
                 Excel builder just before wb.save (the large Data sheets are written after that by
                 xlsx_fast, so they get the print footer only).
  Pages          COPYRIGHT and LOGO_WEB for the app page, the sign-in page and the print view.
"""
from __future__ import annotations

import io
from pathlib import Path

COPYRIGHT = "\u00a9 2026 Titanium Analytics. Copyright protected. All rights reserved."
_STATIC = Path(__file__).resolve().parents[1] / "static" / "img"
LOGO = _STATIC / "titanium_logo.jpg"          # 1200 x 400, for Word / Excel
LOGO_WEB = "/static/img/titanium_logo_web.png"
_GREY = (0x5D, 0x69, 0x75)


def logo_bytes() -> bytes | None:
    try:
        return LOGO.read_bytes()
    except OSError:
        return None


# ------------------------------------------------------------------ Word
def _has_copyright(doc) -> bool:
    for sec in doc.sections:
        for f in (sec.footer, sec.first_page_footer, sec.even_page_footer):
            try:
                if not f.is_linked_to_previous and any(COPYRIGHT in p.text for p in f.paragraphs):
                    return True
            except Exception:                       # noqa: BLE001
                continue
    return False


def _stories(doc, sec, first: bool, attr: str):
    """The header or footer parts of one section that are really used and not linked to the previous section."""
    out = [getattr(sec, attr)]
    if sec.different_first_page_header_footer:
        out.append(getattr(sec, "first_page_" + attr))
    if doc.settings.odd_and_even_pages_header_footer:
        out.append(getattr(sec, "even_page_" + attr))
    return [s for s in out if first or not s.is_linked_to_previous]


def brand_document(doc) -> None:
    """Logo at the top of every page header, copyright line at the bottom of every page footer."""
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Inches, Pt, RGBColor

    if _has_copyright(doc):
        return
    logo = logo_bytes()
    for i, sec in enumerate(doc.sections):
        if logo:
            for hdr in _stories(doc, sec, i == 0, "header"):
                hdr.is_linked_to_previous = False
                paras = hdr.paragraphs
                p = paras[0] if paras and not paras[0].text.strip() and not paras[0].runs else (
                    paras[0].insert_paragraph_before() if paras else hdr.add_paragraph())
                p.alignment = WD_ALIGN_PARAGRAPH.LEFT
                p.paragraph_format.space_after = Pt(4)
                p.add_run().add_picture(io.BytesIO(logo), width=Inches(1.8))
        for ftr in _stories(doc, sec, i == 0, "footer"):
            ftr.is_linked_to_previous = False
            p = ftr.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.space_before = Pt(4)
            r = p.add_run(COPYRIGHT)
            r.font.size = Pt(8)
            r.font.color.rgb = RGBColor(*_GREY)


def brand_docx(blob: bytes) -> bytes:
    from docx import Document
    doc = Document(io.BytesIO(blob))
    if _has_copyright(doc):
        return blob
    brand_document(doc)
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


# ------------------------------------------------------------------ Excel
def _anchor_row(anchor) -> int:
    """1-based top row of a picture or chart anchor ("B10" or an anchor object)."""
    if isinstance(anchor, str):
        from openpyxl.utils.cell import coordinate_from_string
        return coordinate_from_string(anchor)[1]
    try:
        return anchor._from.row + 1
    except AttributeError:
        return 1


def _bottom_row(ws) -> int:
    """Last row with content, counting pictures and charts that hang below the cells (about 20 px a row)."""
    bottom = ws.max_row
    for img in getattr(ws, "_images", []):
        bottom = max(bottom, _anchor_row(img.anchor) + int((img.height or 0) / 20) + 1)
    for ch in getattr(ws, "_charts", []):
        bottom = max(bottom, _anchor_row(ch.anchor) + int((ch.height or 7.5) * 37.8 / 20) + 1)
    return bottom


def brand_workbook(wb, skip: tuple[str, ...] = ("Data",)) -> None:
    """Print footer on every sheet; logo + copyright under the content of every sheet not in skip."""
    from openpyxl.drawing.image import Image as XlImage
    from openpyxl.styles import Font

    logo = logo_bytes()
    for ws in wb.worksheets:
        for footer in (ws.oddFooter, ws.evenFooter, ws.firstFooter):
            footer.center.text = COPYRIGHT.replace("&", "&&")
            footer.center.size = 8
            footer.center.color = "5D6975"
        if ws.title in skip or ws.sheet_state != "visible":
            continue
        if any(COPYRIGHT == c.value for c in ws["A"][-3:]):
            continue
        row = _bottom_row(ws) + 2
        if logo:
            img = XlImage(io.BytesIO(logo))
            img.width, img.height = 210, 70
            ws.add_image(img, f"A{row}")
            row += 4
        cell = ws.cell(row=row, column=1, value=COPYRIGHT)
        cell.font = Font(size=8, italic=True, color="5D6975")


def brand_xlsx(blob: bytes) -> bytes:
    """For a finished .xlsx (small files only - large ones are branded by their builder)."""
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(blob))
    brand_workbook(wb)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def brand_file(name: str, blob: bytes) -> bytes:
    """Word files get the References section (services/references.py), the logo and copyright; Excel files get a
    References sheet; anything else is returned as it is (Excel is branded by its builder).
    Never fails a report: on any problem the file is returned unchanged."""
    low = str(name).lower()
    if not blob or not low.endswith((".docx", ".xlsx")):
        return blob
    from app.services import references          # "References": how it was built, methods, sources
    if low.endswith(".xlsx"):
        try:
            return references.add_to_xlsx(blob)
        except Exception:                            # noqa: BLE001
            import logging
            logging.getLogger(__name__).exception("Could not add the References sheet to %s", name)
            return blob
    try:
        blob = references.add_to_docx(blob)
    except Exception:                                # noqa: BLE001
        import logging
        logging.getLogger(__name__).exception("Could not add the References section to %s", name)
    try:
        return brand_docx(blob)
    except Exception:                                # noqa: BLE001
        import logging
        logging.getLogger(__name__).exception("Could not add the logo / copyright to %s", name)
        return blob
