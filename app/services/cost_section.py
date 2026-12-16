"""cost_section.py - "Cost and savings figures": one section added to every report of the TS and WL sides
(Generate report & chart, Trends forecast and questions, Application Performance Evaluation,
Due diligence report, AI report, and the reports rebuilt from TS History / WL History).

The figures come from the same data as the report (services/cost_savings.py with the [costs] rates):
    for_analysis(data, table)   the /api/analyze payload (+ the analysis table, so TS is not run twice)
    for_run(run_id, start, end) a saved history run
    add_to_docx(blob, res)      -> the Word report with the section at the end (right after the last section)
    add_sheet(wb, res)          a "Cost and savings" sheet in an openpyxl workbook (before it is saved)
A failure never stops a report: the section then says the figures could not be calculated.
"""
from __future__ import annotations

import io

from app.services import cost_savings as cs

TITLE = "Cost and savings figures"
NOTE = ("Estimates from this report's data and the cost rates in config.ini [costs] (also on the Cost and savings "
        "panel). Replace the rates with the site's own figures for budget decisions; the Cost and savings report "
        "has the full detail by sensor and month.")


# =============================================================== the figures
def with_history(res: dict, site: str | None) -> dict:
    """Adds the site's cost history from the saved runs (ta.CostResult, services/cost_results.py)."""
    if res and not res.get("error") and site:
        from app.services.cost_results import site_history
        res["site"] = site
        res["history"] = site_history(site, res.get("kind") or "ts")
    return res


def _site_of(data: dict) -> str:
    """The Site of the report's data (the filter, else the file's Site column when it has one site)."""
    f = data.get("filters") or {}
    for k, v in f.items():
        if str(k).strip().lower() in ("site", "site name", "sitename") and v not in (None, "", "__all__", "All"):
            return str(v)
    try:
        from app.routes import api
        from app.services.analytics_summary import _file_meta
        path = api._resolve_path(data.get("token", ""))
        return _file_meta(path, f).get("site", "") if path else ""
    except Exception:  # noqa: BLE001
        return ""


def for_analysis(data: dict, table=None) -> dict:
    """Cost and savings of the report's data: TS from the analysis table, WL from the readings file;
    plus the site's cost history from the saved runs."""
    try:
        value_column = str(data.get("value_column") or "")
        rates = cs.CostRates.from_settings(data.get("rates") or {})
        if cs.kind_of(value_column) == "wl" or table is None:
            from app.routes.costs import _compute
            res, _ = _compute(data)
        else:
            from app.services.report_generator import series_blocks
            res = cs.ts_costs(table, value_column, rates, series_blocks(table) or None)
    except Exception as exc:  # noqa: BLE001 - the report is built without the figures
        return {"error": str(exc) or exc.__class__.__name__}
    return with_history(res, _site_of(data))


def for_run(run_id: int, start=None, end=None) -> dict:
    try:
        from app.services import history_reader as hr
        res = hr.cost_analysis(run_id, start, end)
        site = hr.run_info(run_id).get("SiteName") or ""
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc) or exc.__class__.__name__}
    return with_history(res, site)


def for_results(raw, value_column: str = "Value") -> dict:
    """The AI report's results file (TS only: the WL incidents are not in a results file)."""
    try:
        from app.services.report_generator import series_blocks
        rates = cs.CostRates.from_settings()
        t = raw.copy()
        return cs.ts_costs(t, value_column, rates, series_blocks(t) or None)
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc) or exc.__class__.__name__}


def _usd(x) -> str:
    x = float(x or 0)
    return f"${x:,.0f}" if abs(x) >= 100 else f"${x:,.2f}"


def _n(x, d=0) -> str:
    return f"{float(x or 0):,.{d}f}"


