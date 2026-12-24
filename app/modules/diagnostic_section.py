"""The "Diagnostic" chapter of the AI report (Word) and its "Diagnostic" sheet (Excel).

    for_analysis(analysis) -> dict | None     runs the switched-on modules on the analysis behind the report:
                                              TS: fault diagnosis + alerts; WL: water-risk score + alerts;
                                              plus "What this means" (modules/explain.py, OpenAI or built-in)
    add_to_docx(blob, res) -> bytes           the chapter at the end of the Word report (before "Generated ...")
    add_sheet(wb, res, index)                 a "Diagnostic" sheet in the Excel report

Verified savings is not in the chapter: it needs the date of a fix (Diagnostic > Verified savings).
Nothing here can stop the AI report: any failure becomes a one-line note in the chapter.
"""
from __future__ import annotations

import io

TITLE = "Diagnostic"


def for_analysis(analysis: dict | None, rates: dict | None = None) -> dict | None:
    if not isinstance(analysis, dict) or not analysis.get("token"):
        return None
    from app.modules import enabled
    if not any(enabled(k) for k in ("fdd", "alerts", "wl_risk")):
        return None
    try:
        from app.modules import common
        from app.services.cost_savings import CostRates
        loaded = common.load(analysis)
        cr = CostRates.from_settings(rates or analysis.get("rates") or {})
        res = {"kind": loaded.kind, "source_file": loaded.filename,
               "period_start": loaded.period_start[:10], "period_end": loaded.period_end[:10]}
        if loaded.kind == "ts" and enabled("fdd"):
            from app.modules.fdd import engine as fdd
            res["fdd"] = fdd.diagnose(loaded, cr)
        if loaded.kind == "wl" and enabled("wl_risk"):
            from app.modules.wl_risk import engine as wr
            res["wl_risk"] = wr.assess(loaded, cr)
        if enabled("alerts"):
            from app.modules.alerts import engine as al
            res["alerts"] = al.build(loaded, cr)
        if not (res.get("fdd") or res.get("wl_risk") or res.get("alerts")):
            return None
        from app.modules import explain
        try:
            res["explain"] = explain.explain("diagnostic", res)
        except Exception:  # noqa: BLE001
            res["explain"] = None
        return res
    except Exception as exc:  # noqa: BLE001 - the AI report is made without the chapter's figures
        return {"error": str(exc) or exc.__class__.__name__}


def _money(v) -> str:
    v = float(v or 0)
    return f"${v:,.0f}" if abs(v) >= 100 else f"${v:,.2f}"


