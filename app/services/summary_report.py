"""Word and Excel files of the Analytics TS & WL Summary (services/analytics_summary.py).

Same structure as "Performance due diligence: Extreme & Change Analytics Lab TS & WL":
Summary (scorecard) - What was tested and how - Speed - Page loading - Scale - Accuracy and detection -
Cost and savings - Reliability, security and maintainability - Recommendations - Limits and sources.
"""
from __future__ import annotations

import io

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor

HEAD = "1F3A5F"
RATING_COLORS = {"Meets": "E3F2E8", "Close": "FFF4D6", "Below": "FBE3E1"}


def _n(v, fmt="{:,.0f}", dash="-"):
    if v is None or v == "":
        return dash
    try:
        return fmt.format(float(v))
    except (TypeError, ValueError):
        return str(v)


def _s(v):
    return "-" if v is None else f"{float(v):,.2f} s"


def _money(v):
    return "-" if v in (None, "") else f"${float(v):,.0f}"


def _pct(v):
    return "-" if v is None else f"{float(v):.1f}%"


# =============================================================== the tables of each section
def tables(s: dict) -> dict:
    """(header, rows) of every table, shared by Word and Excel."""
    return {
        "scorecard": (["Area", "Industry reference", "This report (measured)", "Rating"],
                      [[x["area"], x["reference"], x["measured"], x["rating"]] for x in s["scorecard"]]),
        "speed": (["Case", "Readings", "Sensors", "Load", "Analysis", "Recalculation check", "Cost & savings"],
                  [[r["case"], _n(r["readings"]), _n(r["sensors"]), _s(r["load_s"]), _s(r["analysis_s"]),
                    _s(r["recalc_s"]), _s(r["cost_s"])] for r in s["speed_rows"]]),
        "page": (["Measure", "Good threshold", "Measured", "Rating"],
                 [[r["measure"], r["threshold"], r["value"], r["rating"]] for r in s["page_rows"]]),
        "scale": (["Case", "Readings", "Sensors", "Response to browser", "Download at 50 Mbit/s", "Memory needed (est.)", "Result"],
                  [[r["case"], _n(r["readings"]), _n(r["sensors"]), f"{r['response_mb']:,.1f} MB", f"{r['download_s_50']:,.1f} s",
                    "-" if r["memory_gb"] is None else f"{r['memory_gb']:,.1f} GB", r["result"]] for r in s["scale_rows"]]),
        "detection": (["Case", "Method", "Readings flagged extreme", "Abnormal change", "Flags at schedule-change hours",
                       "Flag episodes per sensor per day", "Flag episodes per hour (all sensors)", "Rating"],
                      [[r["case"], r["method"], _pct(r["extreme_pct"]), _pct(r["change_pct"]), _pct(r["schedule_share"]),
                        _n(r["episodes_per_sensor_day"], "{:,.2f}"), _n(r["alarm_per_hour"], "{:,.1f}"), r["rating"]]
                       for r in s["detection_rows"]]),
        "costs": (["Case", "Kind", "Period", "What was counted", "Cost in period", "Cost per year", "Savings per year"],
                  [[r["case"], r["kind"], r["period"], r["measure"], _money(r["total"]), _money(r["per_year"]),
                    _money(r["savings_per_year"])] for r in s["cost_rows"]]),
        "benchmarks": (["Default", "Value", "Published reference", "Assessment"],
                       [[b["default"], b["value"], b["reference"], b["assessment"]] for b in s["cost_benchmarks"]]),
        "gaps": (["Gap", "Standard", "Risk", "Fix"],
                 [[g["gap"], g["standard"], g["risk"], g["fix"]] for g in s["security"]["gaps"]]),
    }


def history_rows(h: dict) -> tuple[list, list]:
    wl = h["kind"] == "wl"
    head = ["Month", "Sensors", "Leak incidents / gallons" if wl else "Abnormal hours / kWh", "Cost", "Savings"]
    return head, [[str(x.get("MonthStart"))[:7], _n(x.get("Sensors")),
                   (f"{_n(x.get('Incidents'))} / {_n(x.get('Gallons'))} gal" if wl
                    else f"{_n(x.get('AbnormalHours'))} h / {_n(x.get('Kwh'))} kWh"),
                   _money(x.get("TotalCost")), _money(x.get("Savings"))] for x in h["rows"]]


