"""Current user, login/admin guards, CSRF protection and the activity log."""
import hmac
import secrets
from functools import wraps

from flask import (abort, current_app, flash, g, redirect, request, session,
                   url_for)
from markupsafe import Markup

from app.extensions import db
from app.models import Activity, User, utcnow


# -- current user ----------------------------------------------------------
def current_user():
    """The logged-in User, or None (also when blocked or the token is gone)."""
    if "current_user" not in g:
        user = None
        user_id = session.get("user_id")
        if user_id and session.get("wm_token"):
            user = db.session.get(User, user_id)
            if user is not None and user.is_blocked:
                user = None  # blocked by an admin while logged in
        g.current_user = user
    return g.current_user


def is_bootstrap_admin(username):
    """Admins named in the ADMIN_USERS setting are always admins."""
    names = current_app.config.get("ADMIN_USERS") or []
    wanted = {n.strip().replace("_", " ").lower() for n in names if n.strip()}
    return (username or "").replace("_", " ").lower() in wanted


def end_session():
    for key in ("wm_token", "wm_user", "user_id", "oauth_state"):
        session.pop(key, None)
    g.pop("current_user", None)


def login_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if current_user() is None:
            session["after_login"] = request.full_path if request.method == "GET" else None
            flash("Log in with your Wikimedia account first.", "info")
            return redirect(url_for("main.login"))
        return view(*args, **kwargs)
    return wrapper


def admin_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        user = current_user()
        if user is None:
            session["after_login"] = request.full_path if request.method == "GET" else None
            flash("Log in with an admin account first.", "info")
            return redirect(url_for("main.login"))
        if not user.is_admin:
            abort(403)
        return view(*args, **kwargs)
    return wrapper


def record_login(profile):
    """Create or update the user for a Wikimedia OAuth profile.

    Returns (user, problem): problem is a message when the user may not log in.
    """
    from app import settings

    username = (profile or {}).get("username")
    if not username:
        return None, "Wikimedia did not tell us your user name."
    wm_id = str(profile.get("sub") or "") or None
    user = None
    if wm_id:
        user = User.query.filter_by(wm_id=wm_id).first()
    if user is None:
        user = User.query.filter_by(username=username).first()
    if user is None:
        if not settings.get("new_users_allowed") and not is_bootstrap_admin(username):
            log("login_refused", "New users are not allowed at the moment.", target=username)
            return None, "This tool is not accepting new users at the moment."
        user = User(username=username, wm_id=wm_id)
        db.session.add(user)
    user.username = username  # follows renames
    user.wm_id = user.wm_id or wm_id
    if is_bootstrap_admin(username):
        user.is_admin = True
        user.is_blocked = False
    if user.is_blocked:
        db.session.commit()
        log("login_refused", user.block_reason or "Blocked", user=user)
        reason = f": {user.block_reason}" if user.block_reason else "."
        return None, f"Your account is blocked from using this tool{reason}"
    user.last_login_at = utcnow()
    user.login_count = (user.login_count or 0) + 1
    db.session.commit()
    log("login", user=user)
    return user, None


# -- activity log ----------------------------------------------------------
def log(action, detail=None, target=None, user=None, commit=True):
    """Add an entry to the activity log. Never raises: logging must not
    break what the user is doing."""
    try:
        if user is None:
            user = current_user()
        db.session.add(Activity(action=action, detail=(detail or None),
                                target=(str(target)[:500] if target else None),
                                user_id=user.id if user else None))
        if commit:
            db.session.commit()
    except Exception:  # noqa: BLE001
        current_app.logger.exception("Could not write activity log entry %s", action)
        db.session.rollback()


# -- CSRF ------------------------------------------------------------------
def csrf_token():
    token = session.get("csrf_token")
    if not token:
        token = session["csrf_token"] = secrets.token_urlsafe(32)
    return token


def csrf_field():
    return Markup(f'<input type="hidden" name="csrf_token" value="{csrf_token()}">')


def check_csrf():
    """before_request hook: every POST must carry the session's token."""
    if request.method not in ("POST", "PUT", "PATCH", "DELETE"):
        return
    if not current_app.config.get("CSRF_ENABLED", True):
        return
    sent = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token") or ""
    expected = session.get("csrf_token") or ""
    if not expected or not hmac.compare_digest(sent, expected):
        abort(400, description="The form expired or did not come from this site. "
                               "Go back, reload the page and try again.")
