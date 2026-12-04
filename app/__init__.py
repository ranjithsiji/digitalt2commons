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

    from app.extensions import db, dimu, migrate, server_session
    server_session.init_app(app)
    dimu.init_app(app)
    db.init_app(app)
    migrate.init_app(app, db, directory=os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "migrations"),
        render_as_batch=True)  # lets migrations alter tables in SQLite too

    from app import models  # noqa: F401  (registers the tables)
    if _auto_create_tables(app):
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
                "commons_logo": app.config.get("COMMONS_LOGO_URL"),
                "source_url": app.config.get("SOURCE_URL"),
                "issues_url": app.config.get("ISSUES_URL")}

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


# The migration that creates the tables of release 2.0.1.
FIRST_REVISION = "0001_initial"


def _auto_create_tables(app):
    """SQLite (local, tests) gets its tables on start; a server database is
    created and changed only by migrations (flask db upgrade)."""
    setting = str(app.config.get("AUTO_CREATE_TABLES") or "").strip().lower()
    if setting in ("1", "true", "yes", "on"):
        return True
    if setting in ("0", "false", "no", "off"):
        return False
    return app.config["SQLALCHEMY_DATABASE_URI"].startswith("sqlite")


def ensure_database(url):
    """Create the MariaDB/MySQL database in ``url`` if it does not exist yet
    (a Toolforge tool may create databases named "<user>__..."). Other
    databases (SQLite) need nothing. Returns True when it was created."""
    import re

    from sqlalchemy import create_engine, text

    if url.get_backend_name() != "mysql" or not url.database:
        return False
    name = url.database
    if not re.fullmatch(r"[A-Za-z0-9_$]+", name):
        raise click.ClickException(f"Not a usable database name: {name!r}")
    server = create_engine(url.set(database=""), pool_pre_ping=True)
    try:
        with server.connect() as conn:
            exists = conn.execute(text(
                "SELECT SCHEMA_NAME FROM information_schema.SCHEMATA WHERE SCHEMA_NAME = :name"),
                {"name": name}).first()
            if exists:
                return False
            if name.endswith("_p"):
                click.echo(f"! {name} ends in _p: every Toolforge user can read it. "
                           "Use a name without _p for this tool's data.")
            conn.execute(text(f"CREATE DATABASE `{name}` "
                              "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"))
            click.echo(f"Created database {name}.")
            return True
    finally:
        server.dispose()


def _register_commands(app):
    from app.extensions import db
    from app.models import User

    @app.cli.command("init-db")
    def init_db():
        """Bring the database up to date (safe to run again).

        Runs the migrations in migrations/. A database whose tables were made
        before migrations existed (by create_all) is first marked as being at
        the first migration, so the later ones apply on top of it."""
        from flask_migrate import stamp, upgrade
        from sqlalchemy import inspect
        from sqlalchemy.exc import OperationalError

        where = db.engine.url.render_as_string(hide_password=True).split("@")[-1]
        try:
            ensure_database(db.engine.url)
            tables = set(inspect(db.engine).get_table_names())
            if "users" in tables and "alembic_version" not in tables:
                stamp(revision=FIRST_REVISION)
                click.echo(f"Existing tables marked as migration {FIRST_REVISION}.")
            upgrade()
        except OperationalError as exc:
            reason = getattr(exc, "orig", exc)
            raise click.ClickException(
                f"Cannot use the database {where}: {reason}\n"
                "On Toolforge the user and password come from $HOME/replica.my.cnf; "
                "see TOOLFORGE_DEPLOYMENT.md.") from None
        click.echo(f"Database is up to date: {where}")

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