# =============================================================== Word
def _shade(cell, hex_color):
    tcPr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_color)
    tcPr.append(shd)


def _table(doc, header, rows, rating_col=None, widths=None):
    if not rows:
        doc.add_paragraph("No figures for this section.").runs[0].italic = True
        return
    t = doc.add_table(rows=len(rows) + 1, cols=len(header))
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    cells = t._cells                                   # read the grid once (t.cell() re-reads it per call)
    ncol = len(header)
    for i, row in enumerate([header] + rows):
        for j in range(ncol):
            c = cells[i * ncol + j]
            c.text = ""
            p = c.paragraphs[0]
            p.paragraph_format.space_after = Pt(1)
            r = p.add_run(str(row[j]) if j < len(row) else "")
            r.font.size = Pt(8.5)
            if i == 0:
                r.bold = True
                r.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
                _shade(c, HEAD)
            elif rating_col is not None and j == rating_col and str(row[j]) in RATING_COLORS:
                _shade(c, RATING_COLORS[str(row[j])])
                r.bold = True
    if widths:                                         # inches per column (Word reads the cell widths)
        from docx.shared import Inches
        t.autofit = False
        for j, w in enumerate(widths[:ncol]):
            t.columns[j].width = Inches(w)
        for i in range(len(rows) + 1):
            for j, w in enumerate(widths[:ncol]):
                cells[i * ncol + j].width = Inches(w)


def _bullets(doc, items):
    for x in items:
        p = doc.add_paragraph(str(x), style="List Bullet")
        p.paragraph_format.space_after = Pt(2)


def _page_number(paragraph):
    """PAGE field (page numbers in the footer)."""
    run = paragraph.add_run()
    for kind, text in (("begin", None), (None, "PAGE"), ("end", None)):
        if kind:
            el = OxmlElement("w:fldChar")
            el.set(qn("w:fldCharType"), kind)
        else:
            el = OxmlElement("w:instrText")
            el.set(qn("xml:space"), "preserve")
            el.text = text
        run._r.append(el)


def _cost_chart(rows) -> bytes | None:
    """Horizontal bars: cost a year as is and savings a year, per source."""
    rows = [r for r in rows if r["per_year"] or r["savings"]]
    if not rows:
        return None
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    rows = rows[:8]
    fig, ax = plt.subplots(figsize=(6.6, 0.42 * len(rows) + 0.75), dpi=160)
    y = range(len(rows))
    ax.barh([i + 0.2 for i in y], [r["per_year"] for r in rows], height=0.38, color="#9aa7b4", label="Cost a year (as is)")
    ax.barh([i - 0.2 for i in y], [r["savings"] for r in rows], height=0.38, color="#2f6fed", label="Savings a year")
    for i, r in enumerate(rows):
        ax.text(r["per_year"], i + 0.2, f"  ${r['per_year']:,.0f}", va="center", fontsize=7, color="#3a4753")
        ax.text(r["savings"], i - 0.2, f"  ${r['savings']:,.0f}", va="center", fontsize=7, color="#1f3a5f")
    ax.set_yticks(list(y))
    ax.set_yticklabels([r["case"] for r in rows], fontsize=7.5)
    ax.invert_yaxis()
    ax.xaxis.set_visible(False)
    for sp in ("top", "right", "bottom"):
        ax.spines[sp].set_visible(False)
    ax.set_xlim(0, max(max(r["per_year"], r["savings"]) for r in rows) * 1.3 or 1)
    ax.legend(fontsize=7, frameon=False, loc="lower left", bbox_to_anchor=(0, 1.0), ncol=2)
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    plt.close(fig)
    return buf.getvalue()


