"""Water leak (WL) tabs - the server side.

    GET  /wl?view=utility   the WL Utility page: check a water leak export, download its readings
                            (hour / day / week) or its incident list as Excel or CSV.
    POST /api/wl/inspect    form: file -> checks + one row per sensor + a token for the downloads
    GET  /api/wl/export/<token>?what=readings|incidents&step=day&format=xlsx|csv
    GET  /wl?view=history   the WL History page: the TS History page for water leak runs only
                            (saved runs whose value is Leak minutes, Leak incidents ...).
    GET  /wl                the WL Analysis page (the Analysis page in water leak mode, shown
                            inside the WL Analysis tab): upload a water leak incident file, pick the
                            site / sensor group / sensor, set the parameters, run the analysis,
                            results, Generate report & chart, Word / Excel files - all as on the
                            Analysis tab, with the same /api/* routes.
    POST /api/wl/upload     form: file (.xlsx / .xlsm / .csv / .json incident file), step = hour | day | week.
                            The incidents become readings (services/water_leak.py), saved as an
                            upload like any other; the answer is the /api/upload answer + "wl".
"""
import os
import uuid

import io
import re
from pathlib import Path

from flask import Blueprint, jsonify, render_template, request, send_file

from app.config import Config
from app.services import json_upload
from app.services import water_leak as wl
from app.services.data_loader import DataLoadError

wl_bp = Blueprint("water_leak", __name__)

ALLOWED = (".csv", ".xlsx", ".xlsm", ".json")


@wl_bp.get("/wl")
def wl_page():
    view = request.args.get("view", "analysis")
    view = view if view in ("analysis", "history", "utility") else "analysis"
    return render_template("index.html", defaults=Config, wl=True, wl_view=view,
                           wl_steps=list(wl.STEPS), wl_step=wl.DEFAULT_STEP)


@wl_bp.post("/api/wl/upload")
def wl_upload():
    from app.routes.api import upload_payload

    file = request.files.get("file")
    if not file or not file.filename:
        return jsonify({"error": "No file selected."}), 400
    name = file.filename
    if not name.lower().endswith(ALLOWED):
        return jsonify({"error": "Only .csv, .xlsx, .xlsm, or .json files are supported."}), 400
    step = (request.form.get("step") or wl.DEFAULT_STEP).strip().lower()

    Config.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    token = uuid.uuid4().hex
    src = Config.UPLOAD_DIR / f"{token}_wlsrc{os.path.splitext(name)[1].lower()}"
    dest = Config.UPLOAD_DIR / f"{token}.csv"
    try:
        if json_upload.is_json(name):
            src = json_upload.save_upload(file, "wl")           # the incidents as CSV
        else:
            file.save(str(src))
        info = wl.convert_file(src, dest, step)
    except DataLoadError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:   # an unexpected layout: say so instead of a server error page
        return jsonify({"error": f"Could not read the water leak file: {exc}"}), 400
    finally:
        try:
            os.remove(src)
        except OSError:
            pass
    payload, status = upload_payload(dest, name)
    if status == 200:
        payload["wl"] = info
    return jsonify(payload), status


def _keep_source(file) -> tuple[str, Path] | tuple[None, str]:
    name = file.filename if file else ""
    if not name:
        return None, "No file selected."
    if not name.lower().endswith(ALLOWED):
        return None, "Only .csv, .xlsx, .xlsm, or .json files are supported."
    Config.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    token = uuid.uuid4().hex
    if json_upload.is_json(name):
        path = Config.UPLOAD_DIR / f"wlsrc_{token}.csv"
        try:
            os.replace(json_upload.save_upload(file, "wl"), path)
        except DataLoadError as exc:
            return None, str(exc)
    else:
        path = Config.UPLOAD_DIR / f"wlsrc_{token}{os.path.splitext(name)[1].lower()}"
        file.save(str(path))
    (Config.UPLOAD_DIR / f"wlsrc_{token}.name").write_text(name, encoding="utf-8")
    return token, path


