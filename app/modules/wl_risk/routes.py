"""Water-risk record - routes and report files.

    POST /api/modules/wl_risk         analyze payload (a WL file) + rates -> risk score per building (JSON)
    POST /api/modules/wl_risk/files   the same + format = docx | xlsx | both (+ explanation) -> the water-risk record files
    POST /api/modules/wl_risk/explain the same -> "What this means" in plain words (modules/explain.py)
"""
from __future__ import annotations

from flask import Blueprint, jsonify, request

from app.modules import common
from app.services.cost_savings import CostRates

from . import engine

bp = Blueprint("mod_wl_risk", __name__, url_prefix="/api/modules/wl_risk")
MODULE = "wl_risk"
PART_LABEL = {"frequency": "Leak frequency", "severity": "Leak severity", "repeat": "Repeat leakers",
              "response": "Response time", "monitoring": "Monitoring coverage"}


def run(data: dict):
    loaded = common.load(data)
    rates = CostRates.from_settings(data.get("rates") or {})
    return engine.assess(loaded, rates), loaded


@bp.post("")
@common.safe
def assess():
    data = request.get_json(force=True) or {}
    res, _ = run(data)
    if res.get("available"):
        res["incident_log"] = {k: v for k, v in res["incident_log"].items() if k != "rows"} | \
            {"rows": res["incident_log"]["rows"][-200:]}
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
    base = common.base_name(data, loaded, "water_risk_record")
    ex = _explanation(data, res)
    out = []
    if fmt in ("docx", "both"):
        out.append((base + ".docx", build_docx(res, ex)))
    if fmt in ("xlsx", "both"):
        out.append((base + ".xlsx", build_xlsx(res, ex)))
    facts = {"report_type": "water_risk_record", "source_file": loaded.filename,
             "period_start": res["period_start"], "period_end": res["period_end"], **res["portfolio"]}
    from app.routes.ai_report import _risk_bars
    from app.services.interactive_view import ridge_chart
    from app.services.ridge_data import from_loaded
    charts = [_risk_bars(res), ridge_chart(from_loaded(loaded))]
    return jsonify(common.store_files(out, facts, "Water-risk record", charts))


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


