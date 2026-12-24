"""Add-on modules: separate packages that plug into the app, each with an on/off switch.

    fdd       Fault diagnosis         probable cause, confidence, fix and cost of each HVAC fault (TS)
    mv        Verified savings (M&V)  before / after a fix, weather-adjusted, with ASHRAE Guideline 14 statistics
    alerts    Alerts + work orders    alert list from the analysis; email, Teams / webhook, work-order files
    wl_risk   Water-risk record       insurer-grade leak-risk score and auditable record per building (WL)

Switches: config.ini / config.local.ini [modules]  fdd = true, mv = true, alerts = true, wl_risk = true.
A module that is switched off has no routes and no panel. Each module only reads the uploaded file
and the [costs] rates, so a problem in one module never stops the core TS / WL analysis: every
module route answers {"error": ...} instead of failing the page.

    GET /api/modules      -> {"modules": [{"key", "title", "kinds": ["ts"|"wl"], "description"}]}
"""
from __future__ import annotations

import configparser

from flask import Blueprint, jsonify

MODULES = {
    # key: (title, kinds it works on, one-line description)
    "fdd": ("Fault diagnosis", ("ts",),
            "Probable cause, confidence, recommended fix and yearly cost of each fault, per sensor."),
    "mv": ("Verified savings", ("ts", "wl"),
           "Before / after a fix date: weather-adjusted baseline, verified savings and their uncertainty."),
    "alerts": ("Alerts + work orders", ("ts", "wl"),
               "Alert list with severity and cost; email, Teams / webhook and work-order files for your maintenance system."),
    "wl_risk": ("Water-risk record", ("wl",),
                "Leak-risk score per building and an auditable water-risk record for insurers and brokers."),
}

modules_bp = Blueprint("modules", __name__, url_prefix="/api/modules")


def _ini() -> configparser.ConfigParser:
    """config.ini + config.local.ini, read the same way as every other setting of the app (next to the .exe
    when frozen; never the private file during tests)."""
    try:
        from app.server_settings import _read_ini
        return _read_ini()
    except Exception:  # noqa: BLE001 - defaults
        return configparser.ConfigParser()


def setting(section: str, key: str, default=None):
    """One value from config.ini / config.local.ini (comments after ';' removed), or default."""
    ini = _ini()
    if ini.has_option(section, key):
        raw = ini.get(section, key).split(";")[0].strip()
        if raw != "":
            return raw
    return default


def number(section: str, key: str, default: float) -> float:
    try:
        return float(setting(section, key, default))
    except (TypeError, ValueError):
        return float(default)


def enabled(key: str) -> bool:
    raw = str(setting("modules", key, "true")).strip().lower()
    return raw in ("1", "true", "yes", "on")


def active() -> list[str]:
    return [k for k in MODULES if enabled(k)]


@modules_bp.get("")
def list_modules():
    return jsonify({"modules": [{"key": k, "title": MODULES[k][0], "kinds": list(MODULES[k][1]),
                                 "description": MODULES[k][2]} for k in active()]})


def register_modules(app) -> list[str]:
    """Register the list route and the blueprint of every module that is switched on."""
    app.register_blueprint(modules_bp)
    on = []
    for key in active():
        try:
            if key == "fdd":
                from .fdd.routes import bp
            elif key == "mv":
                from .mv.routes import bp
            elif key == "alerts":
                from .alerts.routes import bp
            elif key == "wl_risk":
                from .wl_risk.routes import bp
            else:
                continue
            app.register_blueprint(bp)
            on.append(key)
        except Exception as exc:  # noqa: BLE001 - a broken module must not stop the app
            app.logger.warning("Module %s not loaded: %s", key, exc)
    return on