def _source(token: str) -> tuple[Path | None, str]:
    if not re.fullmatch(r"[0-9a-f]{32}", token or ""):
        return None, ""
    for ext in ALLOWED:
        p = Config.UPLOAD_DIR / f"wlsrc_{token}{ext}"
        if p.exists():
            n = Config.UPLOAD_DIR / f"wlsrc_{token}.name"
            return p, (n.read_text(encoding="utf-8") if n.exists() else p.name)
    return None, ""


@wl_bp.post("/api/wl/inspect")
def wl_inspect():
    token, path = _keep_source(request.files.get("file"))
    if token is None:
        return jsonify({"error": path}), 400
    try:
        res = wl.inspect_file(path)
    except DataLoadError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"error": f"Could not read the water leak file: {exc}"}), 400
    res["token"] = token
    res["filename"] = request.files["file"].filename
    res["steps"] = list(wl.STEPS)
    return jsonify(res)


@wl_bp.get("/api/wl/export/<token>")
def wl_export(token):
    path, name = _source(token)
    if not path:
        return jsonify({"error": "Unknown or expired file. Check the file again."}), 404
    what = request.args.get("what", "readings")
    fmt = request.args.get("format", "xlsx")
    step = request.args.get("step", wl.DEFAULT_STEP)
    if what not in ("readings", "incidents") or fmt not in ("xlsx", "csv"):
        return jsonify({"error": "what = readings | incidents, format = xlsx | csv"}), 400
    try:
        if what == "readings":
            inc, _ = wl.read_incidents(path)
            df = wl.to_readings(inc, step)
            tag = f"readings_{step}"
        else:
            df = wl.incidents_table(path)
            tag = "incidents"
    except DataLoadError as exc:
        return jsonify({"error": str(exc)}), 400
    base = re.sub(r"[^A-Za-z0-9 _.-]+", "", Path(name).stem).strip().replace(" ", "_") or "water_leaks"
    out = io.BytesIO()
    if fmt == "csv":
        out.write(df.to_csv(index=False, date_format="%Y-%m-%d %H:%M:%S").encode("utf-8-sig"))
        mime = "text/csv"
    else:
        out.write(_xlsx(df, "Readings" if what == "readings" else "Incidents"))
        mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    out.seek(0)
    return send_file(out, mimetype=mime, as_attachment=True, download_name=f"{base}_{tag}.{fmt}")


def _xlsx(df, sheet: str) -> bytes:
    """A plain workbook, written row by row (openpyxl write-only: ~100,000 rows in seconds)."""
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.styles import Font, PatternFill

    wb = Workbook(write_only=True)
    ws = wb.create_sheet(sheet)
    ws.freeze_panes = "A2"
    for i, c in enumerate(df.columns, 1):
        ws.column_dimensions[chr(64 + i) if i <= 26 else "A"].width = max(12, min(40, len(str(c)) + 4))
    head = []
    for c in df.columns:
        cell = WriteOnlyCell(ws, value=str(c))
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1F3B57")
        head.append(cell)
    ws.append(head)
    dt_cols = [i for i, c in enumerate(df.columns) if str(df[c].dtype).startswith("datetime")]
    for row in df.itertuples(index=False, name=None):
        row = list(row)
        for i in dt_cols:
            v = row[i]
            row[i] = None if v is None or v != v else v.to_pydatetime() if hasattr(v, "to_pydatetime") else v
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


@wl_bp.post("/api/wl/use_converted")
def wl_use_converted():
    """WL Utility's "Open in WL Analysis": the converted incident file (converter result token)
    becomes readings exactly like an upload on WL Analysis (same answer as /api/wl/upload)."""
    from app.routes import converter as conv
    from app.routes.api import upload_payload

    data = request.get_json(force=True) or {}
    src = conv._path(str(data.get("token") or ""))
    if not src:
        return jsonify({"error": "The converted file is no longer here - convert it again."}), 404
    step = (data.get("step") or wl.DEFAULT_STEP).strip().lower()
    token = uuid.uuid4().hex
    dest = Config.UPLOAD_DIR / f"{token}.csv"
    try:
        info = wl.convert_file(src, dest, step)
    except DataLoadError as exc:
        return jsonify({"error": str(exc)}), 400
    name = str(data.get("filename") or "converted.xlsx")
    payload, status = upload_payload(dest, name)
    if status == 200:
        payload["wl"] = info
    return jsonify(payload), status
