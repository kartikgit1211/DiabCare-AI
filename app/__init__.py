"""Flask application factory and core request lifecycle hooks."""

import os
from datetime import UTC, datetime

from flask import Flask, flash, redirect, render_template, request, session, url_for
from flask_babel import gettext as _
from flask_login import current_user, logout_user

from app.extensions import babel, cache, csrf, db, limiter, login_manager, migrate
from config import CONFIG_MAP, ProductionConfig


def _select_locale() -> str:
    """Resolve UI locale from query param, session, or browser header."""
    supported = ("en", "hi", "mr")
    lang = session.get("lang")
    if lang in supported:
        return lang
    return request.accept_languages.best_match(supported) or "en"


def create_app(config_name: str | None = None) -> Flask:
    """Build and configure the Flask application instance."""
    resolved_env = config_name or os.environ.get("FLASK_ENV", "development")
    config_cls = CONFIG_MAP.get(resolved_env, CONFIG_MAP["development"])
    if config_cls is ProductionConfig:
        ProductionConfig.validate()

    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(config_cls)
    os.makedirs(app.instance_path, exist_ok=True)

    # Bind extensions
    db.init_app(app)
    migrate.init_app(app, db)
    login_manager.init_app(app)
    csrf.init_app(app)
    limiter.init_app(app)
    cache.init_app(app)
    babel.init_app(app, locale_selector=_select_locale)

    login_manager.login_view = "auth.login"
    login_manager.login_message = _("Please sign in to access this page.")
    login_manager.login_message_category = "warning"

    from app.models import User

    @login_manager.user_loader
    def load_user(user_id: str) -> User | None:
        try:
            return db.session.get(User, int(user_id))
        except (TypeError, ValueError):
            return None

    @app.before_request
    def enforce_idle_timeout():
        """Expire authenticated sessions after configured inactivity duration."""
        if not current_user.is_authenticated:
            return None

        session.permanent = True
        now_ts = datetime.now(UTC).timestamp()
        last_activity = session.get("last_activity_ts")
        timeout_seconds = app.config["PERMANENT_SESSION_LIFETIME"].total_seconds()

        if last_activity is not None and (now_ts - float(last_activity)) > timeout_seconds:
            logout_user()
            session.clear()
            flash(
                _("Your session timed out due to inactivity. Please sign in again."),
                "warning",
            )
            return redirect(url_for("auth.login"))

        session["last_activity_ts"] = now_ts
        return None

    @app.context_processor
    def inject_globals():
        return {
            "app_name": "DiabCare AI",
            "academic_disclaimer": _(
                "Academic engineering demonstration only. Screening-support tool — NOT a medical device, NOT clinically validated, and does NOT diagnose."
            ),
            "current_year": datetime.now(UTC).year,
        }

    # Register blueprints
    from app.admin import admin_bp
    from app.api import api_bp
    from app.auth import auth_bp
    from app.doctor import doctor_bp
    from app.patient import patient_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(patient_bp)
    app.register_blueprint(doctor_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(api_bp)

    @app.route("/")
    def landing():
        return render_template("landing.html")

    @app.errorhandler(403)
    def forbidden(_error):
        return render_template("errors/403.html"), 403

    @app.errorhandler(404)
    def not_found(_error):
        return render_template("errors/404.html"), 404

    @app.errorhandler(429)
    def too_many_requests(_error):
        return render_template("errors/429.html"), 429

    @app.errorhandler(500)
    def internal_error(_error):
        db.session.rollback()
        return render_template("errors/500.html"), 500

    return app
