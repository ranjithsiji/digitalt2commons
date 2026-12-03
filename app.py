"""WSGI entry point for Wikimedia Toolforge.

``webservice python3.13`` (uWSGI) loads $HOME/www/python/src/app.py and
serves its ``app`` object. ``import app`` below finds the ``app/`` package,
not this file: a package wins over a module of the same name in one folder.
Locally, use ``uv run flask --app wsgi run`` or ./run.sh.
"""
from app import create_app

app = create_app()
