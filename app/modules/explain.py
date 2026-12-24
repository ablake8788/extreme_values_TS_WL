"""Plain-language explanation of a Diagnostic result ("What this means"), written by OpenAI with the same
key, model and guardrails as the AI report (app/services/report_ai.py), or by built-in wording.

    explain(module, res) -> {"headline", "what_it_means": [...], "measured_vs_estimated": [...],
                             "reliability", "next_steps": [...], "source": "openai" | "built-in",
                             "model", "note", "removed_sentences"}

module: "fdd" | "mv" | "wl_risk" | "diagnostic" (the AI report chapter: fdd / wl_risk / alerts together).
Guardrails: the model sees only the compact facts below; any sentence with a number that is not in the
facts is removed (report_ai.verify); estimates must be called estimates; an unreliable result must be
said to be unreliable. Without an API key, or when OpenAI fails, the built-in wording is used.
"""
from __future__ import annotations

import json

KEYS = ["headline", "what_it_means", "measured_vs_estimated", "reliability", "next_steps"]

SYSTEM_PROMPT = """You explain the results of Titanium Analytics' building diagnostic modules to a
building manager or a customer, in plain, short English (no jargon; explain any statistic you mention).

You receive FACTS (JSON) computed by a deterministic engine. MODULE says what they are:
  fdd       fault diagnosis of HVAC temperature sensors (faults, confidence, yearly cost estimates)
  mv        verified savings: a baseline fitted on the days before a fix date predicts the days after;
            avoided = expected - actual; CV(RMSE) <= 25% meets ASHRAE Guideline 14; the uncertainty is at 90%
  wl_risk   leak-risk score per building (0 best - 100 worst) from water leak sensors
  diagnostic  fdd / wl_risk / alerts together (a chapter of a larger report)

Hard rules:
1. Use only numbers, dates and names that appear in FACTS. Never compute, round differently or invent a number.
2. Say clearly what was MEASURED by the sensors and what was ESTIMATED or projected by the app
   (costs, avoided amounts, loss avoided, expected values are estimates).
3. If the result is not reliable (for mv: meets_g14 false, or significant false, or the fix date was set by
   the app - fix_date_suggested true), say so plainly in the headline: it is then NOT proof of savings.
4. Causes are hypotheses to check, never facts.
5. Be concise: bullets are single sentences.
Return ONLY a JSON object with exactly these keys:
{"headline": "one sentence - the honest bottom line",
 "what_it_means": ["2-4 bullets"],
 "measured_vs_estimated": ["1-3 bullets"],
 "reliability": "one or two sentences: how far the result can be trusted and why",
 "next_steps": ["2-4 bullets: what to do next"]}"""


def _n(v, d=0):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return "-"
    return f"{v:,.{d}f}"


