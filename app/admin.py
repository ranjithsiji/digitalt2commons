"""Admin screens: overview, users, activity log, uploads and app settings."""
import csv
import io
from datetime import timedelta

from flask import (Blueprint, Response, abort, flash, redirect, render_template,
                   request, url_for)
from sqlalchemy import func, or_

from app import auth, settings
from app.auth import admin_required, current_user
from app.dashboard import upload_stats
from app.extensions import db
from app.models import Activity, Setting, Upload, User, utcnow

bp = Blueprint("admin", __name__, url_prefix="/admin")

PER_PAGE = 50


@bp.route("/")
@admin_required
def index():
    now = utcnow()
    week_ago = now - timedelta(days=7)
    stats = upload_stats(Upload.query)
    users = {
        "total": User.query.count(),
        "admins": User.query.filter_by(is_admin=True).count(),
        "blocked": User.query.filter_by(is_blocked=True).count(),
        "active_week": User.query.filter(User.last_login_at >= week_ago).count(),
    }
    week = Upload.query.filter(Upload.status == "success", Upload.created_at >= week_ago).count()
    # Successful uploads per day for the last 14 days (oldest first).
    days = []
    for offset in range(13, -1, -1):
        start = (now - timedelta(days=offset)).replace(hour=0, minute=0, second=0, microsecond=0)
        count = Upload.query.filter(Upload.status == "success", Upload.created_at >= start,
                                    Upload.created_at < start + timedelta(days=1)).count()
        days.append((start, count))
    top_users = (db.session.query(User, func.count(Upload.id).label("n"))
                 .join(Upload).filter(Upload.status == "success")
                 .group_by(User.id).order_by(func.count(Upload.id).desc()).limit(5).all())
    top_owners = (db.session.query(Upload.owner, func.count(Upload.id))
                  .filter(Upload.status == "success").group_by(Upload.owner)
                  .order_by(func.count(Upload.id).desc()).limit(5).all())
    recent = Activity.query.order_by(Activity.created_at.desc()).limit(12).all()
    return render_template("admin/index.html", stats=stats, users=users, week=week,
                           days=days, max_day=max([c for _, c in days] + [1]),
                           top_users=top_users, top_owners=top_owners, recent=recent)


# -- users -------------------------------------------------------------------
@bp.route("/users")
@admin_required
def users():
    q = request.args.get("q", "").strip()
    show = request.args.get("show", "")
    query = User.query
    if q:
        query = query.filter(User.username.ilike(f"%{q}%"))
    if show == "admins":
        query = query.filter_by(is_admin=True)
    elif show == "blocked":
        query = query.filter_by(is_blocked=True)
    counts = (db.session.query(Upload.user_id, func.count(Upload.id))
              .filter(Upload.status == "success").group_by(Upload.user_id).subquery())
    query = (query.outerjoin(counts, counts.c.user_id == User.id)
             .add_columns(func.coalesce(counts.c[1], 0).label("uploads")))
    sort = request.args.get("sort", "last_login")
    order = {"username": User.username.asc(), "created": User.created_at.desc(),
             "uploads": func.coalesce(counts.c[1], 0).desc()}.get(
        sort, User.last_login_at.desc())
    page = query.order_by(order).paginate(per_page=PER_PAGE, error_out=False)
    return render_template("admin/users.html", page=page, q=q, show=show, sort=sort)


@bp.route("/users/<int:user_id>")
@admin_required
def user(user_id):
    target = db.session.get(User, user_id) or abort(404)
    stats = upload_stats(Upload.query.filter_by(user_id=target.id))
    uploads = target.uploads.order_by(Upload.created_at.desc()).limit(25).all()
    activity = target.activities.order_by(Activity.created_at.desc()).limit(25).all()
    return render_template("admin/user.html", target=target, stats=stats, uploads=uploads,
                           activity=activity,
                           bootstrap=auth.is_bootstrap_admin(target.username))


@bp.route("/users/<int:user_id>", methods=["POST"])
@admin_required
def update_user(user_id):
    me = current_user()
    target = db.session.get(User, user_id) or abort(404)
    action = request.form.get("action")
    if target.id == me.id and action in ("remove_admin", "block"):
        flash("You cannot remove your own admin rights or block yourself.", "error")
        return redirect(url_for("admin.user", user_id=user_id))
    if action in ("remove_admin", "block") and auth.is_bootstrap_admin(target.username):
        flash(f"{target.username} is an admin through the ADMIN_USERS setting; "
              "change it there first.", "error")
        return redirect(url_for("admin.user", user_id=user_id))

    if action == "make_admin":
        target.is_admin, message = True, f"{target.username} is now an admin."
    elif action == "remove_admin":
        target.is_admin, message = False, f"{target.username} is no longer an admin."
    elif action == "block":
        reason = " ".join(request.form.get("reason", "").split())[:500]
        target.is_blocked, target.block_reason = True, reason or None
        message = f"{target.username} is blocked from the tool."
    elif action == "unblock":
        target.is_blocked, target.block_reason = False, None
        message = f"{target.username} is unblocked."
    elif action == "note":
        target.note = request.form.get("note", "").strip() or None
        message = "Note saved."
    else:
        abort(400)
    db.session.commit()
    detail = message
    if action == "block" and target.block_reason:
        detail += f" Reason: {target.block_reason}"
    auth.log("admin_user", detail, target=target.username, user=me)
    flash(message, "success")
    return redirect(url_for("admin.user", user_id=user_id))


