"""cost_report.py - the Cost and savings analysis (services/cost_savings.py) as Word and Excel files.

  build_docx(res, location) -> .docx bytes   summary, key figures, recommendations ranked by savings,
                                             costs by sensor / sensor group / month with charts,
                                             assumptions and method
  build_xlsx(res, location) -> .xlsx bytes   sheets: Summary, Recommendations, By sensor, By group,
                                             By month, Assumptions (numbers as numbers, $ formatted)
"""
from __future__ import annotations

import io
from datetime import datetime

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from docx import Document  # noqa: E402
from docx.enum.table import WD_TABLE_ALIGNMENT  # noqa: E402
from docx.enum.text import WD_ALIGN_PARAGRAPH  # noqa: E402
from docx.oxml import OxmlElement  # noqa: E402
from docx.oxml.ns import qn  # noqa: E402
from docx.shared import Inches, Pt, RGBColor  # noqa: E402

NAVY = RGBColor(0x1F, 0x3B, 0x57)
INK = RGBColor(0x1F, 0x2A, 0x33)
MUTED = RGBColor(0x5D, 0x69, 0x75)
GREEN = RGBColor(0x1E, 0x8E, 0x4F)
HEAD_FILL, LINE = "1F3B57", "D5DBE1"
BAR, BAR2 = "#2f6fed", "#9db8f5"

RATE_LABELS = {
    "wl": [("leak_flow_gpm", "Leak flow while a sensor is wet", "gal/min"),
           ("water_price_per_kgal", "Water and sewer price", "$ per 1,000 gal"),
           ("incident_cost", "Cost per leak incident (inspection, clean-up, small repair)", "$"),
           ("repeat_incidents", "Incidents that make a sensor a repeat leaker", "incidents"),
           ("wl_avoided_share", "Share of a repeat leaker's cost avoided once repaired", "share")],
    "ts": [("equipment_kw", "Equipment power while running", "kW"),
           ("energy_price_kwh", "Energy price", "$ per kWh"),
           ("waste_share", "Share of the power wasted while readings are abnormal", "share"),
           ("ts_avoided_share", "Share of the waste avoided once the causes are fixed", "share")],
}


def _usd(x) -> str:
    x = float(x or 0)
    return f"${x:,.0f}" if abs(x) >= 100 else f"${x:,.2f}"


def _num(x, d=0) -> str:
    return f"{float(x or 0):,.{d}f}"


def _title(res, location) -> str:
    what = "Water leak cost and savings" if res["kind"] == "wl" else "Energy cost and savings"
    return f"{what} - {location}" if location else what


# ======================================================================== charts
def _bar_png(labels, values, title, xlabel, color=BAR) -> bytes:
    labels, values = list(labels)[::-1], list(values)[::-1]
    fig, ax = plt.subplots(figsize=(8.6, max(2.4, 0.34 * len(labels) + 1.0)), dpi=150)
    ax.barh(range(len(values)), values, color=color, height=0.62)
    ax.set_yticks(range(len(labels)))
    ax.set_yticklabels([str(x)[:48] for x in labels], fontsize=8.5)
    ax.set_title(title, fontsize=11, fontweight="bold", loc="left", color="#16232e")
    ax.set_xlabel(xlabel, fontsize=9)
    ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"${v:,.0f}"))
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.grid(axis="x", color="#e5eaf0")
    ax.set_axisbelow(True)
    vmax = max(values) if values else 0
    for i, v in enumerate(values):
        ax.text(v + vmax * 0.01, i, _usd(v), va="center", fontsize=8, color="#3a4753")
    ax.set_xlim(0, vmax * 1.15 if vmax else 1)
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor="white")
    plt.close(fig)
    return buf.getvalue()


