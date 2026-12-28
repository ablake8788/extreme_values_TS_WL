"""Fault diagnosis module - routes and report files.

    POST /api/modules/fdd         analyze payload + "rates" -> diagnosis JSON (engine.diagnose)
    POST /api/modules/fdd/files   the same + format = docx | xlsx | both (+ explanation from /explain) -> report files
    POST /api/modules/fdd/explain the same -> "What this means" in plain words (modules/explain.py)
"""
from __future__ import annotations

from flask import Blueprint, jsonify, request

from app.modules import common
from app.services.cost_savings import CostRates

from . import engine

bp = Blueprint("mod_fdd", __name__, url_prefix="/api/modules/fdd")
MODULE = "fdd"


def run(data: dict) -> tuple[dict, common.Loaded]:
    loaded = common.load(data)
    rates = CostRates.from_settings(data.get("rates") or {})
    return engine.diagnose(loaded, rates), loaded


@bp.post("")
@common.safe
def diagnose():
    data = request.get_json(force=True) or {}
    res, _ = run(data)
    return jsonify(common.json_safe(res))


@bp.post("/files")
@common.safe
def files():
    data = request.get_json(force=True) or {}
    fmt = str(data.get("format") or "both").lower()
    if fmt not in ("docx", "xlsx", "both"):
        raise ValueError("format must be docx, xlsx or both.")
    res, loaded = run(data)
    if not res.get("available"):
        raise ValueError(res.get("reason") or "Nothing to report.")
    base = common.base_name(data, loaded, "fault_diagnosis")
    ex = _explanation(data, res)
    out = []
    if fmt in ("docx", "both"):
        out.append((base + ".docx", build_docx(res, loaded, ex)))
    if fmt in ("xlsx", "both"):
        out.append((base + ".xlsx", build_xlsx(res, ex)))
    facts = {"report_type": "fault_diagnosis", "source_file": loaded.filename,
             "period_start": loaded.period_start, "period_end": loaded.period_end, **res["totals"]}
    from app.routes.ai_report import _fault_bars
    from app.services.interactive_view import ridge_chart
    from app.services.ridge_data import from_loaded
    charts = [ridge_chart(from_loaded(loaded)), _fault_bars(res) if res.get("faults") else None]
    return jsonify(common.store_files(out, facts, "Fault diagnosis report", charts))


@bp.post("/explain")
@common.safe
def explain_route():
    """The result in plain words ("What this means"): OpenAI with the AI report's key and checks, or built-in."""
    data = request.get_json(force=True) or {}
    res, _ = run(data)
    if not res.get("available"):
        raise ValueError(res.get("reason") or "Nothing to explain.")
    from app.modules import explain
    return jsonify(common.json_safe({"explain": explain.explain(MODULE, res)}))


def _explanation(data: dict, res: dict) -> dict | None:
    """The explanation the page already has (no second OpenAI call), or a new one; None if switched off."""
    if str(data.get("explain", "1")).lower() in ("0", "false", "no"):
        return None
    ex = data.get("explanation")
    if isinstance(ex, dict) and ex.get("headline"):
        return ex
    from app.modules import explain
    try:
        return explain.explain(MODULE, res)
    except Exception:  # noqa: BLE001 - the report is made without it
        return None