# -- activity ----------------------------------------------------------------
def _activity_query():
    query = Activity.query.outerjoin(User, Activity.user_id == User.id)
    user = request.args.get("user", "").strip()
    action = request.args.get("action", "").strip()
    q = request.args.get("q", "").strip()
    if user:
        query = query.filter(User.username.ilike(f"%{user}%"))
    if action:
        query = query.filter(Activity.action == action)
    if q:
        query = query.filter(or_(Activity.detail.ilike(f"%{q}%"),
                                 Activity.target.ilike(f"%{q}%")))
    return query.order_by(Activity.created_at.desc())


@bp.route("/activity")
@admin_required
def activity():
    page = _activity_query().paginate(per_page=PER_PAGE, error_out=False)
    actions = [a for (a,) in db.session.query(Activity.action).distinct()
               .order_by(Activity.action)]
    return render_template("admin/activity.html", page=page, actions=actions,
                           args=request.args)


# -- uploads -----------------------------------------------------------------
def _uploads_query():
    query = Upload.query.join(User)
    status = request.args.get("status", "")
    owner = request.args.get("owner", "").strip()
    user = request.args.get("user", "").strip()
    q = request.args.get("q", "").strip()
    if status in Upload.STATUSES:
        query = query.filter(Upload.status == status)
    if owner:
        query = query.filter(Upload.owner == owner)
    if user:
        query = query.filter(User.username.ilike(f"%{user}%"))
    if q:
        query = query.filter(or_(Upload.filename.ilike(f"%{q}%"),
                                 Upload.object_title.ilike(f"%{q}%"),
                                 Upload.unique_id == q))
    return query.order_by(Upload.created_at.desc())


@bp.route("/uploads")
@admin_required
def uploads():
    page = _uploads_query().paginate(per_page=PER_PAGE, error_out=False)
    owners = [o for (o,) in db.session.query(Upload.owner).distinct()
              .order_by(Upload.owner) if o]
    return render_template("admin/uploads.html", page=page, owners=owners,
                           args=request.args, statuses=Upload.STATUSES)


@bp.route("/uploads.csv")
@admin_required
def uploads_csv():
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["created_at_utc", "user", "status", "filename", "commons_url",
                     "unique_id", "owner", "identifier", "object_title", "object_url",
                     "media_id", "license", "caption", "structured_data", "size_bytes",
                     "sha1", "message"])
    for u in _uploads_query().limit(100000):
        writer.writerow([u.created_at.isoformat(timespec="seconds"), u.user.username,
                         u.status, u.filename, u.commons_url, u.unique_id, u.owner,
                         u.identifier, u.object_title, u.object_url, u.media_id, u.license,
                         u.caption, "yes" if u.sdc_added else "no", u.size_bytes, u.sha1,
                         u.message])
    auth.log("admin_export", "Exported the upload log as CSV")
    return Response(out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=uploads.csv"})


# -- settings ----------------------------------------------------------------
@bp.route("/settings", methods=["GET", "POST"])
@admin_required
def app_settings():
    errors = {}
    if request.method == "POST":
        if request.form.get("reset"):
            key = request.form["reset"]
            if key in settings.BY_KEY:
                settings.reset(key)
                auth.log("admin_settings", f"Reset {key} to its default")
                flash(f"{settings.BY_KEY[key].label} reset to the default.", "success")
            return redirect(url_for("admin.app_settings"))
        values = {}
        for field in settings.FIELDS:
            raw = request.form.get(field.key, "")
            if field.kind == "bool":
                raw = bool(request.form.get(field.key))
            try:
                values[field.key] = field.parse(raw)
            except ValueError as exc:
                errors[field.key] = str(exc)
        if not errors:
            changed = settings.save(values, current_user().username)
            if changed:
                auth.log("admin_settings", "Changed: " + ", ".join(changed))
                flash("Settings saved.", "success")
            else:
                flash("Nothing changed.", "info")
            return redirect(url_for("admin.app_settings"))
        flash("Some settings are not valid; nothing was saved.", "error")
    updated = {row.key: row for row in Setting.query.all()}
    return render_template("admin/settings.html", fields=settings.FIELDS,
                           values=settings.all_values(), errors=errors, updated=updated,
                           form=request.form if errors else None)