def _month_png(res) -> bytes | None:
    rows = res["by_month"]
    if len(rows) < 2:
        return None
    key = "total" if res["kind"] == "wl" else "cost"
    fig, ax = plt.subplots(figsize=(8.6, 3.0), dpi=150)
    x = range(len(rows))
    if res["kind"] == "wl":
        ax.bar(x, [r["incident_cost"] for r in rows], color=BAR, label="Incident cost", width=0.7)
        ax.bar(x, [r["water_cost"] for r in rows], bottom=[r["incident_cost"] for r in rows], color=BAR2,
               label="Water cost", width=0.7)
        ax.legend(fontsize=8, frameon=False, loc="upper left")
    else:
        ax.bar(x, [r[key] for r in rows], color=BAR, width=0.7)
    ax.set_xticks(list(x))
    ax.set_xticklabels([r["month"] for r in rows], rotation=45, ha="right", fontsize=8)
    ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"${v:,.0f}"))
    ax.set_title("Cost by month", fontsize=11, fontweight="bold", loc="left", color="#16232e")
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.grid(axis="y", color="#e5eaf0")
    ax.set_axisbelow(True)
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor="white")
    plt.close(fig)
    return buf.getvalue()


# ======================================================================== Word
def _shade(cell, hex_fill):
    tcPr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear"); shd.set(qn("w:color"), "auto"); shd.set(qn("w:fill"), hex_fill)
    tcPr.append(shd)


def _table(doc, header, rows, widths, align_right=()):
    t = doc.add_table(rows=1, cols=len(header))
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.LEFT
    for i, h in enumerate(header):
        c = t.rows[0].cells[i]
        c.text = ""
        r = c.paragraphs[0].add_run(h)
        r.bold = True; r.font.size = Pt(9); r.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
        _shade(c, HEAD_FILL)
    for k, row in enumerate(rows):
        cells = t.add_row().cells
        for i, v in enumerate(row):
            cells[i].text = ""
            p = cells[i].paragraphs[0]
            run = p.add_run(str(v))
            run.font.size = Pt(9)
            if i in align_right:
                p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            if k % 2:
                _shade(cells[i], "F4F6F8")
    t.autofit = False
    for i, w in enumerate(widths):
        t.columns[i].width = Inches(w)
    for row in t.rows:
        for i, w in enumerate(widths):
            row.cells[i].width = Inches(w)
    doc.add_paragraph()
    return t


def _p(doc, text, size=10.5, color=INK, bold=False, italic=False, after=6):
    p = doc.add_paragraph()
    r = p.add_run(text)
    r.font.size = Pt(size); r.font.color.rgb = color; r.bold = bold; r.italic = italic
    p.paragraph_format.space_after = Pt(after)
    return p


def _h(doc, text, level=1):
    h = doc.add_heading(text, level=level)
    for r in h.runs:
        r.font.color.rgb = NAVY
        r.font.name = "Calibri"
    return h


