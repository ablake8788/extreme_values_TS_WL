"""Water leak (WL) tabs - the server side.

    GET  /wl?view=history   the WL History page: the TS History page for water leak runs only
                            (saved runs whose value is Leak minutes, Leak incidents ...).
    GET  /wl                the WL Analysis page (the Analysis page in water leak mode, shown
                            inside the WL Analysis tab): upload a water leak incident file, pick the
                            site / sensor group / sensor, set the parameters, run the analysis,
                            results, Generate report & chart, Word / Excel files - all as on the
                            Analysis tab, with the same /api/* routes.
    POST /api/wl/upload     form: file (.xlsx / .xlsm / .csv incident file), step = hour | day | week.
                            The incidents become readings (services/water_leak.py), saved as an
                            upload like any other; the answer is the /api/upload answer + "wl".
"""
import os
import uuid

from flask import Blueprint, jsonify, render_template, request

from app.config import Config
from app.services import water_leak as wl
from app.services.data_loader import DataLoadError

wl_bp = Blueprint("water_leak", __name__)

ALLOWED = (".csv", ".xlsx", ".xlsm")


@wl_bp.get("/wl")
def wl_page():
    view = request.args.get("view", "analysis")
    view = view if view in ("analysis", "history") else "analysis"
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
        return jsonify({"error": "Only .csv, .xlsx, or .xlsm files are supported."}), 400
    step = (request.form.get("step") or wl.DEFAULT_STEP).strip().lower()

    Config.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    token = uuid.uuid4().hex
    src = Config.UPLOAD_DIR / f"{token}_wlsrc{os.path.splitext(name)[1].lower()}"
    dest = Config.UPLOAD_DIR / f"{token}.csv"
    file.save(str(src))
    try:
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