def add_to_docx(blob: bytes, res: dict | None) -> bytes:
    if not res:
        return blob
    from docx import Document

    from app.services.cost_report import MUTED, _h, _p, _table
    from app.services.cost_section import _take_closing, _trim_end
    doc = Document(io.BytesIO(blob))
    _trim_end(doc)
    closing = _take_closing(doc)
    _h(doc, TITLE, 1)
    if res.get("error"):
        _p(doc, f"The diagnostic modules could not run for this report: {res['error']}", 10, MUTED, italic=True)
    else:
        _p(doc, "Findings of the Diagnostic modules on the same data and period as this report: "
                + ("fault diagnosis of the equipment" if res.get("fdd") else "the leak-risk score of each building")
                + (" and the alerts to act on." if res.get("alerts") else "."))
        from app.modules.explain import add_to_doc
        add_to_doc(doc, res.get("explain"), "What this means", 2)
        f = res.get("fdd")
        if f and f.get("available"):
            t = f["totals"]
            _h(doc, "Fault diagnosis", 2)
            _table(doc, ["Key figure", "Value"],
                   [["Sensors checked", f"{t['sensors']}"], ["Faults (high / medium / low)",
                    f"{t['faults']} ({t['high']} / {t['medium']} / {t['low']})"],
                    ["Estimated cost of the faults a year", _money(t["annual_cost"])],
                    ["Health (grade)", f"{t['health'] if t['health'] is not None else '-'} ({t['grade']})"]],
                   [3.4, 2.2], align_right=(1,))
            if f["faults"]:
                _table(doc, ["Priority", "Fault", "Sensor", "Confidence", "Cost / year"],
                       [[x["severity"], x["title"], x["sensor"], f"{round(100 * x['confidence'])}%", _money(x["annual_cost"])]
                        for x in f["faults"][:12]], [0.8, 2.0, 2.3, 0.8, 0.9], align_right=(3, 4))
        w = res.get("wl_risk")
        if w and w.get("available"):
            p = w["portfolio"]
            _h(doc, "Water-risk score", 2)
            _table(doc, ["Key figure", "Value"],
                   [["Buildings / sensors", f"{p['buildings']} / {p['sensors']}"],
                    ["Leak-risk score (grade; lower is better)", f"{p['score']} ({p['grade']})"],
                    ["Incidents", f"{p['incidents']:,}"], ["Gallons released (estimate)", f"{p['gallons']:,.0f}"],
                    ["Leaks open on the last day", f"{p['open_leaks_now']}"],
                    ["Insured loss avoided (estimate)", _money(p["loss_avoided_est"])]], [3.4, 2.2], align_right=(1,))
            _table(doc, ["Building", "Score", "Grade", "Incidents", "Repeat leakers", "Coverage"],
                   [[b["building"], b["score"], b["grade"], b["incidents"], b["repeat_leakers"], f"{b['coverage_pct']}%"]
                    for b in w["buildings"][:10]], [2.4, 0.7, 0.6, 0.8, 1.0, 0.8], align_right=(1, 3, 4, 5))
        a = res.get("alerts")
        if a and a.get("alerts"):
            c = a["counts"]
            _h(doc, "Alerts", 2)
            _p(doc, f"{len(a['alerts'])} alert(s): {c['Critical']} critical, {c['High']} high, {c['Medium']} medium, "
                    f"{c['Low']} low. Estimated cost if not fixed: {_money(a['annual_cost'])} a year. The most urgent:")
            _table(doc, ["Priority", "Alert", "Sensor", "Respond by"],
                   [[x["severity"], x["title"], x["sensor"], x["respond_by"]] for x in a["alerts"][:10]],
                   [0.8, 2.0, 2.6, 1.3])
        _p(doc, "Verified savings is not part of this chapter: it needs the date of a repair (Diagnostic > Verified "
                "savings). Costs, gallons and loss avoided are estimates from the rates in Cost and savings.", 9, MUTED,
           italic=True)
    if closing is not None:                 # "Generated ... by ..." stays the report's last line
        from docx.oxml.ns import qn
        body = doc.element.body
        sect = body.find(qn("w:sectPr"))
        if sect is not None:
            sect.addprevious(closing)
        else:
            body.append(closing)
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def add_sheet(wb, res: dict | None, index: int | None = None):
    if not res:
        return None
    from openpyxl.styles import Alignment, Font, PatternFill
    ws = wb.create_sheet(TITLE, index if index is not None and index <= len(wb.sheetnames) else None)
    bold, head = Font(bold=True), Font(bold=True, color="FFFFFF")
    fill = PatternFill("solid", fgColor="1F4E79")
    row = 1
    ws.cell(row, 1, "Diagnostic").font = Font(bold=True, size=14)
    row += 2

    def block(title, header, rows):
        nonlocal row
        ws.cell(row, 1, title).font = bold
        row += 1
        for i, h in enumerate(header, 1):
            c = ws.cell(row, i, h)
            c.font, c.fill = head, fill
        row += 1
        for r in rows:
            for i, v in enumerate(r, 1):
                ws.cell(row, i, v).alignment = Alignment(wrap_text=True, vertical="top")
            row += 1
        row += 1

    if res.get("error"):
        ws.cell(row, 1, f"The diagnostic modules could not run: {res['error']}")
    else:
        from app.modules.explain import sheet_rows
        if res.get("explain"):
            block("What this means", ["Part", "Text"], sheet_rows(res["explain"]))
        f = res.get("fdd")
        if f and f.get("available"):
            block("Fault diagnosis", ["Priority", "Fault", "Sensor", "Confidence %", "Cost / year ($)", "Evidence", "Action"],
                  [[x["severity"], x["title"], x["sensor"], round(100 * x["confidence"]), x["annual_cost"], x["evidence"],
                    (x.get("actions") or [""])[0]] for x in f["faults"]])
        w = res.get("wl_risk")
        if w and w.get("available"):
            block("Water-risk score", ["Building", "Score", "Grade", "Incidents", "Repeat leakers", "Coverage %",
                                       "Loss avoided ($, estimate)"],
                  [[b["building"], b["score"], b["grade"], b["incidents"], b["repeat_leakers"], b["coverage_pct"],
                    b["loss_avoided_est"]] for b in w["buildings"]])
        a = res.get("alerts")
        if a and a.get("alerts"):
            block("Alerts", ["Priority", "Alert", "Sensor", "Respond by", "Cost / year ($)", "Action"],
                  [[x["severity"], x["title"], x["sensor"], x["respond_by"], x["annual_cost"], x["action"]]
                   for x in a["alerts"]])
    for col, wd in zip("ABCDEFG", (22, 40, 40, 16, 16, 60, 50)):
        ws.column_dimensions[col].width = wd
    return ws