def _usd(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return "$0"
    return f"${v:,.0f}" if abs(v) >= 100 else f"${v:,.2f}"


# ------------------------------------------------------------------ compact facts for the model
def facts_for(module: str, res: dict) -> dict:
    if module == "mv":
        t = res.get("total") or {}
        keep = ("baseline_days", "reporting_days", "weather_adjusted", "baseline_mean_per_day", "adjusted_baseline",
                "actual", "avoided", "avoided_pct", "savings", "savings_per_year", "r2", "cv_rmse_pct", "nmbe_pct",
                "meets_g14", "uncertainty_pct", "significant", "avoided_gallons", "avoided_kwh")
        return {"kind": "water leaks" if res.get("kind") == "wl" else "temperature", "metric": res.get("metric"),
                "fix_date": res.get("fix_date"), "fix_date_suggested": res.get("fix_date_suggested"),
                "fix_date_note": res.get("fix_date_note"), "period_start": str(res.get("period_start", ""))[:10],
                "period_end": str(res.get("period_end", ""))[:10], "total": {k: t.get(k) for k in keep},
                "sensors": len(res.get("sensors") or [])}
    if module == "fdd":
        return {"period_start": str(res.get("period_start", ""))[:10], "period_end": str(res.get("period_end", ""))[:10],
                "totals": res.get("totals"), "rates": res.get("rates"),
                "faults": [{k: f.get(k) for k in ("severity", "title", "category", "sensor", "confidence", "annual_cost",
                                                   "evidence")} | {"first_action": (f.get("actions") or [""])[0]}
                           for f in (res.get("faults") or [])[:10]],
                "sensors": [{"sensor": x.get("label"), "health": x.get("health"), "grade": x.get("grade"),
                             "faults": len(x.get("faults") or [])} for x in (res.get("sensors") or [])[:20]]}
    if module == "wl_risk":
        return {"period_start": res.get("period_start"), "period_end": res.get("period_end"),
                "portfolio": res.get("portfolio"), "settings": res.get("settings"),
                "buildings": [{k: b.get(k) for k in ("building", "sensors", "coverage_pct", "incidents", "leak_minutes",
                                                     "gallons", "longest_leak_min", "resolved_within_target_pct",
                                                     "repeat_leakers", "open_leaks_now", "score", "grade", "parts",
                                                     "loss_avoided_est")} for b in (res.get("buildings") or [])[:8]]}
    if module == "diagnostic":
        out = {"kind": res.get("kind")}
        if res.get("fdd"):
            out["fdd"] = facts_for("fdd", res["fdd"])
        if res.get("wl_risk"):
            out["wl_risk"] = facts_for("wl_risk", res["wl_risk"])
        if res.get("alerts"):
            a = res["alerts"]
            out["alerts"] = {"counts": a.get("counts"), "annual_cost": a.get("annual_cost"),
                             "top": [{k: x.get(k) for k in ("severity", "title", "sensor", "respond_by", "annual_cost")}
                                     for x in (a.get("alerts") or [])[:8]]}
        return out
    return {}


# ------------------------------------------------------------------ built-in wording
def _builtin_mv(f: dict) -> dict:
    t = f.get("total") or {}
    metric = f.get("metric") or "the metric"
    auto = bool(f.get("fix_date_suggested"))
    ok = bool(t.get("meets_g14")) and bool(t.get("significant"))
    avoided = t.get("avoided") or 0
    if auto:
        head = (f"This is a before / after comparison on a date picked by the app ({f.get('fix_date')}), "
                "not proof that a repair saved anything.")
    elif ok and avoided > 0:
        head = (f"The fix on {f.get('fix_date')} is verified: {_n(avoided, 1)} {metric} were avoided "
                f"({_n(t.get('avoided_pct'), 1)}%), worth about {_usd(t.get('savings_per_year'))} a year.")
    elif avoided <= 0:
        head = f"No savings after {f.get('fix_date')}: {metric} did not go down compared with what was expected."
    else:
        head = (f"Some {metric} were avoided after {f.get('fix_date')}, but the result is too uncertain to claim as a "
                "saving.")
    what = [f"Before the date the sensors recorded on average {_n(t.get('baseline_mean_per_day'), 2)} {metric} a day "
            f"over {t.get('baseline_days')} days.",
            f"After the date {_n(t.get('actual'), 1)} {metric} were recorded over {t.get('reporting_days')} days, "
            f"against {_n(t.get('adjusted_baseline'), 1)} expected.",
            f"Avoided = expected minus actual = {_n(avoided, 1)} {metric}, about {_usd(t.get('savings'))} in that period."]
    mve = ["Measured: the daily " + metric + " before and after the date (from the sensors).",
           "Estimated: the expected amount after the date, the avoided amount and the dollar savings (projected from "
           "the days before" + (", adjusted for the weather)." if t.get("weather_adjusted") else ").")]
    if t.get("meets_g14"):
        rel = f"The baseline model is good (CV(RMSE) {_n(t.get('cv_rmse_pct'), 1)}%, limit 25%)"
    else:
        rel = (f"The days before the date do not follow a steady pattern (CV(RMSE) {_n(t.get('cv_rmse_pct'), 1)}%, "
               "limit 25%), so they predict the days after poorly")
    if t.get("uncertainty_pct") is not None:
        rel += f"; the savings could be off by ±{_n(t.get('uncertainty_pct'), 1)}%."
    else:
        rel += "."
    nxt = []
    if auto:
        nxt.append("Enter the date the repair was actually made and verify again.")
    if not t.get("meets_g14") or not t.get("significant"):
        nxt.append("Use longer periods before and after the date (months, not weeks).")
    if f.get("kind") == "water leaks":
        nxt.append("Pick sensors or a building with regular leaks, or use Leak incidents as the value column.")
    nxt.append("Share the Word report only when it says the savings are statistically meaningful.")
    return {"headline": head, "what_it_means": what, "measured_vs_estimated": mve, "reliability": rel, "next_steps": nxt}


def _builtin_fdd(f: dict) -> dict:
    t = f.get("totals") or {}
    faults = f.get("faults") or []
    if not t.get("faults"):
        head = f"No faults found on the {t.get('sensors')} sensor(s) checked - the equipment behaved normally."
    else:
        head = (f"{t.get('faults')} fault(s) found on {t.get('sensors')} sensor(s), {t.get('high')} of them high priority; "
                f"together they cost an estimated {_usd(t.get('annual_cost'))} a year.")
    what = [f"{x['severity']} priority: {x['title']} on {x['sensor']} (confidence {round(100 * (x.get('confidence') or 0))}%)."
            for x in faults[:3]] or ["Every sensor passed all fault rules for the chosen period."]
    what.append(f"Overall health {t.get('health')} out of 100 (grade {t.get('grade')}).")
    mve = ["Measured: the readings and when each fault pattern happened (frozen values, hours too warm or cold, cycling).",
           "Estimated: the yearly cost of each fault (hours affected x equipment kW x energy price x waste share) and "
           "the probable causes."]
    rel = ("Each fault comes from a plain rule on the readings, with a confidence that grows with the evidence; "
           "causes are hypotheses for a technician to check.")
    nxt = [f"{x['title']} ({x['sensor']}): {x.get('first_action', '')}." for x in faults[:3] if x.get("first_action")] \
        or ["Keep monitoring; run the diagnosis again next month."]
    nxt.append("After a repair, use Verified savings with the repair date to prove the result.")
    return {"headline": head, "what_it_means": what, "measured_vs_estimated": mve, "reliability": rel, "next_steps": nxt[:4]}


def _builtin_wl(f: dict) -> dict:
    p = f.get("portfolio") or {}
    b = f.get("buildings") or []
    head = (f"Leak-risk score {p.get('score')} out of 100 (grade {p.get('grade')}; lower is better) for "
            f"{p.get('buildings')} building(s) and {p.get('sensors')} sensors.")
    what = [f"{x['building']}: score {x['score']} (grade {x['grade']}), {x['incidents']} incidents, "
            f"{x['repeat_leakers']} repeat leaker(s), {x['resolved_within_target_pct']}% resolved within the target."
            for x in b[:3]]
    if p.get("open_leaks_now"):
        what.append(f"{p.get('open_leaks_now')} leak(s) were still open on the last day of the data.")
    mve = ["Measured: incidents, leak minutes, the longest leak and sensor coverage (from the leak sensors).",
           "Estimated: gallons released (leak minutes x an assumed flow) and the insured loss avoided "
           f"({_usd(p.get('loss_avoided_est'))}), which depends on the claim cost and claim share in the settings."]
    rel = ("The score is a fixed formula on measured data, so it can be repeated and checked; the loss-avoided figure is "
           "an estimate for discussion, not a claims history.")
    nxt = ["Repair or replace the fixtures of the repeat leakers first.",
           "Send someone to any leak still open.",
           "Share the Water-risk record with the insurer or broker - it carries the data fingerprints (SHA-256)."]
    return {"headline": head, "what_it_means": what, "measured_vs_estimated": mve, "reliability": rel, "next_steps": nxt}


def _builtin_diag(f: dict) -> dict:
    parts = {"headline": [], "what_it_means": [], "measured_vs_estimated": [], "reliability": [], "next_steps": []}
    for key, fn in (("fdd", _builtin_fdd), ("wl_risk", _builtin_wl)):
        if f.get(key):
            r = fn(f[key])
            for k in parts:
                parts[k] += r[k] if isinstance(r[k], list) else [r[k]]
    a = f.get("alerts")
    if a and a.get("counts"):
        c = a["counts"]
        parts["what_it_means"].append(f"Alerts: {c.get('Critical', 0)} critical, {c.get('High', 0)} high, "
                                      f"{c.get('Medium', 0)} medium and {c.get('Low', 0)} low priority.")
        parts["next_steps"].append("Send the alerts as work orders from Diagnostic > Alerts + work orders.")
    return {"headline": " ".join(parts["headline"]) or "No diagnostic findings for this analysis.",
            "what_it_means": parts["what_it_means"][:6], "measured_vs_estimated": parts["measured_vs_estimated"][:4],
            "reliability": " ".join(parts["reliability"]), "next_steps": parts["next_steps"][:5]}


BUILTIN = {"mv": _builtin_mv, "fdd": _builtin_fdd, "wl_risk": _builtin_wl, "diagnostic": _builtin_diag}


# ------------------------------------------------------------------ entry point
def explain(module: str, res: dict, use_ai: bool = True) -> dict:
    facts = facts_for(module, res)
    base = BUILTIN[module](facts)
    from app.ai_settings import load_ai_settings
    s = load_ai_settings()
    if not use_ai or not s.api_key:
        return base | {"source": "built-in", "model": "", "removed_sentences": [],
                       "note": "" if not use_ai else "Plain wording (no OpenAI API key set)."}
    from app.services import report_ai as ra
    try:
        if ra.requests is None:
            raise ra.AIReportError("The 'requests' package is not installed.")
        payload = {"model": s.model, "temperature": 0.2, "response_format": {"type": "json_object"},
                   "messages": [{"role": "system", "content": SYSTEM_PROMPT},
                                {"role": "user", "content": f"MODULE: {module}\nFACTS (JSON):\n" + json.dumps(facts, default=str)}]}
        r = ra.post_openai(payload, s.api_key, min(s.timeout_seconds, 60))
        if r.status_code == 401:
            raise ra.AIReportError("OpenAI rejected the API key.")
        if r.status_code == 429:
            raise ra.AIReportError(ra.openai_429_reason(r)[0])
        if r.status_code >= 400:
            raise ra.AIReportError(f"OpenAI returned HTTP {r.status_code}")
        raw = json.loads(r.json()["choices"][0]["message"]["content"])
        if not isinstance(raw, dict):
            raise ra.AIReportError("unexpected answer")
    except Exception as exc:  # noqa: BLE001 - the built-in wording always works
        msg = str(exc) if isinstance(exc, ra.AIReportError) else exc.__class__.__name__
        return base | {"source": "built-in", "model": "", "removed_sentences": [], "note": f"Plain wording (OpenAI not used: {msg})."}
    content = {k: raw.get(k, "" if k in ("headline", "reliability") else []) for k in KEYS}
    content, removed = ra.verify(content, ra.allowed_numbers(facts, ""))
    for k in KEYS:                                     # empty after the number check -> built-in wording
        if content.get(k) in ("", [], None):
            content[k] = base[k]
    return content | {"source": "openai", "model": s.model, "removed_sentences": removed,
                      "note": f"Written by OpenAI ({s.model}) from the figures above; numbers checked against them."}


# ------------------------------------------------------------------ Word
def add_to_doc(doc, ex: dict | None, heading: str = "What this means", level: int = 1) -> None:
    """The explanation as a section of a python-docx Document (headline, bullets, reliability, next steps)."""
    if not ex:
        return
    doc.add_heading(heading, level=level)
    p = doc.add_paragraph()
    p.add_run(ex.get("headline") or "").bold = True

    def bullets(title, items):
        if not items:
            return
        q = doc.add_paragraph()
        q.add_run(title).bold = True
        for it in items:
            try:
                doc.add_paragraph(str(it), style="List Bullet")
            except KeyError:
                doc.add_paragraph("- " + str(it))

    bullets("What it means", ex.get("what_it_means"))
    bullets("Measured and estimated", ex.get("measured_vs_estimated"))
    if ex.get("reliability"):
        q = doc.add_paragraph()
        q.add_run("How far to trust it: ").bold = True
        q.add_run(ex["reliability"])
    bullets("Next steps", ex.get("next_steps"))
    if ex.get("note"):
        q = doc.add_paragraph()
        r = q.add_run(ex["note"])
        r.italic = True


def sheet_rows(ex: dict | None) -> list:
    if not ex:
        return []
    rows = [["Bottom line", ex.get("headline", "")]]
    rows += [["What it means", x] for x in ex.get("what_it_means") or []]
    rows += [["Measured / estimated", x] for x in ex.get("measured_vs_estimated") or []]
    rows += [["How far to trust it", ex.get("reliability", "")]]
    rows += [["Next step", x] for x in ex.get("next_steps") or []]
    rows += [["Wording", ex.get("note", "")]]
    return rows
