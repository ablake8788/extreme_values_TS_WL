import math
import sys
from pathlib import Path
from flask import Flask
from flask.json.provider import DefaultJSONProvider
from .config import Config
from .routes.web import web_bp
from .routes.api import api_bp


def _resource_root() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / "app"
    return Path(__file__).resolve().parent


def _no_nan(obj):
    """NaN / Infinity -> None (JSON null; the page shows NA): they are not valid JSON and the
    browser refuses the whole answer ("Unexpected token 'N' ... is not valid JSON"), e.g. Max |Z|
    of a series that never changes (WL Open leaks = all 0)."""
    if isinstance(obj, float):
        return None if (math.isnan(obj) or math.isinf(obj)) else obj
    if isinstance(obj, dict):
        return {k: _no_nan(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_no_nan(v) for v in obj]
    try:                                             # numpy / pandas numbers
        import numpy as np
        if isinstance(obj, np.floating):
            f = float(obj)
            return None if (math.isnan(f) or math.isinf(f)) else f
        if isinstance(obj, np.integer):
            return int(obj)
        if isinstance(obj, np.ndarray):
            return _no_nan(obj.tolist())
    except ImportError:
        pass
    return obj


class SafeJSONProvider(DefaultJSONProvider):
    """Every JSON answer is valid JSON: NaN / Infinity become null (checked only when present)."""

    def dumps(self, obj, **kwargs):
        try:
            return super().dumps(obj, allow_nan=False, **kwargs)
        except ValueError:
            return super().dumps(_no_nan(obj), allow_nan=False, **kwargs)


def create_app(config_class=Config):
    root = _resource_root()
    app = Flask(
        __name__,
        template_folder=str(root / "templates"),
        static_folder=str(root / "static"),
    )
    app.json = SafeJSONProvider(app)

    @app.context_processor
    def _asset_links():
        """asset('js/app.js') -> /static/js/app.js?v=<file time>: a changed script or style is loaded again
        by the browser instead of an old cached copy (after an update, a restart is enough - no Ctrl+F5)."""
        from flask import url_for

        def asset(filename: str) -> str:
            try:
                v = int((Path(app.static_folder) / filename).stat().st_mtime)
            except OSError:
                v = 0
            return url_for("static", filename=filename, v=v)
        return {"asset": asset}
    app.config.from_object(config_class)
    Config.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    app.register_blueprint(web_bp)
    app.register_blueprint(api_bp)
    from .routes.ai_report import ai_report_bp  # AI results reports
    app.register_blueprint(ai_report_bp)
    from .routes.source import source_bp  # Live system: ScyllaDB metadata + InfluxDB readings
    app.register_blueprint(source_bp)
    from .routes.history import history_bp  # Save to history (report history database)
    app.register_blueprint(history_bp)
    from .routes.email import email_bp  # email generated files to the [email] recipients
    app.register_blueprint(email_bp)
    from .routes.converter import converter_bp  # Utility tab: convert files to a template layout
    app.register_blueprint(converter_bp)
    from .routes.water_leak import wl_bp  # WL tabs: water leak incident files
    app.register_blueprint(wl_bp)
    from .routes.costs import costs_bp  # Cost and savings panel (TS and WL)
    app.register_blueprint(costs_bp)
    from .routes.summary import summary_bp  # Analytics TS & WL Summary tab (report generator + saved summaries)
    app.register_blueprint(summary_bp)
    from .routes.security_admin import security_admin_bp  # Security tab: users and roles in the database
    app.register_blueprint(security_admin_bp)
    from .routes.account import account_bp  # My account: the user menu (own name, email, password)
    app.register_blueprint(account_bp)
    from .modules import register_modules  # add-on modules ([modules] in config.ini): FDD, M&V, alerts, water risk
    register_modules(app)
    from .services.activity_log import init_activity  # who did what: ta.ActivityLog + logs/activity_*.log
    init_activity(app)                                   # before the sign-in check, so refused requests are logged too
    from .security import init_security  # web login (server mode only)
    init_security(app)
    return app