def lead(res: dict) -> str:
    T = res.get("totals") or {}
    per = f"{res.get('period_start', '')} to {res.get('period_end', '')}"
    if res.get("kind") == "wl":
        ns = int(T.get('sensors', 0) or 0)
        return (f"From {per}, {ns:,} sensor{'s' if ns != 1 else ''} recorded {T.get('incidents', 0):,} leak incidents and "
                f"{_n(T.get('leak_hours'))} leak hours - about {_n(T.get('gallons'))} gallons of water. At the cost rates "
                f"that is {_usd(T.get('total'))} in the period, about {_usd(T.get('per_year'))} a year. Repairing the "
                f"{T.get('repeat_leakers', 0):,} repeat leaker{'s' if T.get('repeat_leakers', 0) != 1 else ''} is estimated to save "
                f"{_usd(T.get('savings_per_year'))} a year.")
    return (f"From {per}, the readings were abnormal (Extreme, Persistent or Confirmed shift) for "
            f"{_n(T.get('abnormal_hours'))} hours, {float(T.get('abnormal_share') or 0):.1%} of the time - about "
            f"{_n(T.get('kwh'))} kWh of wasted energy, {_usd(T.get('total'))} in the period, about "
            f"{_usd(T.get('per_year'))} a year. Fixing the causes is estimated to save "
            f"{_usd(T.get('savings_per_year'))} a year.")


def key_figures(res: dict) -> list[tuple[str, str]]:
    T = res.get("totals") or {}
    if res.get("kind") == "wl":
        return [("Leak incidents", _n(T.get("incidents"))), ("Leak hours", _n(T.get("leak_hours"))),
                ("Water lost", f"{_n(T.get('gallons'))} gal"), ("Water cost", _usd(T.get("water_cost"))),
                ("Incident response cost", _usd(T.get("incident_cost"))), ("Total cost in the period", _usd(T.get("total"))),
                ("Cost per year", _usd(T.get("per_year"))), ("Estimated savings per year", _usd(T.get("savings_per_year"))),
                ("Sensors with leaks / repeat leakers", f"{T.get('sensors_with_leaks', 0):,} / {T.get('repeat_leakers', 0):,}")]
    return [("Hours analyzed", _n(T.get("hours"))),
            ("Abnormal hours", f"{_n(T.get('abnormal_hours'))} ({float(T.get('abnormal_share') or 0):.1%})"),
            ("Wasted energy", f"{_n(T.get('kwh'))} kWh"), ("Cost in the period", _usd(T.get("total"))),
            ("Cost per year", _usd(T.get("per_year"))), ("Estimated savings per year", _usd(T.get("savings_per_year")))]


def top_sensors(res: dict, n: int = 10) -> tuple[list, list]:
    rows = (res.get("by_sensor") or [])[:n]
    if res.get("kind") == "wl":
        return (["Sensor group", "Sensor", "Incidents", "Leak hours", "Gallons", "Per year"],
                [(r.get("Sensor group", ""), r.get("Sensor name", ""), _n(r.get("incidents")),
                  _n((r.get("leak_minutes") or 0) / 60, 1), _n(r.get("gallons")), _usd(r.get("per_year"))) for r in rows])
    return (["Sensor", "Abnormal hours", "Share", "kWh", "Per year"],
            [(r.get("sensor", ""), _n(r.get("abnormal_hours")), f"{float(r.get('abnormal_share') or 0):.1%}",
              _n(r.get("kwh")), _usd(r.get("per_year"))) for r in rows])


def history_lead(res: dict) -> str:
    h = res.get("history") or []
    cost = sum(float(x.get("TotalCost") or 0) for x in h)
    save = sum(float(x.get("Savings") or 0) for x in h)
    return (f"Saved runs for {res.get('site')} ({len(h)} month{'s' if len(h) != 1 else ''}, "
            f"{h[0]['MonthStart'][:7]} to {h[-1]['MonthStart'][:7]}): {_usd(cost)} in costs, {_usd(save)} of possible "
            "savings. From ta.CostResult (newest saved run per sensor and month).") if h else ""


def history_table(res: dict, numbers: bool = False) -> tuple[list, list]:
    wl = res.get("kind") == "wl"
    head = ["Month", "Sensors", "Leak incidents / gallons" if wl else "Abnormal hours / kWh", "Cost", "Savings"]
    rows = []
    for x in res.get("history") or []:
        what = (f"{_n(x.get('Incidents'))} / {_n(x.get('Gallons'))} gal" if wl
                else f"{_n(x.get('AbnormalHours'))} h / {_n(x.get('Kwh'))} kWh")
        cost, save = float(x.get("TotalCost") or 0), float(x.get("Savings") or 0)
        rows.append((str(x.get("MonthStart"))[:7], int(x.get("Sensors") or 0), what,
                     round(cost, 2) if numbers else _usd(cost), round(save, 2) if numbers else _usd(save)))
    return head, rows


