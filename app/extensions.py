"""Shared extension instances.

Created here without an app, so any module can import them without a
circular import; create_app() binds each one with ``init_app(app)``.
"""
from flask import current_app
from flask_migrate import Migrate
from flask_session import Session
from flask_sqlalchemy import SQLAlchemy

from app.dm_api import DigitaltMuseumClient
from app.translate import MintTranslator

# Server-side sessions (the cookie holds only a session id).
server_session = Session()

# Users, uploads, activity log and settings (see app/models.py).
db = SQLAlchemy()

# Database migrations (Alembic, in migrations/): "flask --app wsgi db upgrade".
migrate = Migrate()


class DigitaltMuseum:
    """One DigitaltMuseumClient per app, so its HTTP session and cache are shared."""

    def init_app(self, app):
        app.extensions["dm_client"] = DigitaltMuseumClient.from_config(app.config)
        app.extensions["translator"] = MintTranslator.from_config(app.config)

    @property
    def client(self):
        return current_app.extensions["dm_client"]

    @property
    def translator(self):
        """MinT machine translation (see app/translate.py)."""
        return current_app.extensions["translator"]


dimu = DigitaltMuseum()