def build_docx(res: dict, ex: dict | None = None) -> bytes:
    p, cfg = res["portfolio"], res["settings"]
    doc = common.new_docx("Water-risk record",
                          f"{res.get('customer') or res['source_file']} · {res['period_start']} to {res['period_end']}")
    doc.add_paragraph(
        "This record documents continuous water leak monitoring, the incidents detected and how fast they were "
        "resolved, for property insurers, brokers and risk managers. All figures come from the monitoring data "
        "named in the integrity section.")
    doc.add_heading("1. Summary", level=1)
    doc.add_paragraph(
        f"{p['buildings']} building(s) and {p['sensors']} leak sensors monitored. Portfolio leak-risk score "
        f"{p['score']} / 100 (grade {p['grade']}; lower is better). {p['incidents']} leak incident(s) detected, "
        f"about {p['gallons']:,.0f} gallons released. Leaks open on the last day: {p['open_leaks_now']}. "
        f"Estimated insured loss avoided by early detection: {common.money(p['loss_avoided_est'])} (estimate - see section 6).")
    common.add_table(doc, ["Building", "Sensors", "Coverage", "Incidents", "Longest leak", "Resolved in target",
                           "Repeat leakers", "Score", "Grade"],
                     [[b["building"], b["sensors"], f"{b['coverage_pct']}%", b["incidents"],
                       f"{(b['longest_leak_min'] or 0) / 60:.1f} h", f"{b['resolved_within_target_pct']}%",
                       b["repeat_leakers"], b["score"], b["grade"]] for b in res["buildings"]])
    from app.modules.explain import add_to_doc
    add_to_doc(doc, ex, "What this means", 2)
    doc.add_heading("2. Score breakdown", level=1)
    doc.add_paragraph("Each part runs from 0 (no risk) to 100; the score is their weighted average.")
    common.add_table(doc, ["Building"] + [f"{PART_LABEL[k]} ({w})" for k, w in res["weights"].items()],
                     [[b["building"]] + [b["parts"][k] for k in res["weights"]] for b in res["buildings"]])
    doc.add_heading("3. Monitoring and controls", level=1)
    for b in res["buildings"]:
        doc.add_paragraph(
            f"{b['building']}{(' - ' + b['address']) if b['address'] else ''}: {b['sensors']} sensors in "
            f"{b['groups']} group(s), monitored {b['first_day']} to {b['last_day']} ({b['days']} days); "
            f"{b['coverage_pct']}% of sensor-days reported. Leak frequency "
            f"{b['incidents_per_100_sensors_year']} incidents per 100 sensors a year.", style="List Bullet")
    doc.add_heading("4. Incident history", level=1)
    log = res["incident_log"]
    doc.add_paragraph(f"{log['count']} sensor-day(s) with a leak. The most recent 60 are listed; the Excel record "
                      "holds the complete log.")
    if log["rows"]:
        common.add_table(doc, log["header"], log["rows"][-60:])
    doc.add_heading("5. Repeat leakers", level=1)
    reps = [[b["building"], r["group"], r["sensor"], r["incidents"]] for b in res["buildings"] for r in b["repeat_list"]]
    if reps:
        doc.add_paragraph(f"Sensors with {res['rates']['repeat_incidents']} or more incidents - fixtures to repair or replace.")
        common.add_table(doc, ["Building", "Sensor group", "Sensor", "Incidents"], reps[:80])
    else:
        doc.add_paragraph("No repeat leakers in this period.")
    doc.add_heading("6. Estimated losses avoided", level=1)
    doc.add_paragraph(
        f"Incidents resolved within {cfg['response_target_min']:g} minutes x {cfg['claim_share']:g} (share assumed "
        f"to become a claim without early detection) x {common.money(cfg['avg_claim_cost'])} (average escape-of-water "
        "claim; set [wl_risk] avg_claim_cost to the insurer's own figure). This is an estimate for discussion, not a "
        "claims history; premium decisions stay with the insurer.")
    common.add_table(doc, ["Building", "Claims avoided (est.)", "Loss avoided (est.)", "Water cost of leaks", "Incident cost"],
                     [[b["building"], b["claims_avoided_est"], common.money(b["loss_avoided_est"]),
                       common.money(b["water_cost"]), common.money(b["incident_cost"])] for b in res["buildings"]])
    doc.add_heading("7. Data integrity and method", level=1)
    it = res["integrity"]
    doc.add_paragraph(
        f"Source file: {res['source_file']} ({it['readings']:,} readings). SHA-256 of the source file: "
        f"{it['file_sha256'] or 'n/a'}. SHA-256 of the incident log: {it['incident_log_sha256']}. Generated "
        f"{it['generated_at']} with method {it['method']}. Re-running the same file gives the same hashes, so any "
        "change to the data or the log can be detected.")
    doc.add_paragraph(
        "Score parts: frequency (incidents per 100 sensors a year; 100 at "
        f"{cfg['freq_high']:g}), severity (longest leak; 100 at 24 h), repeat leakers (100 at 10% of sensors), "
        f"response (incident days not resolved within {cfg['response_target_min']:g} min; 100 at 50%), monitoring "
        "(missing coverage, 100 at 20%; 100 with an open leak). Gallons = leak minutes x "
        f"{res['rates']['leak_flow_gpm']:g} gal/min.")
    return common.docx_bytes(doc)


def build_xlsx(res: dict, ex: dict | None = None) -> bytes:
    bcols = ["building", "address", "sensors", "groups", "days", "first_day", "last_day", "coverage_pct", "incidents",
             "incident_days", "leak_minutes", "gallons", "water_cost", "incident_cost", "longest_leak_min",
             "incidents_per_100_sensors_year", "resolved_within_target_pct", "repeat_leakers", "open_leaks_now",
             "score", "grade", "claims_avoided_est", "loss_avoided_est"]
    it = res["integrity"]
    from app.modules.explain import sheet_rows
    return common.xlsx_bytes(([("What this means", ["Part", "Text"], sheet_rows(ex))] if ex else []) + [
        ("Buildings", [c.replace("_", " ").capitalize() for c in bcols], [[b[c] for c in bcols] for b in res["buildings"]]),
        ("Score parts", ["Building"] + [PART_LABEL[k] for k in res["weights"]],
         [[b["building"]] + [b["parts"][k] for k in res["weights"]] for b in res["buildings"]]),
        ("Incident log", res["incident_log"]["header"], res["incident_log"]["rows"]),
        ("Repeat leakers", ["Building", "Sensor group", "Sensor", "Incidents"],
         [[b["building"], r["group"], r["sensor"], r["incidents"]] for b in res["buildings"] for r in b["repeat_list"]]),
        ("Integrity", ["Item", "Value"], [["Source file", res["source_file"]], ["Source SHA-256", it["file_sha256"]],
                                          ["Incident log SHA-256", it["incident_log_sha256"]],
                                          ["Readings", it["readings"]], ["Generated", it["generated_at"]],
                                          ["Method", it["method"]]]),
    ])