def rates_rows(res: dict) -> list:
    from app.services.cost_report import RATE_LABELS
    r = res.get("rates") or {}
    return [(lab, r.get(k), unit) for k, lab, unit in RATE_LABELS.get(res.get("kind") or "ts", []) if k in r]


BASIS_TITLE = "How the yearly cost is calculated"
RULES_TITLE = "How the yearly cost changes with different counting rules"


def basis_lines(res: dict) -> list[str]:
    """The calculation of the totals, step by step, with this report's numbers."""
    b = (res or {}).get("basis") or {}
    if not b:
        return []
    days, f = float(b.get("days") or 0), b.get("year_factor")
    if f:
        out = [f"Period: {b.get('period_start')} to {b.get('period_end')}, {days:,.0f} days. Yearly figures = "
               f"figures for the period x 365 / {days:,.0f} = x {float(f):,.3f}."]
        yearly = f"a year: {_usd(b.get('total'))} x {float(f):,.3f} = {_usd(b.get('per_year'))}."
    else:
        out = [f"Period: {b.get('period_start')} to {b.get('period_end')}, {int(b.get('runs') or 0)} saved runs. Yearly "
               "figures = each run's figures x 365 / its own days, added."]
        yearly = f"a year: {_usd(b.get('per_year'))}."
    if res.get("kind") == "wl":
        out += [
            f"Alerts: {_n(b.get('alerts'))} (each sensor in each alert) x {_usd(b.get('incident_cost'))} per alert = "
            f"{_usd(b.get('alert_cost'))}.",
            f"Water: {_n(b.get('leak_minutes'))} leak minutes x {float(b.get('leak_flow_gpm') or 0):g} gal/min = "
            f"{_n(b.get('gallons'))} gal x ${float(b.get('water_price_per_kgal') or 0):,.2f} per 1,000 gal = "
            f"{_usd(b.get('water_cost'))}.",
            f"Cost: {_usd(b.get('alert_cost'))} + {_usd(b.get('water_cost'))} = {_usd(b.get('total'))} in the period; " + yearly,
            f"Savings: the {_n(b.get('repeat_sensors'))} repeat leakers ({int(b.get('repeat_incidents') or 0)} alerts or "
            f"more) cost {_usd(b.get('repeat_per_year'))} a year; {float(b.get('avoided_share') or 0):.0%} of it avoided "
            f"by repairing them = {_usd(b.get('savings_per_year'))} a year.",
        ]
    else:
        out += [
            f"Abnormal time: {_n(b.get('abnormal_hours'))} of {_n(b.get('hours'))} hours analyzed were Extreme, "
            "Persistent or Confirmed shift.",
            f"Wasted energy: {_n(b.get('abnormal_hours'))} h x {float(b.get('equipment_kw') or 0):g} kW x "
            f"{float(b.get('waste_share') or 0):.0%} wasted = {_n(b.get('kwh'))} kWh.",
            f"Cost: {_n(b.get('kwh'))} kWh x ${float(b.get('energy_price_kwh') or 0):,.2f} per kWh = "
            f"{_usd(b.get('total'))} in the period; " + yearly,
            f"Savings: {float(b.get('avoided_share') or 0):.0%} of the yearly cost avoided by fixing the causes = "
            f"{_usd(b.get('savings_per_year'))} a year.",
        ]
    return out


def rules_table(res: dict, numbers: bool = False) -> tuple[list, list, str]:
    """(header, rows, note) of the counting rules (water leak only); no rows for time series."""
    rules = (res or {}).get("rules") or {}
    rows_in = rules.get("rows") or []
    if not rows_in:
        return [], [], ""
    now = float(rows_in[0].get("per_year") or 0)
    head = ["Counting rule", "Alerts charged", "Alert cost", "Water cost", "Cost a year", "Change from now"]
    rows = []
    for r in rows_in:
        py = float(r.get("per_year") or 0)
        ch = py - now
        rule = r["rule"] + (" (estimate)" if r.get("estimate") else "")
        if numbers:
            rows.append((rule, int(r.get("alerts") or 0), round(float(r.get("alert_cost") or 0), 2),
                         round(float(r.get("water_cost") or 0), 2), round(py, 2), round(ch, 2)))
        else:
            rows.append((rule, _n(r.get("alerts")), _usd(r.get("alert_cost")), _usd(r.get("water_cost")), _usd(py),
                         "-" if r.get("key") == "now" else f"{'-' if ch < 0 else '+'}{_usd(abs(ch))} "
                                                            f"({ch / now:+.0%})" if now else "-"))
    return head, rows, rules.get("note", "")


