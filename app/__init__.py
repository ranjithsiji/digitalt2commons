import logging
import os

from cachelib import FileSystemCache
from flask import Flask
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
    from app.extensions import dimu, server_session
    server_session.init_app(app)
    dimu.init_app(app)

    from app.main import bp as main_bp
    app.register_blueprint(main_bp)
    return app
