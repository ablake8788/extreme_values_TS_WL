"""Cost and savings - the server side (the "Cost and savings" panel under the results).

    POST /api/costs          the analysis payload (token, value_column, filters, dates, parameters)
                             + "rates": {leak_flow_gpm, water_price_per_kgal, incident_cost, ...}
                             -> the cost analysis as JSON (services/cost_savings.py):
                                water leak runs (value Leak minutes ...) from the readings file,
                                time series runs from the analysis results
    POST /api/costs/files    the same + format = docx | xlsx | both -> Word / Excel files, opened,
                             saved or downloaded through /api/ai-report/open|file|copy/<token>
    GET  /api/costs/rates    the rates from config.ini [costs] (defaults when not set)
"""
from __future__ import annotations

from dataclasses import asdict
from pathlib import Path

import pandas as pd
from flask import Blueprint, jsonify, request

from app.services import cost_savings as cs
from app.services.data_loader import DataLoadError

costs_bp = Blueprint("costs", __name__, url_prefix="/api/costs")


def _compute(data: dict) -> tuple[dict, str]:
    """(analysis, source file name)"""
    from app.routes import api
    rates = cs.CostRates.from_settings(data.get("rates") or {})
    value_column = str(data.get("value_column") or "")
    path = api._resolve_path(data.get("token", ""))
    if not path:
        raise DataLoadError("Unknown or expired upload. Please upload the file again.")
    filename = api._original_name(data, Path(str(path)).name)
    if cs.kind_of(value_column) == "wl":
        from app.services.data_loader import _filter_mask, read_table
        df = read_table(str(path))
        m = _filter_mask(df, data.get("filters") or None)
        if m is not None:
            df = df[m]
        ts = pd.to_datetime(df.get("DateTime"), errors="coerce")
        if data.get("date_from"):
            df = df[ts >= pd.Timestamp(data["date_from"])]
            ts = pd.to_datetime(df["DateTime"], errors="coerce")
        if data.get("date_to"):
            df = df[ts < pd.Timestamp(data["date_to"]) + pd.Timedelta(days=1)]
        res = cs.water_leak_costs(df, rates)
    else:
        from app.services.report_generator import series_blocks
        timestamps, values, ext, chg, w, _ = api._load_series_and_params(data)
        result = api.run_analysis(timestamps, values, ext, chg, w, gap_times=api._gap_times())
        res = cs.ts_costs(result.table, value_column, rates, series_blocks(result.table) or None)
    res["source_file"] = filename
    res["filters"] = {k: v for k, v in (data.get("filters") or {}).items() if v not in (None, "", "__all__", "All")}
    return res, filename


@costs_bp.get("/rates")
def rates():
    return jsonify(asdict(cs.CostRates.from_settings()))


@costs_bp.post("")
def costs():
    data = request.get_json(force=True) or {}
    try:
        res, _ = _compute(data)
    except (DataLoadError, ValueError, KeyError, TypeError) as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(res)


@costs_bp.post("/files")
def cost_files():
    from app.ai_settings import load_ai_settings
    from app.routes import ai_report as ar
    from app.services.cost_report import build_docx, build_xlsx

    data = request.get_json(force=True) or {}
    fmt = str(data.get("format") or "both").strip().lower()
    if fmt not in ("docx", "xlsx", "both"):
        return jsonify({"error": "format must be docx, xlsx or both."}), 400
    try:
        res, filename = _compute(data)
    except (DataLoadError, ValueError, KeyError, TypeError) as exc:
        return jsonify({"error": str(exc)}), 400
    location = str(data.get("location") or "").strip()[:120]
    base = f"{ar.file_base(data.get('file_base') or filename)}_costs_{ar.period_tag(res['period_start'], res['period_end'])}"
    try:
        files = []
        if fmt in ("docx", "both"):
            files.append((base + ".docx", build_docx(res, location)))
        if fmt in ("xlsx", "both"):
            files.append((base + ".xlsx", build_xlsx(res, location)))
    except Exception as exc:
        return jsonify({"error": f"Could not build the cost report: {exc}"}), 500
    s = load_ai_settings()
    facts = {"period_start": res["period_start"], "period_end": res["period_end"], "location": location,
             "report_type": "costs", "value_column": data.get("value_column"), "source_file": filename,
             **{f"cost_{k}": v for k, v in res["totals"].items()}}
    text = {"content": None, "source": "built-in", "model": "", "removed_sentences": [], "note": "Cost and savings report"}
    reports = []
    for name, blob in files:
        saved = ar._save_copy(s.output_folder, name, blob) if ar._mode() == "local" else ""
        token = ar._store(blob, name)
        ar._keep_snapshot(token, facts, text, location, "", "all")
        reports.append({"token": token, "filename": name, "size": len(blob), "saved_to": saved,
                        "kind": Path(name).suffix.lstrip(".")})
    from app.services import interactive_view as iv      # the interactive view of the Word report
    iv.attach_reports(reports, [iv.ridge_from_payload(data)])
    return jsonify({"reports": reports, "base_name": base, "can_open": ar._can_open(),
                    "folder": str(s.output_folder) if (ar._mode() == "local" and s.output_folder) else ""})