# =============================================================== Word
def _trim_end(doc) -> None:
    """Drop the empty paragraphs at the end of the body (a page break, picture or field is kept)."""
    from docx.oxml.ns import qn
    body = doc.element.body
    for el in reversed(list(body)):
        if el.tag == qn("w:sectPr"):
            continue
        if el.tag != qn("w:p"):
            break
        if "".join(t.text or "" for t in el.iter(qn("w:t"))).strip():
            break
        if any(True for _ in el.iter(qn("w:drawing"))) or any(True for _ in el.iter(qn("w:br"))) \
                or any(True for _ in el.iter(qn("w:fldChar"))) or el.find(".//" + qn("w:sectPr")) is not None:
            break
        body.remove(el)


def _take_closing(doc):
    """The report's closing line ("Generated 2026-12-14 09:31 by ...", "This report was generated
    automatically ..."), taken out so it can follow the cost section; None if the report has none."""
    from docx.oxml.ns import qn
    body = doc.element.body
    last = next((el for el in reversed(list(body)) if el.tag != qn("w:sectPr")), None)
    if last is None or last.tag != qn("w:p"):
        return None
    text = "".join(t.text or "" for t in last.iter(qn("w:t"))).strip()
    if text.startswith(("Generated ", "This report was generated", "Prepared ")):
        body.remove(last)
        _trim_end(doc)
        return last
    return None


def add_to_docx(blob: bytes, res: dict | None) -> bytes:
    """The Word report with the Cost and savings figures section at the end, right after the last section (no new page)."""
    if not res:
        return blob
    from docx import Document
    from docx.shared import Inches

    from app.services.cost_report import MUTED, _bar_png, _h, _p, _table
    doc = Document(io.BytesIO(blob))
    _trim_end(doc)                          # continue right after the last section: no new page, no empty lines
    closing = _take_closing(doc)            # "Generated ... by ..." stays the report's last line
    _h(doc, TITLE, 1)
    if res.get("error"):
        _p(doc, f"The cost and savings figures could not be calculated for this report: {res['error']}", 10, MUTED, italic=True)
    else:
        wl = res.get("kind") == "wl"
        _p(doc, lead(res))
        _table(doc, ["Key figure", "Value"], key_figures(res), [3.2, 2.4], align_right=(1,))
        recs = (res.get("recommendations") or [])[:8]
        if recs:
            _h(doc, "Recommendations, ranked by savings", 2)
            _table(doc, ["#", "Recommendation", "Action", "Saving / year"],
                   [(r.get("priority", i + 1), r.get("title", ""), r.get("action", ""),
                     _usd(r["saving_per_year"]) if r.get("saving_per_year") else "-") for i, r in enumerate(recs)],
                   [0.3, 2.3, 3.0, 0.95], align_right=(3,))
        head, rows = top_sensors(res)
        if rows:
            _h(doc, "Highest cost sensors", 2)
            top = (res.get("by_sensor") or [])[:10]
            try:
                labels = [r.get("Sensor name" if wl else "sensor", "") for r in top]
                doc.add_picture(io.BytesIO(_bar_png(labels, [r.get("per_year") or 0 for r in top],
                                                    "Cost per year by sensor", "$ per year")), width=Inches(6.2))
            except Exception:  # noqa: BLE001 - the table carries the same numbers
                pass
            widths = [1.0, 2.2, 0.8, 0.8, 0.8, 0.9] if wl else [2.8, 1.0, 0.7, 0.9, 1.0]
            _table(doc, head, rows, widths, align_right=tuple(range(2 if wl else 1, len(head))))
        hist = res.get("history") or []
        if hist:
            _h(doc, f"Cost history for {res.get('site')} (saved runs)", 2)
            _p(doc, history_lead(res), 10)
            hh, hrows = history_table(res)
            _table(doc, hh, hrows, [1.0, 0.8, 1.6, 1.3, 1.3], align_right=(1, 2, 3, 4))
        rr = rates_rows(res)
        if rr:
            _h(doc, "Cost rates used", 2)
            _table(doc, ["Assumption", "Value", "Unit"], rr, [4.0, 0.9, 1.4], align_right=(1,))
        lines = basis_lines(res)
        if lines:
            _h(doc, BASIS_TITLE, 2)
            for ln in lines:
                try:
                    doc.add_paragraph(ln, style="List Bullet")
                except KeyError:                # a report template without the bullet style
                    _p(doc, "- " + ln, 10)
        head, rows, note = rules_table(res)
        if rows:
            _h(doc, RULES_TITLE, 2)
            _table(doc, head, rows, [2.45, 0.75, 0.85, 0.75, 0.85, 1.2], align_right=(1, 2, 3, 4, 5))
            _p(doc, note, 9, MUTED, italic=True)
    _p(doc, NOTE, 9, MUTED, italic=True)
    if closing is not None:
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