def build_docx(res: dict, loaded, ex: dict | None = None) -> bytes:
    t = res["totals"]
    doc = common.new_docx("Fault diagnosis report",
                          f"{loaded.customer or loaded.filename} · {res['period_start'][:10]} to {res['period_end'][:10]}")
    doc.add_heading("Summary", level=1)
    doc.add_paragraph(
        f"{t['sensors']} sensor(s) checked against {len(engine.RULES)} fault rules. {t['faults']} fault(s) found: "
        f"{t['high']} high, {t['medium']} medium and {t['low']} low priority. Estimated cost of the faults: "
        f"{common.money(t['annual_cost'])} a year. Portfolio health {t['health'] if t['health'] is not None else '-'} / 100 "
        f"(grade {t['grade']}).")
    from app.modules.explain import add_to_doc
    add_to_doc(doc, ex)
    doc.add_heading("Faults by priority", level=1)
    if res["faults"]:
        common.add_table(doc, ["#", "Priority", "Fault", "Sensor", "Confidence", "Cost / year"],
                         [[i, f["severity"], f["title"], f["sensor"], f"{round(100 * f['confidence'])}%",
                           common.money(f["annual_cost"])] for i, f in enumerate(res["faults"], 1)],
                         [0.3, 0.7, 2.0, 2.4, 0.8, 0.9])
    else:
        doc.add_paragraph("No faults found for the chosen sensors and period.")
    doc.add_heading("Sensor health", level=1)
    common.add_table(doc, ["Sensor", "Readings", "Health", "Grade", "Faults", "Cost / year"],
                     [[x["label"], x["readings"], x.get("health") if x.get("health") is not None else "-", x["grade"],
                       len(x["faults"]), common.money(x.get("annual_cost") or 0)] for x in res["sensors"]],
                     [3.0, 0.8, 0.7, 0.6, 0.6, 0.9])
    if res["faults"]:
        doc.add_heading("Fault details and recommended fixes", level=1)
        for i, f in enumerate(res["faults"], 1):
            doc.add_heading(f"{i}. {f['title']} - {f['sensor']}", level=2)
            doc.add_paragraph(f"Priority {f['severity']} · {f['category']} · confidence {round(100 * f['confidence'])}% · "
                              f"estimated cost {common.money(f['annual_cost'])} a year"
                              + (f" · seen {f['first']} to {f['last']}" if f.get("first") else ""))
            p = doc.add_paragraph()
            p.add_run("Evidence: ").bold = True
            p.add_run(f["evidence"])
            p = doc.add_paragraph()
            p.add_run("Probable causes: ").bold = True
            p.add_run("; ".join(f["causes"]) + ".")
            p = doc.add_paragraph()
            p.add_run("Recommended actions: ").bold = True
            p.add_run("; ".join(f["actions"]) + ".")
    doc.add_heading("Method", level=1)
    doc.add_paragraph(res["method"])
    st = res["settings"]
    doc.add_paragraph(
        f"Thresholds (config.ini [fdd]): comfort {st['comfort_low_f']:g}-{st['comfort_high_f']:g}°F in occupied hours, "
        f"setback at least {st['setback_min_f']:g}°F, frozen reading {st['stuck_hours']:g} h, short cycling above "
        f"{st['cycles_per_day']:g} cycles a day, morning recovery {st['recovery_limit_min']:g} min, drift "
        f"{st['drift_per_month_f']:g}°F a month, freeze {st['freeze_f']:g}°F, overheat {st['overheat_f']:g}°F. "
        f"Cost rates: {res['rates']['equipment_kw']:g} kW, ${res['rates']['energy_price_kwh']:g}/kWh, "
        f"waste share {res['rates']['waste_share']:g}. Source file: {res['source_file']}.")
    return common.docx_bytes(doc)


def build_xlsx(res: dict, ex: dict | None = None) -> bytes:
    faults = [[i, f["severity"], f["title"], f["category"], f["sensor"], f["site"], round(100 * f["confidence"]),
               f["annual_cost"], f["hours"], f.get("first"), f.get("last"), f["evidence"], "; ".join(f["causes"]),
               "; ".join(f["actions"])] for i, f in enumerate(res["faults"], 1)]
    sensors = [[x["label"], x["site"], x.get("sensor_id"), x["readings"], x["start"], x["end"], x.get("interval_min"),
                x.get("health"), x["grade"], len(x["faults"]), x.get("annual_cost")] for x in res["sensors"]]
    from app.modules.explain import sheet_rows
    return common.xlsx_bytes(([("What this means", ["Part", "Text"], sheet_rows(ex))] if ex else []) + [
        ("Faults", ["#", "Priority", "Fault", "Category", "Sensor", "Site", "Confidence %", "Cost / year ($)",
                    "Hours", "First", "Last", "Evidence", "Probable causes", "Recommended actions"], faults),
        ("Sensor health", ["Sensor", "Site", "Sensor ID", "Readings", "Start", "End", "Interval (min)", "Health",
                           "Grade", "Faults", "Cost / year ($)"], sensors),
    ])