def build_docx(res: dict, location: str = "") -> bytes:
    doc = Document()
    sec = doc.sections[0]
    sec.left_margin = sec.right_margin = Inches(0.9)
    sec.top_margin = sec.bottom_margin = Inches(0.8)
    st = doc.styles["Normal"]
    st.font.name = "Calibri"; st.font.size = Pt(10.5)
    T = res["totals"]
    wl = res["kind"] == "wl"

    _p(doc, _title(res, location), 20, NAVY, bold=True, after=2)
    flt = ", ".join(f"{k} = {' / '.join(v) if isinstance(v, (list, tuple)) else v}" for k, v in (res.get("filters") or {}).items())
    _p(doc, f"Period {res['period_start']} to {res['period_end']} ({res['days']:,.0f} days)  ·  Source {res.get('source_file', '')}"
       + (f"  ·  {flt}" if flt else ""), 9, MUTED, after=2)
    _p(doc, f"Prepared {datetime.now():%Y-%m-%d %H:%M} by the Extreme & Change Analytics Lab TS & WL", 9, MUTED, italic=True, after=12)

    _h(doc, "1. Summary")
    if wl:
        _p(doc, (f"{T['sensors']:,} sensors recorded {T['incidents']:,} leak incidents and {T['leak_hours']:,.0f} leak hours "
                 f"in the period - about {T['gallons']:,.0f} gallons of water. At the rates below this cost "
                 f"{_usd(T['total'])} ({_usd(T['per_year'])} a year). {T['repeat_leakers']:,} sensors are repeat leakers "
                 f"(at least {res['rates']['repeat_incidents']} incidents); repairing them is estimated to save "
                 f"{_usd(T['savings_per_year'])} a year."))
    else:
        _p(doc, (f"The readings were abnormal (Extreme, Persistent or Confirmed shift) for {T['abnormal_hours']:,.0f} hours, "
                 f"{T['abnormal_share']:.1%} of the {T['hours']:,.0f} hours analyzed. At the rates below that is about "
                 f"{T['kwh']:,.0f} kWh of wasted energy, {_usd(T['total'])} in the period ({_usd(T['per_year'])} a year). "
                 f"Fixing the causes is estimated to save {_usd(T['savings_per_year'])} a year."))
    key = ([("Leak incidents", _num(T["incidents"])), ("Leak hours", _num(T["leak_hours"])),
            ("Water lost", f"{_num(T['gallons'])} gal"), ("Water cost", _usd(T["water_cost"])),
            ("Incident cost", _usd(T["incident_cost"])), ("Total cost in the period", _usd(T["total"])),
            ("Cost per year", _usd(T["per_year"])), ("Estimated savings per year", _usd(T["savings_per_year"]))]
           if wl else
           [("Hours analyzed", _num(T["hours"])), ("Abnormal hours", f"{_num(T['abnormal_hours'])} ({T['abnormal_share']:.1%})"),
            ("Wasted energy", f"{_num(T['kwh'])} kWh"), ("Cost in the period", _usd(T["total"])),
            ("Cost per year", _usd(T["per_year"])), ("Estimated savings per year", _usd(T["savings_per_year"]))])
    _table(doc, ["Key figure", "Value"], key, [3.2, 2.4], align_right=(1,))

    _h(doc, "2. Recommendations, ranked by savings")
    recs = res["recommendations"][:12]
    if len(res["recommendations"]) > 12:
        _p(doc, f"The 12 largest of {len(res['recommendations'])} recommendations; all are on the Excel report's "
                "Recommendations sheet.", 9, MUTED, italic=True)
    if recs:
        _table(doc, ["#", "Recommendation", "Why", "Action", "Saving / year"],
               [(r["priority"], r["title"], r["why"], r["action"], _usd(r["saving_per_year"]) if r["saving_per_year"] else "-")
                for r in recs], [0.3, 1.6, 2.1, 2.0, 0.85], align_right=(4,))
    else:
        _p(doc, "No cost-relevant findings in this period.")

    _h(doc, "3. Where the cost is")
    top = res["by_sensor"][:15]
    if wl:
        if top:
            doc.add_picture(io.BytesIO(_bar_png([r["Sensor name"] for r in top], [r["per_year"] for r in top],
                                                "Highest cost sensors (per year)", "$ per year")), width=Inches(6.6))
        _table(doc, ["Sensor group", "Sensor", "Incidents", "Leak hours", "Gallons", "Cost", "Per year"],
               [(r["Sensor group"], r["Sensor name"], _num(r["incidents"]), _num(r["leak_minutes"] / 60, 1), _num(r["gallons"]),
                 _usd(r["total"]), _usd(r["per_year"])) for r in top], [0.85, 2.0, 0.7, 0.75, 0.8, 0.75, 0.8],
               align_right=(2, 3, 4, 5, 6))
        groups = [g for g in res["by_group"] if g.get("Sensor group")]
        if len(groups) > 1:
            _h(doc, "By sensor group", 2)
            doc.add_picture(io.BytesIO(_bar_png([g["Sensor group"] for g in groups[:15]], [g["per_year"] for g in groups[:15]],
                                                "Cost by sensor group (per year)", "$ per year", BAR2)), width=Inches(6.6))
    else:
        if top:
            doc.add_picture(io.BytesIO(_bar_png([r["sensor"] for r in top], [r["per_year"] for r in top],
                                                "Cost by sensor (per year)", "$ per year")), width=Inches(6.6))
        _table(doc, ["Sensor", "Abnormal hours", "Share", "kWh", "Cost", "Per year"],
               [(r["sensor"], _num(r["abnormal_hours"]), f"{(r['abnormal_share'] or 0):.1%}", _num(r["kwh"]), _usd(r["cost"]),
                 _usd(r["per_year"])) for r in top], [2.6, 0.9, 0.6, 0.8, 0.8, 0.85], align_right=(1, 2, 3, 4, 5))

    _h(doc, "4. Cost by month")
    png = _month_png(res)
    if png:
        doc.add_picture(io.BytesIO(png), width=Inches(6.6))
    if wl:
        _table(doc, ["Month", "Incidents", "Leak hours", "Gallons", "Water cost", "Incident cost", "Total"],
               [(m["month"], _num(m["incidents"]), _num(m["leak_minutes"] / 60, 1), _num(m["gallons"]), _usd(m["water_cost"]),
                 _usd(m["incident_cost"]), _usd(m["total"])) for m in res["by_month"]],
               [0.8, 0.75, 0.85, 0.9, 0.9, 1.0, 0.9], align_right=(1, 2, 3, 4, 5, 6))
    else:
        _table(doc, ["Month", "Abnormal hours", "Share", "kWh", "Cost"],
               [(m["month"], _num(m["abnormal_hours"]), f"{(m['abnormal_share'] or 0):.1%}", _num(m["kwh"]), _usd(m["cost"]))
                for m in res["by_month"]], [1.0, 1.2, 0.9, 1.0, 1.0], align_right=(1, 2, 3, 4))

    _h(doc, "5. Assumptions and method")
    _p(doc, "The rates are estimates. Replace them with the site's own figures (the Cost and savings panel, "
            "or [costs] in config.ini) for budget decisions.", 10, MUTED, italic=True)
    _table(doc, ["Assumption", "Value", "Unit"],
           [(lab, res["rates"][k], unit) for k, lab, unit in RATE_LABELS[res["kind"]]], [4.0, 0.9, 1.4], align_right=(1,))
    method = ([
        "Water lost = leak minutes x leak flow; water cost = gallons / 1,000 x price.",
        "Incident cost = incidents x cost per incident. An incident on several sensors counts once on each sensor.",
        "Per year = cost in the period x 365 / days covered by the data.",
        "Savings = per year of the repeat leakers x the share avoided once repaired. Other recommendations show "
        "their own estimate (shut-off valve: half of that sensor's cost; shared piping: 30% of the floor's cost).",
        "Leaks still open at export are counted up to the last time in the file.",
    ] if wl else [
        "Abnormal hours = time covered by readings flagged Extreme, Persistent or Confirmed shift by the analysis "
        "(each reading counts until the next, at most two typical steps, so data gaps are not counted).",
        "Wasted energy = abnormal hours x equipment power x share of the power wasted; cost = kWh x energy price.",
        "Per year = cost in the period x 365 / days covered; savings = per year x the share avoided once fixed.",
        "Recommendations: mostly Confirmed shift -> setpoints / schedule; mostly Persistent -> equipment inspection; "
        "otherwise short repeated extremes -> control-loop tuning.",
    ])
    for line in method:
        doc.add_paragraph(line, style="List Bullet")
    from app.services import cost_section as csec       # the same calculation, with this report's numbers
    lines = csec.basis_lines(res)
    if lines:
        _h(doc, csec.BASIS_TITLE, 2)
        for line in lines:
            doc.add_paragraph(line, style="List Bullet")
    head, rows, note = csec.rules_table(res)
    if rows:
        _h(doc, csec.RULES_TITLE, 2)
        _table(doc, head, rows, [2.45, 0.75, 0.85, 0.75, 0.85, 1.2], align_right=(1, 2, 3, 4, 5))
        _p(doc, note, 9, MUTED, italic=True)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


