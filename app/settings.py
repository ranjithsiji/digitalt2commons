"""App settings an admin can change at runtime.

Defaults come from the app config (config.toml / .env); a value saved in the
admin screen is stored in the ``settings`` table and wins over the default.
"""
import json
import re

from flask import current_app, g

from app.extensions import db
from app.models import Setting


class Field:
    def __init__(self, key, kind, label, help_text="", default=None, config_key=None,
                 choices=None, minimum=None, maximum=None):
        self.key, self.kind, self.label, self.help = key, kind, label, help_text
        self._default, self.config_key = default, config_key
        self.choices, self.minimum, self.maximum = choices, minimum, maximum

    @property
    def default(self):
        if self.config_key and self.config_key in current_app.config:
            return self.parse(current_app.config[self.config_key])
        return self._default

    def parse(self, raw):
        """Form or config value -> stored value. Raises ValueError."""
        if self.kind == "bool":
            if isinstance(raw, bool):
                return raw
            return str(raw).strip().lower() in ("1", "true", "yes", "on")
        if self.kind == "int":
            value = int(str(raw).strip() or 0)
            if self.minimum is not None and value < self.minimum:
                raise ValueError(f"{self.label}: at least {self.minimum}")
            if self.maximum is not None and value > self.maximum:
                raise ValueError(f"{self.label}: at most {self.maximum}")
            return value
        if self.kind == "choice":
            value = str(raw).strip()
            if value not in self.choices:
                raise ValueError(f"{self.label}: choose one of {', '.join(self.choices)}")
            return value
        if self.kind == "lines":
            if isinstance(raw, list):
                lines = raw
            else:
                lines = str(raw or "").splitlines()
            return [line.strip() for line in lines if line.strip()]
        return str(raw or "").strip()


def _clean_category(name):
    name = re.sub(r"^\s*\[\[\s*", "", name)
    name = re.sub(r"\s*\]\]\s*$", "", name)
    name = re.sub(r"^\s*category\s*:\s*", "", name, flags=re.I)
    return re.sub(r"[\[\]{}|<>#]", "", name).strip()


FIELDS = [
    Field("uploads_enabled", "bool", "Uploads enabled",
          "Turn off to stop all uploads, e.g. during maintenance.", default=True),
    Field("new_users_allowed", "bool", "New users can log in",
          "When off, only users who logged in before can log in.", default=True),
    Field("announcement", "text", "Announcement",
          "Shown at the top of every page. Leave empty for none.", default=""),
    Field("announcement_level", "choice", "Announcement style", default="info",
          choices=["info", "warning", "danger", "success"]),
    Field("daily_upload_limit", "int", "Uploads per user per day",
          "0 means no limit. Admins are not limited.", default=0, minimum=0, maximum=100000),
    Field("cc_version", "choice", "Default CC license version",
          "Used when DigitaltMuseum gives CC BY / BY-SA without a version.",
          config_key="DM_CC_VERSION", default="4.0", choices=["4.0", "3.0", "2.5", "2.0"]),
    Field("commons_templates_extended", "bool", "Use {{DigitaltMuseum data}}",
          "Use the new {{DigitaltMuseum data}} source template for every museum instead "
          "of {{DigitaltMuseum}} / {{DigitaltMuseum Sweden}} (which this tool never "
          "changes). Only turn on once Template:DigitaltMuseum data exists on Commons "
          "(see commons_templates/README.md).",
          config_key="COMMONS_TEMPLATES_EXTENDED", default=False),
    Field("translate_to_english", "bool", "English translation",
          "Suggest an English translation of the museum's title and text (MinT machine "
          "translation), for the user to check and correct in the preview.",
          config_key="TRANSLATE_TO_ENGLISH", default=True),
    Field("extra_categories", "lines", "Extra categories",
          "Added to the description of every new upload, one per line "
          "(e.g. Uploaded with Digitalt2Commons).", default=[]),
    Field("add_sdc_default", "bool", "Structured data ticked by default",
          "Whether the \"Add structured data\" box starts ticked.", default=True),
]
BY_KEY = {f.key: f for f in FIELDS}


def _stored():
    """All saved settings, read once per request."""
    if "settings_cache" not in g:
        g.settings_cache = {row.key: row.value for row in Setting.query.all()}
    return g.settings_cache


def get(key):
    field = BY_KEY[key]
    raw = _stored().get(key)
    if raw is None:
        return field.default
    try:
        return field.parse(json.loads(raw))
    except (ValueError, TypeError):
        return field.default


def all_values():
    return {f.key: get(f.key) for f in FIELDS}


def is_overridden(key):
    return key in _stored()


def save(values, username=None):
    """Save parsed values ({key: value}). Values equal to the default are
    removed, so later config changes apply again."""
    changed = []
    for key, value in values.items():
        field = BY_KEY[key]
        if field.kind == "lines" and key == "extra_categories":
            value = [c for c in map(_clean_category, value) if c]
        old = get(key)
        row = db.session.get(Setting, key)
        if value == field.default:
            if row is not None:
                db.session.delete(row)
        elif row is None:
            db.session.add(Setting(key=key, value=json.dumps(value), updated_by=username))
        else:
            row.value, row.updated_by = json.dumps(value), username
        if value != old:
            changed.append(key)
    db.session.commit()
    g.pop("settings_cache", None)
    return changed


def reset(key, username=None):
    row = db.session.get(Setting, key)
    if row is not None:
        db.session.delete(row)
        db.session.commit()
    g.pop("settings_cache", None)