def _kpi_tiles(doc, kpis, level):
    cols = 3
    rows = (len(kpis) + cols - 1) // cols
    t = doc.add_table(rows=rows * 2, cols=cols)
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    cells = t._cells
    for k, kp in enumerate(kpis):
        r, c = divmod(k, cols)
        v = cells[(r * 2) * cols + c]
        lab = cells[(r * 2 + 1) * cols + c]
        fill = RATING_COLORS.get(level, "EEF3F8") if k == 0 else "EEF3F8"
        for cell in (v, lab):
            _shade(cell, fill)
        v.text = lab.text = ""
        rv = v.paragraphs[0].add_run(kp["value"])
        rv.bold = True
        rv.font.size = Pt(15 if k else 13)
        rv.font.color.rgb = RGBColor(0x1F, 0x3A, 0x5F)
        rl = lab.paragraphs[0].add_run(kp["label"])
        rl.font.size = Pt(8.5)
        rl.font.color.rgb = RGBColor(0x5D, 0x69, 0x75)
        lab.paragraphs[0].paragraph_format.space_after = Pt(6)


def build_docx(s: dict) -> bytes:
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
    from docx.shared import Inches

    doc = Document()
    st = doc.styles["Normal"]
    st.font.name = "Calibri"
    st.font.size = Pt(10.5)
    for name, size in (("Heading 1", 15), ("Heading 2", 12), ("Title", 26)):
        try:
            doc.styles[name].font.name = "Calibri"
            doc.styles[name].font.size = Pt(size)
            doc.styles[name].font.color.rgb = RGBColor(0x1F, 0x3A, 0x5F)
        except KeyError:
            pass
    sec = doc.sections[0]
    sec.left_margin = sec.right_margin = Inches(0.9)
    sec.top_margin = sec.bottom_margin = Inches(0.8)
    sec.different_first_page_header_footer = True
    hp = sec.header.paragraphs[0]
    hp.text = f"{s['title']}  |  {s['subtitle']}"
    hp.runs[0].font.size = Pt(8)
    hp.runs[0].font.color.rgb = RGBColor(0x5D, 0x69, 0x75)
    fp = sec.footer.paragraphs[0]
    fp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    r = fp.add_run("Confidential - prepared for management  |  Page ")
    r.font.size = Pt(8)
    _page_number(fp)
    tb = tables(s)
    ex = s.get("exec") or {}

    # ---- cover
    for _ in range(5):
        doc.add_paragraph()
    p = doc.add_paragraph()
    rr = p.add_run("Titanium Analytics")
    rr.font.size, rr.bold = Pt(12), True
    rr.font.color.rgb = RGBColor(0x2F, 0x6F, 0xED)
    doc.add_paragraph(s["title"], style="Title")
    p = doc.add_paragraph()
    rr = p.add_run(s["subtitle"])
    rr.font.size = Pt(16)
    rr.font.color.rgb = RGBColor(0x3A, 0x47, 0x53)
    p = doc.add_paragraph()
    rr = p.add_run("Performance and value review of the time series (TS) and water leak (WL) analytics")
    rr.font.size = Pt(11)
    rr.italic = True
    for _ in range(3):
        doc.add_paragraph()
    for k, v in (("Customer", s.get("customer") or "-"), ("Site", s.get("site") or "-"),
                 ("Network Id", s.get("network_id") or "-"),
                 ("Data period", f"{s['period_start'] or 'all data'} to {s['period_end'] or 'all data'}"),
                 ("Prepared", s["generated_at"] + (f" by {s['generated_by']}" if s.get("generated_by") else ""))):
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(2)
        a = p.add_run(f"{k}:  ")
        a.bold = True
        p.add_run(v)
    if s.get("description"):
        p = doc.add_paragraph()
        p.paragraph_format.space_before = Pt(10)
        p.add_run(s["description"]).italic = True
    doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)

    # ---- executive summary (one page)
    doc.add_heading("Executive summary", level=1)
    p = doc.add_paragraph()
    rr = p.add_run(ex.get("headline") or "")
    rr.bold, rr.font.size = True, Pt(12)
    if ex.get("kpis"):
        _kpi_tiles(doc, ex["kpis"], ex.get("verdict_level"))
    doc.add_paragraph()
    p = doc.add_paragraph()
    p.add_run("Where we stand").bold = True
    _table(doc, ["Area", "Rating"], [[x["area"], x["rating"]] for x in s["scorecard"]], rating_col=1)
    png = _cost_chart(ex.get("cost_chart") or [])
    if png:
        p = doc.add_paragraph()
        p.paragraph_format.space_before = Pt(6)
        p.add_run("Estimated cost and savings a year").bold = True
        doc.add_picture(io.BytesIO(png), width=Inches(5.6))
    if ex.get("actions"):
        p = doc.add_paragraph()
        p.paragraph_format.space_before = Pt(8)
        p.add_run("Top actions").bold = True
        for a in ex["actions"]:
            q = doc.add_paragraph(style="List Number")
            q.add_run(a["title"] + ". ").bold = True
            q.add_run(a["text"])
    if ex.get("risks"):
        p = doc.add_paragraph()
        p.add_run("Key risks").bold = True
        _bullets(doc, ex["risks"])
    doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)

    # ---- detailed findings
    doc.add_heading("1. Scorecard against industry references", level=1)
    doc.add_paragraph(s["lead"])
    _table(doc, *tb["scorecard"], rating_col=3)

    doc.add_heading("2. What was tested and how", level=1)
    _bullets(doc, s["tested"])

    doc.add_heading("3. Speed of the analyses", level=1)
    doc.add_paragraph(s["sections"]["speed_lead"])
    _table(doc, *tb["speed"])

    doc.add_heading("4. Page loading and responsiveness", level=1)
    doc.add_paragraph(s["sections"]["page_lead"])
    _table(doc, *tb["page"], rating_col=3)

    doc.add_heading("5. Scale, memory and data volume", level=1)
    doc.add_paragraph(s["sections"]["scale_lead"])
    _table(doc, *tb["scale"])
    if s.get("peak_memory_mb"):
        doc.add_paragraph(f"Peak memory of the app's server process so far: {s['peak_memory_mb']:,.0f} MB.")

    doc.add_heading("6. Accuracy and detection quality", level=1)
    doc.add_paragraph(s["sections"]["accuracy_lead"])
    _table(doc, *tb["detection"], rating_col=7)
    _bullets(doc, s["detection_notes"])
    for a in s.get("ai_anomaly") or []:              # AI anomaly score (services/ai_anomaly.py)
        p = doc.add_paragraph()
        p.add_run(f"AI anomaly score - {a['case']}").bold = True
        if a.get("error"):
            doc.add_paragraph(f"The AI anomaly score could not be calculated: {a['error']}")
            continue
        doc.add_paragraph(a["lead"])
        if a.get("top"):
            multi = "Sensor" in a["top_head"]
            _table(doc, a["top_head"], a["top"],
                   widths=[1.15, 1.45, 0.7, 0.6, 0.6, 1.0, 1.2] if multi else [1.3, 0.8, 0.7, 0.7, 1.4, 1.6])
    if s.get("ai_anomaly"):
        p = doc.add_paragraph()
        r = p.add_run("The AI anomaly score is an Isolation Forest (machine learning) score from 0 (ordinary) to 1 (very "
                      "unusual) for every reading, a second opinion next to the rules; settings in config.ini [ai_anomaly]. "
                      "Each TS / WL report has the full AI anomaly score section.")
        r.italic = True
        r.font.size = Pt(9)

    doc.add_heading("7. Cost and savings figures", level=1)
    doc.add_paragraph(s["sections"]["cost_lead"])
    _table(doc, *tb["costs"])
    doc.add_paragraph()
    _table(doc, *tb["benchmarks"])
    _bullets(doc, s["cost_notes"])
    for cb in s.get("cost_basis") or []:             # how the yearly cost is calculated + counting rules
        p = doc.add_paragraph()
        p.add_run(f"How the yearly cost is calculated - {cb['case']}").bold = True
        _bullets(doc, cb["lines"])
        if cb["rules"]:
            p = doc.add_paragraph()
            p.add_run(f"How the yearly cost changes with different counting rules - {cb['case']}").bold = True
            _table(doc, cb["rules_head"], cb["rules"], widths=[2.6, 0.75, 0.85, 0.8, 0.85, 1.15])
            p = doc.add_paragraph()
            r = p.add_run(cb["rules_note"])
            r.italic = True
            r.font.size = Pt(9)
    for h in s.get("cost_history") or []:            # the site's cost history from the saved runs
        p = doc.add_paragraph()
        p.add_run(f"Cost history for {h['site']} ({h['kind'].upper()}, saved runs)").bold = True
        _table(doc, *history_rows(h))

    doc.add_heading("8. Reliability, security and maintainability", level=1)
    doc.add_paragraph(s["sections"]["security_lead"])
    p = doc.add_paragraph()
    p.add_run("In place").bold = True
    _bullets(doc, s["security"]["in_place"])
    p = doc.add_paragraph()
    p.add_run("Gaps").bold = True
    _table(doc, *tb["gaps"])

    doc.add_heading("9. Recommendations", level=1)
    if s["recommendations"]:
        for i, r in enumerate(s["recommendations"], 1):
            p = doc.add_paragraph(style="List Number")
            p.add_run(r["title"] + ". ").bold = True
            p.add_run(r["text"])
    else:
        doc.add_paragraph("No changes needed: every area meets the references.")

    doc.add_heading("10. Limits of this review and sources", level=1)
    _bullets(doc, s["limits"])
    p = doc.add_paragraph()
    p.add_run("Sources").bold = True
    _bullets(doc, [f"{r['title']}, {r['source']}: {r['url']}" for r in s["references"]])
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


