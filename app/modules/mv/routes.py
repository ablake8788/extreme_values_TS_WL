"""Verified savings (M&V) - routes and report file.

    POST /api/modules/mv         analyze payload + fix_date (blank: suggested) + mv_from / mv_to (the panel's
                                 Date from / Date to; blank: the analysis period) + rates -> savings JSON
    POST /api/modules/mv/files   the same + format = docx | xlsx | both (+ explanation) -> the savings verification report
    POST /api/modules/mv/explain the same -> "What this means" in plain words (modules/explain.py)
"""
from __future__ import annotations

from flask import Blueprint, jsonify, request

from app.modules import common
from app.services.cost_savings import CostRates

from . import engine

bp = Blueprint("mod_mv", __name__, url_prefix="/api/modules/mv")
MODULE = "mv"


def run(data: dict):
    data = dict(data)
    for key, target in (("mv_from", "date_from"), ("mv_to", "date_to")):
        if str(data.get(key) or "").strip():
            data[target] = str(data[key]).strip()[:10]
    loaded = common.load(data)
    rates = CostRates.from_settings(data.get("rates") or {})
    return engine.verify(loaded, str(data.get("fix_date") or "").strip() or None, rates), loaded


@bp.post("")
@common.safe
def verify():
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
    base = common.base_name(data, loaded, "verified_savings")
    ex = _explanation(data, res)
    out = []
    if fmt in ("docx", "both"):
        out.append((base + ".docx", build_docx(res, loaded, ex)))
    if fmt in ("xlsx", "both"):
        out.append((base + ".xlsx", build_xlsx(res, ex)))
    t = res["total"]
    facts = {"report_type": "verified_savings", "source_file": loaded.filename, "fix_date": res["fix_date"],
             "period_start": loaded.period_start, "period_end": loaded.period_end,
             "savings": t.get("savings"), "savings_per_year": t.get("savings_per_year")}
    charts = []
    s = res.get("series")
    if s:                       # actual vs adjusted baseline, the fix date and the avoided area
        charts.append({"type": "line", "spec": {
            "title": f"{res['metric']} per day - actual and baseline", "x": s["dates"], "unit": "",
            "subtitle": "Before the fix date: the baseline fitted on those days; after it: what was expected without the fix",
            "series": [{"name": "Actual", "color": "#1f4e79", "values": s["actual"]},
                       {"name": "Baseline (adjusted after the fix)", "color": "#d9822b", "values": s["baseline"], "dash": True}],
            "marker": {"index": s["fix_index"], "label": f"fix {res['fix_date']}"}, "fill_between": [0, 1]}})
    from app.services.interactive_view import ridge_chart
    from app.services.ridge_data import from_loaded
    charts.append(ridge_chart(from_loaded(loaded)))
    return jsonify(common.store_files(out, facts, "Verified savings report", charts))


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


def _chart_png(res: dict) -> bytes | None:
    s = res.get("series")
    if not s:
        return None
    import io
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import pandas as pd
    x = pd.to_datetime(s["dates"])
    fig, ax = plt.subplots(figsize=(7.5, 3.0), dpi=150)
    ax.plot(x, s["actual"], color="#1f4e79", lw=1.2, label="Actual")
    ax.plot(x, s["baseline"], color="#d9822b", lw=1.2, ls="--", label="Baseline (adjusted after the fix)")
    k = s["fix_index"]
    if 0 < k < len(x):
        ax.axvline(x[k], color="#555", lw=1)
        ax.fill_between(x[k:], s["actual"][k:], s["baseline"][k:], color="#2e8b57", alpha=0.18, label="Avoided")
    ax.set_ylabel(res["metric"] + " / day", fontsize=8)
    ax.tick_params(labelsize=7)
    ax.legend(fontsize=7, frameon=False, loc="upper right")
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    fig.tight_layout()
    b = io.BytesIO()
    fig.savefig(b, format="png")
    plt.close(fig)
    return b.getvalue()


