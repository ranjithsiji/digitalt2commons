import logging
import os

import click
from cachelib import FileSystemCache
from flask import Flask, render_template
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix


def create_app(config_name=None, instance_path=None):
    from config import config

    app = Flask(__name__, instance_relative_config=True, instance_path=instance_path)
    config_name = config_name or os.environ.get("FLASK_ENV") or "default"
    app.config.from_object(config.get(config_name, config["default"]))
    os.makedirs(app.instance_path, exist_ok=True)

    if app.config["SECRET_KEY"] == "dev-key-change-me" and not (app.debug or app.testing):
        app.logger.warning("FLASK_SECRET_KEY is not set; sessions are insecure.")
    logging.basicConfig(level=logging.DEBUG if app.debug else logging.INFO)

    # Toolforge serves the app behind a reverse proxy that terminates https:
    # trust its X-Forwarded-Proto/Host so url_for() and redirects use https.
    app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1)

    # Server-side sessions: the cookie only holds a random session id.
    app.config.setdefault("SESSION_CACHELIB", None)
    if app.config["SESSION_CACHELIB"] is None:
        app.config["SESSION_CACHELIB"] = FileSystemCache(
            os.path.join(app.instance_path, "sessions"), threshold=2000, mode=0o600)

    from app.extensions import db, dimu, server_session
    server_session.init_app(app)
    dimu.init_app(app)
    db.init_app(app)

    from app import models  # noqa: F401  (registers the tables)
    with app.app_context():
        db.create_all()

    from app import auth, settings
    app.before_request(auth.check_csrf)
    app.jinja_env.globals.update(csrf_field=auth.csrf_field, csrf_token=auth.csrf_token)

    @app.context_processor
    def inject_globals():
        return {"current_user": auth.current_user(),
                "announcement": settings.get("announcement"),
                "announcement_level": settings.get("announcement_level"),
                "app_version": app.config.get("VERSION"),
                "commons_logo": app.config.get("COMMONS_LOGO_URL")}

    @app.template_filter("dt")
    def format_datetime(value, fmt="%Y-%m-%d %H:%M"):
        return value.strftime(fmt) if value else ""

    @app.errorhandler(HTTPException)
    def http_error(exc):
        return render_template("error.html", error=exc), exc.code

    from app.admin import bp as admin_bp
    from app.dashboard import bp as dashboard_bp
    from app.main import bp as main_bp
    app.register_blueprint(main_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(admin_bp)

    _register_commands(app)
    return app


def _register_commands(app):
    from app.extensions import db
    from app.models import User

    @app.cli.command("init-db")
    def init_db():
        """Create the database tables (safe to run again)."""
        db.create_all()
        click.echo(f"Tables ready in {app.config['SQLALCHEMY_DATABASE_URI'].split('@')[-1]}")

    @app.cli.command("make-admin")
    @click.argument("username")
    @click.option("--remove", is_flag=True, help="Take admin rights away instead.")
    def make_admin(username, remove):
        """Make a Wikimedia user an admin of this tool."""
        username = username.replace("_", " ").strip()
        user = User.query.filter_by(username=username).first()
        if user is None:
            user = User(username=username)
            db.session.add(user)
        user.is_admin = not remove
        if not remove:
            user.is_blocked = False
        db.session.commit()
        click.echo(f"{username} is {'no longer' if remove else 'now'} an admin.")