# =============================================================== Excel
def build_xlsx(s: dict) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    wb = Workbook()
    head_fill = PatternFill("solid", fgColor=HEAD)
    white = Font(bold=True, color="FFFFFF")
    tb = tables(s)

    def sheet(ws, title_rows, header, rows, rating_col=None, widths=None):
        r0 = 1
        for i, line in enumerate(title_rows):
            ws.cell(row=r0, column=1, value=line).font = Font(bold=(i == 0), size=13 if i == 0 else 10)
            r0 += 1
        r0 += 1
        for j, h in enumerate(header, 1):
            c = ws.cell(row=r0, column=j, value=h)
            c.fill, c.font = head_fill, white
            c.alignment = Alignment(wrap_text=True, vertical="top")
        for i, row in enumerate(rows, r0 + 1):
            for j, v in enumerate(row, 1):
                c = ws.cell(row=i, column=j, value=v)
                c.alignment = Alignment(wrap_text=True, vertical="top")
                if rating_col is not None and j - 1 == rating_col and str(v) in RATING_COLORS:
                    c.fill = PatternFill("solid", fgColor=RATING_COLORS[str(v)])
        for j, w in enumerate(widths or [28] * len(header), 1):
            ws.column_dimensions[ws.cell(row=1, column=j).column_letter].width = w
        ws.freeze_panes = ws.cell(row=r0 + 1, column=1)

    ws = wb.active
    ws.title = "Summary"
    sheet(ws, [f"{s['title']}: {s['subtitle']}",
               f"Generated {s['generated_at']}; period {s['period_start'] or 'all data'} to {s['period_end'] or 'all data'}",
               f"Customer: {s.get('customer') or '-'}   Site: {s.get('site') or '-'}   Network Id: {s.get('network_id') or '-'}",
               s.get("description") or "",
               f"Overall: {(s.get('exec') or {}).get('verdict', '')} - {(s.get('exec') or {}).get('headline', '')}",
               *[f"{k['label']}: {k['value']}" for k in (s.get("exec") or {}).get("kpis", [])[1:]],
               s["lead"]],
          *tb["scorecard"], rating_col=3, widths=[30, 45, 70, 12])
    sheet(wb.create_sheet("Tested"), ["What was tested and how"], ["Item"], [[x] for x in s["tested"]], widths=[140])
    sheet(wb.create_sheet("Speed"), ["Speed of the analyses", s["sections"]["speed_lead"]], *tb["speed"],
          widths=[34, 12, 10, 12, 12, 18, 14])
    sheet(wb.create_sheet("Page loading"), ["Page loading and responsiveness", s["sections"]["page_lead"]], *tb["page"],
          rating_col=3, widths=[34, 20, 26, 12])
    sheet(wb.create_sheet("Scale"), ["Scale, memory and data volume", s["sections"]["scale_lead"]], *tb["scale"],
          widths=[34, 12, 10, 18, 18, 18, 18])
    sheet(wb.create_sheet("Detection"), ["Accuracy and detection quality", s["sections"]["accuracy_lead"]]
          + list(s["detection_notes"]), *tb["detection"], rating_col=7, widths=[30, 14, 14, 14, 16, 16, 16, 12])
    sheet(wb.create_sheet("Costs"), ["Cost and savings figures", s["sections"]["cost_lead"]] + list(s["cost_notes"]),
          *tb["costs"], widths=[30, 8, 26, 40, 16, 16, 16])
    sheet(wb.create_sheet("Cost benchmarks"), ["Cost defaults against published figures"], *tb["benchmarks"],
          widths=[26, 22, 60, 50])
    for cb in s.get("cost_basis") or []:
        name = f"Cost basis {cb['kind'].upper()}"
        n = 2
        while name in wb.sheetnames:
            name = f"Cost basis {cb['kind'].upper()} {n}"
            n += 1
        head = cb["rules_head"]
        sheet(wb.create_sheet(name[:31]), [f"How the yearly cost is calculated - {cb['case']}"] + list(cb["lines"])
              + ([f"How the yearly cost changes with different counting rules - {cb['case']}"] if cb["rules"] else []),
              head, cb["rules_numbers"], widths=[70, 14, 14, 14, 14, 16])
        if cb["rules_note"]:
            ws = wb[name[:31]]
            ws.cell(ws.max_row + 2, 1, cb["rules_note"])
    for a in s.get("ai_anomaly") or []:              # AI anomaly score (services/ai_anomaly.py)
        name = f"AI anomaly {a['case'][:2].strip()}"
        k = 2
        while name in wb.sheetnames:
            name, k = f"AI anomaly {a['case'][:2].strip()} {k}", k + 1
        if a.get("error"):
            sheet(wb.create_sheet(name[:31]), [f"AI anomaly score - {a['case']}",
                                              f"Could not be calculated: {a['error']}"], ["Item"], [])
        else:
            sheet(wb.create_sheet(name[:31]), [f"AI anomaly score - {a['case']}", a["lead"]], a["top_head"], a["top"],
                  widths=[18, 30, 12, 10, 10, 20, 28][:len(a["top_head"])])
    for h in s.get("cost_history") or []:
        sheet(wb.create_sheet(f"Cost history {h['kind'].upper()}"[:31]),
              [f"Cost history for {h['site']} ({h['kind'].upper()}, saved runs, ta.CostResult)"], *history_rows(h),
              widths=[12, 10, 30, 16, 16])
    sec = s["security"]
    sheet(wb.create_sheet("Security"), ["Reliability, security and maintainability", s["sections"]["security_lead"]]
          + [f"In place: {x}" for x in sec["in_place"]], *tb["gaps"], widths=[40, 34, 44, 44])
    sheet(wb.create_sheet("Recommendations"), ["Recommendations"], ["#", "Recommendation", "Why and how"],
          [[i, r["title"], r["text"]] for i, r in enumerate(s["recommendations"], 1)], widths=[5, 40, 110])
    sheet(wb.create_sheet("Limits and sources"), ["Limits of this review and sources"] + list(s["limits"]),
          ["Source", "Publisher", "Link"], [[r["title"], r["source"], r["url"]] for r in s["references"]],
          widths=[60, 40, 70])
    from app.services.branding import brand_workbook
    brand_workbook(wb, skip=())                # logo + copyright
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
