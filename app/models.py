"""Database tables: users, their uploads, the activity log and app settings.

SQLite locally (instance/digitalt2commons.db), MariaDB (ToolsDB) on Toolforge:
set DATABASE_URL. Times are stored in UTC.
"""
from datetime import datetime, timezone

from app.extensions import db


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    # Wikimedia global (central) user id, from the OAuth profile's "sub".
    wm_id = db.Column(db.String(32), unique=True, nullable=True)
    username = db.Column(db.String(255), unique=True, nullable=False, index=True)
    is_admin = db.Column(db.Boolean, nullable=False, default=False)
    is_blocked = db.Column(db.Boolean, nullable=False, default=False)
    block_reason = db.Column(db.String(500), nullable=True)
    note = db.Column(db.Text, nullable=True)  # admin-only note
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    last_login_at = db.Column(db.DateTime, nullable=True)
    login_count = db.Column(db.Integer, nullable=False, default=0)

    uploads = db.relationship("Upload", back_populates="user", lazy="dynamic")
    activities = db.relationship("Activity", back_populates="user", lazy="dynamic")

    @property
    def commons_url(self):
        return "https://commons.wikimedia.org/wiki/User:" + self.username.replace(" ", "_")

    def __repr__(self):
        return f"<User {self.username}>"


class Upload(db.Model):
    """Every upload attempt and how it ended."""
    __tablename__ = "uploads"

    STATUSES = ("success", "warning", "duplicate", "failed")

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)
    status = db.Column(db.String(16), nullable=False, index=True)
    message = db.Column(db.Text, nullable=True)

    # The DigitaltMuseum object and image
    unique_id = db.Column(db.String(32), nullable=False, index=True)
    owner = db.Column(db.String(64), nullable=True, index=True)
    identifier = db.Column(db.String(255), nullable=True)
    object_title = db.Column(db.String(500), nullable=True)
    object_url = db.Column(db.String(255), nullable=True)
    media_id = db.Column(db.String(64), nullable=True)
    image_index = db.Column(db.Integer, nullable=False, default=0)
    license = db.Column(db.String(64), nullable=True)

    # The Commons file
    filename = db.Column(db.String(255), nullable=True)
    commons_url = db.Column(db.String(500), nullable=True)
    caption = db.Column(db.String(255), nullable=True)
    sdc_added = db.Column(db.Boolean, nullable=False, default=False)
    size_bytes = db.Column(db.Integer, nullable=True)
    sha1 = db.Column(db.String(40), nullable=True)

    user = db.relationship("User", back_populates="uploads")

    @property
    def thumbnail_url(self):
        if not self.media_id:
            return None
        return (f"https://mm.dimu.org/image/{self.media_id}"
                "?dimension=250x250&mediaType=image/jpeg")


class Activity(db.Model):
    """What users and admins did, newest first in the admin log."""
    __tablename__ = "activity"

    id = db.Column(db.Integer, primary_key=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True, index=True)
    action = db.Column(db.String(48), nullable=False, index=True)
    detail = db.Column(db.Text, nullable=True)
    # A DigitaltMuseum object, Commons file or user the action was about.
    target = db.Column(db.String(500), nullable=True)

    user = db.relationship("User", back_populates="activities")


class Setting(db.Model):
    """App settings changed in the admin screen (JSON values)."""
    __tablename__ = "settings"

    key = db.Column(db.String(64), primary_key=True)
    value = db.Column(db.Text, nullable=False)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)
    updated_by = db.Column(db.String(255), nullable=True)