# =============================================================== Excel
def add_sheet(wb, res: dict | None, index: int | None = 1):
    """A "Cost and savings" sheet (call before the workbook is saved)."""
    if not res:
        return None
    from openpyxl.styles import Alignment, Font, PatternFill
    ws = wb.create_sheet("Cost and savings", index if index is not None and index <= len(wb.sheetnames) else None)
    head_fill = PatternFill("solid", fgColor="1F3B57")
    white = Font(bold=True, color="FFFFFF")
    wrap = Alignment(wrap_text=True, vertical="top")
    ws.column_dimensions["A"].width = 44
    for col in "BCDEF":
        ws.column_dimensions[col].width = 18
    ws["A1"] = TITLE
    ws["A1"].font = Font(bold=True, size=14, color="1F3B57")
    r = 3
    if res.get("error"):
        ws.cell(r, 1, f"The cost and savings figures could not be calculated for this report: {res['error']}").alignment = wrap
        r += 2
    else:
        ws.cell(r, 1, lead(res)).alignment = wrap
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=6)
        ws.row_dimensions[r].height = 48
        r += 2

        def table(header, rows):
            nonlocal r
            for j, h in enumerate(header, 1):
                c = ws.cell(r, j, h)
                c.fill, c.font = head_fill, white
            for row in rows:
                r += 1
                for j, v in enumerate(row, 1):
                    ws.cell(r, j, v).alignment = wrap
            r += 2

        table(["Key figure", "Value"], key_figures(res))
        recs = (res.get("recommendations") or [])[:12]
        if recs:
            table(["Recommendation", "Action", "Saving / year"],
                  [(r_.get("title", ""), r_.get("action", ""), round(float(r_.get("saving_per_year") or 0), 2)) for r_ in recs])
        head, rows = top_sensors(res, 20)
        if rows:
            table(head, rows)
        if res.get("history"):
            ws.cell(r, 1, f"Cost history for {res.get('site')} (saved runs)").font = Font(bold=True, color="1F3B57")
            r += 1
            ws.cell(r, 1, history_lead(res)).alignment = wrap
            r += 1
            hh, hrows = history_table(res, numbers=True)
            table(hh, hrows)
        rr = rates_rows(res)
        if rr:
            table(["Assumption", "Value", "Unit"], rr)
        lines = basis_lines(res)
        if lines:
            ws.cell(r, 1, BASIS_TITLE).font = Font(bold=True, color="1F3B57")
            for ln in lines:
                r += 1
                ws.cell(r, 1, ln).alignment = wrap
                ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=6)
                ws.row_dimensions[r].height = 30
            r += 2
        head, rows, note = rules_table(res, numbers=True)
        if rows:
            ws.cell(r, 1, RULES_TITLE).font = Font(bold=True, color="1F3B57")
            r += 1
            table(head, rows)
            ws.cell(r - 1, 1, note).alignment = wrap
            ws.merge_cells(start_row=r - 1, start_column=1, end_row=r - 1, end_column=6)
            ws.row_dimensions[r - 1].height = 42
            r += 1
    ws.cell(r, 1, NOTE).alignment = wrap
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=6)
    ws.row_dimensions[r].height = 42
    return ws