# ======================================================================== Excel
def build_xlsx(res: dict, location: str = "") -> bytes:
    from openpyxl import Workbook
    from openpyxl.drawing.image import Image as XLImage
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wl = res["kind"] == "wl"
    T = res["totals"]
    wb = Workbook()
    head_font = Font(bold=True, color="FFFFFF")
    head_fill = PatternFill("solid", fgColor=HEAD_FILL)
    usd, n0, n1, pct = '"$"#,##0', "#,##0", "#,##0.0", "0.0%"

    def sheet(ws, header, rows, widths, fmts):
        ws.append(header)
        for c in ws[ws.max_row]:
            c.font, c.fill = head_font, head_fill
            c.alignment = Alignment(vertical="center", wrap_text=True)
        start = ws.max_row + 1
        for r in rows:
            ws.append(list(r))
        for j, f in enumerate(fmts, 1):
            if f:
                for i in range(start, ws.max_row + 1):
                    ws.cell(i, j).number_format = f
        for j, w in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(j)].width = w
        ws.freeze_panes = ws.cell(start, 1)

    ws = wb.active
    ws.title = "Summary"
    ws["A1"] = _title(res, location)
    ws["A1"].font = Font(bold=True, size=14, color=HEAD_FILL)
    ws["A2"] = f"Period {res['period_start']} to {res['period_end']} ({res['days']:,.0f} days) - source {res.get('source_file', '')}"
    ws["A3"] = "Rates are estimates - see the Assumptions sheet."
    ws["A2"].font = ws["A3"].font = Font(color="5D6975", italic=True)
    ws.append([])
    rows = ([("Leak incidents", T["incidents"], n0), ("Leak hours", T["leak_hours"], n1), ("Water lost (gal)", T["gallons"], n0),
             ("Water cost", T["water_cost"], usd), ("Incident cost", T["incident_cost"], usd), ("Total cost in the period", T["total"], usd),
             ("Cost per year", T["per_year"], usd), ("Estimated savings per year", T["savings_per_year"], usd),
             ("Sensors", T["sensors"], n0), ("Repeat leakers", T["repeat_leakers"], n0)]
            if wl else
            [("Hours analyzed", T["hours"], n0), ("Abnormal hours", T["abnormal_hours"], n0), ("Abnormal share", T["abnormal_share"], pct),
             ("Wasted energy (kWh)", T["kwh"], n0), ("Cost in the period", T["total"], usd), ("Cost per year", T["per_year"], usd),
             ("Estimated savings per year", T["savings_per_year"], usd), ("Sensors", T["sensors"], n0)])
    ws.append(["Key figure", "Value"])
    for c in ws[ws.max_row]:
        c.font, c.fill = head_font, head_fill
    for lab, v, f in rows:
        ws.append([lab, v])
        ws.cell(ws.max_row, 2).number_format = f
    ws.column_dimensions["A"].width = 34
    ws.column_dimensions["B"].width = 18
    top = res["by_sensor"][:15]
    if top:
        names = [r["Sensor name"] if wl else r["sensor"] for r in top]
        img = XLImage(io.BytesIO(_bar_png(names, [r["per_year"] for r in top], "Highest cost sensors (per year)", "$ per year")))
        img.width, img.height = img.width * 0.55, img.height * 0.55
        ws.add_image(img, "D5")

    sheet(wb.create_sheet("Recommendations"), ["#", "Recommendation", "Why", "Action", "Saving per year"],
          [(r["priority"], r["title"], r["why"], r["action"], r["saving_per_year"]) for r in res["recommendations"]],
          [5, 50, 70, 70, 16], [None, None, None, None, usd])
    for row in wb["Recommendations"].iter_rows(min_row=2):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")

    if wl:
        sheet(wb.create_sheet("By sensor"), ["Sensor group", "Sensor", "Incidents", "Leak hours", "Longest leak (h)", "Open leaks",
                                             "Gallons", "Water cost", "Incident cost", "Total", "Per year"],
              [(r["Sensor group"], r["Sensor name"], r["incidents"], r["leak_minutes"] / 60, r["longest_min"] / 60, r["open_leaks"],
                r["gallons"], r["water_cost"], r["incident_cost"], r["total"], r["per_year"]) for r in res["by_sensor"]],
              [14, 40, 10, 11, 14, 10, 12, 12, 13, 12, 12], [None, None, n0, n1, n1, n0, n0, usd, usd, usd, usd])
        sheet(wb.create_sheet("By group"), ["Sensor group", "Incidents", "Leak hours", "Gallons", "Water cost", "Incident cost", "Total", "Per year"],
              [(g["Sensor group"], g["incidents"], g["leak_minutes"] / 60, g["gallons"], g["water_cost"], g["incident_cost"], g["total"], g["per_year"])
               for g in res["by_group"]], [16, 10, 11, 12, 12, 13, 12, 12], [None, n0, n1, n0, usd, usd, usd, usd])
        sheet(wb.create_sheet("By month"), ["Month", "Incidents", "Leak hours", "Gallons", "Water cost", "Incident cost", "Total"],
              [(m["month"], m["incidents"], m["leak_minutes"] / 60, m["gallons"], m["water_cost"], m["incident_cost"], m["total"])
               for m in res["by_month"]], [10, 10, 11, 12, 12, 13, 12], [None, n0, n1, n0, usd, usd, usd])
    else:
        sheet(wb.create_sheet("By sensor"), ["Sensor", "Hours", "Abnormal hours", "Share", "Confirmed shift h", "Persistent h", "kWh", "Cost", "Per year"],
              [(r["sensor"], r["hours"], r["abnormal_hours"], r["abnormal_share"], r["shift_hours"], r["persistent_hours"], r["kwh"],
                r["cost"], r["per_year"]) for r in res["by_sensor"]],
              [44, 10, 14, 9, 16, 12, 10, 12, 12], [None, n0, n0, pct, n0, n0, n0, usd, usd])
        sheet(wb.create_sheet("By month"), ["Month", "Hours", "Abnormal hours", "Share", "kWh", "Cost"],
              [(m["month"], m["hours"], m["abnormal_hours"], m["abnormal_share"], m["kwh"], m["cost"]) for m in res["by_month"]],
              [10, 10, 14, 9, 10, 12], [None, n0, n0, pct, n0, usd])
    sheet(wb.create_sheet("Assumptions"), ["Assumption", "Value", "Unit"],
          [(lab, res["rates"][k], unit) for k, lab, unit in RATE_LABELS[res["kind"]]], [62, 10, 18], [None, None, None])
    from app.services import cost_section as csec
    lines = csec.basis_lines(res)
    if lines:
        ws = wb["Assumptions"]
        ws.append([])
        ws.append([csec.BASIS_TITLE])
        ws.cell(ws.max_row, 1).font = Font(bold=True)
        for line in lines:
            ws.append([line])
            ws.cell(ws.max_row, 1).alignment = Alignment(wrap_text=True, vertical="top")
    head, rows, note = csec.rules_table(res, numbers=True)
    if rows:
        sheet(wb.create_sheet("Counting rules"), head, rows + [(note,)], [70, 14, 14, 14, 14, 14],
              [None, n0, usd, usd, usd, usd])
    from app.services.branding import brand_workbook
    brand_workbook(wb, skip=())                # logo + copyright
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