def build_docx(res: dict, loaded, ex: dict | None = None) -> bytes:
    from docx.shared import Inches
    import io
    t = res["total"]
    wl = res["kind"] == "wl"
    doc = common.new_docx("Verified savings report",
                          f"{loaded.customer or loaded.filename} · fix date {res['fix_date']}"
                          + (" (suggested)" if res["fix_date_suggested"] else ""))
    doc.add_heading("Result", level=1)
    sign = "avoided" if (t["avoided"] or 0) >= 0 else "more than expected"
    amount = abs(t["avoided"] or 0)
    doc.add_paragraph(
        f"Over {t['reporting_days']} days after the fix, {amount:,.1f} {res['metric']} were {sign} "
        f"({t['avoided_pct']}% of the adjusted baseline), worth {common.money(t['savings'])} - about "
        f"{common.money(t['savings_per_year'])} a year at this rate.")
    verdict = ("The baseline model meets ASHRAE Guideline 14 (CV(RMSE) 25% or less for daily data)"
               if t["meets_g14"] else "The baseline model does NOT meet ASHRAE Guideline 14 (CV(RMSE) above 25%); "
               "treat the result as indicative")
    unc = (f"; savings uncertainty ±{t['uncertainty_pct']}% at 90% confidence"
           + (" - the savings are statistically meaningful." if t["significant"] else " - too uncertain to claim.")) \
        if t.get("uncertainty_pct") is not None else "."
    doc.add_paragraph(verdict + unc)
    from app.modules.explain import add_to_doc
    add_to_doc(doc, ex)
    png = _chart_png(res)
    if png:
        doc.add_picture(io.BytesIO(png), width=Inches(6.5))
    doc.add_heading("Figures", level=1)
    rows = [["Baseline days (before the fix)", t["baseline_days"]], ["Reporting days (after the fix)", t["reporting_days"]],
            ["Weather-adjusted", "yes (degree days)" if t["weather_adjusted"] else "no"],
            ["Adjusted baseline", t["adjusted_baseline"]], ["Actual", t["actual"]], ["Avoided", t["avoided"]],
            ["R²", t["r2"]], ["CV(RMSE) %", t["cv_rmse_pct"]], ["NMBE %", t["nmbe_pct"]],
            ["Savings in the reporting period", common.money(t["savings"])],
            ["Savings a year (at this rate)", common.money(t["savings_per_year"])]]
    if wl and t.get("avoided_gallons") is not None:
        rows.append(["Water avoided (gallons)", f"{t['avoided_gallons']:,.0f}"])
    if not wl and t.get("avoided_kwh") is not None:
        rows.append(["Energy avoided (kWh)", f"{t['avoided_kwh']:,.0f}"])
    common.add_table(doc, ["Item", "Value"], rows, [3.2, 2.5])
    doc.add_heading("Per sensor", level=1)
    common.add_table(doc, ["Sensor", "Avoided", "Avoided %", "Savings", "Per year", "CV(RMSE) %", "Note"],
                     [[x["label"], x.get("avoided"), x.get("avoided_pct"), common.money(x.get("savings") or 0),
                       common.money(x.get("savings_per_year") or 0), x.get("cv_rmse_pct"), x.get("reason") or ""]
                      for x in res["sensors"]])
    doc.add_heading("Method", level=1)
    doc.add_paragraph(res["method"] + f" Metric: {res['metric']} per day."
                      + ("" if wl else f" Comfort band {res['comfort']['low_f']:g}-{res['comfort']['high_f']:g}°F (±1°F)."))
    doc.add_paragraph(f"Model: {t['model']}. Source file: {res['source_file']}.")
    return common.docx_bytes(doc)


def build_xlsx(res: dict, ex: dict | None = None) -> bytes:
    s = res.get("series") or {"dates": [], "actual": [], "baseline": [], "fix_index": 0}
    daily = [[d, "baseline" if i < s["fix_index"] else "reporting", a, b, (b - a) if (i >= s["fix_index"] and a is not None and b is not None) else None]
             for i, (d, a, b) in enumerate(zip(s["dates"], s["actual"], s["baseline"]))]
    t = res["total"]
    summary = [[k, json_v] for k, json_v in [("Fix date", res["fix_date"]), ("Metric", res["metric"]),
                                             ("Baseline days", t.get("baseline_days")), ("Reporting days", t.get("reporting_days")),
                                             ("Avoided", t.get("avoided")), ("Avoided %", t.get("avoided_pct")),
                                             ("Savings $", t.get("savings")), ("Savings $ / year", t.get("savings_per_year")),
                                             ("R2", t.get("r2")), ("CV(RMSE) %", t.get("cv_rmse_pct")),
                                             ("NMBE %", t.get("nmbe_pct")), ("Uncertainty % (90%)", t.get("uncertainty_pct")),
                                             ("Meets ASHRAE G14", "yes" if t.get("meets_g14") else "no")]]
    sensors = [[x["label"], x.get("avoided"), x.get("avoided_pct"), x.get("savings"), x.get("savings_per_year"),
                x.get("cv_rmse_pct"), x.get("reason") or ""] for x in res["sensors"]]
    from app.modules.explain import sheet_rows
    return common.xlsx_bytes(([("What this means", ["Part", "Text"], sheet_rows(ex))] if ex else []) + [
        ("Summary", ["Item", "Value"], summary),
        ("Daily", ["Date", "Period", "Actual", "Baseline / adjusted", "Avoided"], daily),
        ("Per sensor", ["Sensor", "Avoided", "Avoided %", "Savings $", "Per year $", "CV(RMSE) %", "Note"], sensors),
    ])
