"""My dashboard: a user's own uploads and activity."""
from flask import Blueprint, render_template, request
from sqlalchemy import func

from app.auth import current_user, login_required
from app.extensions import db
from app.models import Activity, Upload

bp = Blueprint("dashboard", __name__, url_prefix="/dashboard")

PER_PAGE = 20


def upload_stats(query):
    """Counts per status for an Upload query."""
    counts = dict(query.with_entities(Upload.status, func.count(Upload.id))
                  .group_by(Upload.status).all())
    return {"total": sum(counts.values()), **{s: counts.get(s, 0) for s in Upload.STATUSES}}


@bp.route("/")
@login_required
def index():
    user = current_user()
    status = request.args.get("status")
    uploads = Upload.query.filter_by(user_id=user.id)
    stats = upload_stats(uploads)
    if status in Upload.STATUSES:
        uploads = uploads.filter_by(status=status)
    page = uploads.order_by(Upload.created_at.desc()).paginate(
        per_page=PER_PAGE, error_out=False)
    institutions = (db.session.query(Upload.owner, func.count(Upload.id))
                    .filter(Upload.user_id == user.id, Upload.status == "success")
                    .group_by(Upload.owner).order_by(func.count(Upload.id).desc())
                    .limit(5).all())
    last = (Upload.query.filter_by(user_id=user.id, status="success")
            .order_by(Upload.created_at.desc()).first())
    activity = (Activity.query.filter_by(user_id=user.id)
                .order_by(Activity.created_at.desc()).limit(15).all())
    return render_template("dashboard.html", user=user, stats=stats, page=page,
                           status=status, institutions=institutions, last=last,
                           activity=activity)


@bp.route("/activity")
@login_required
def activity():
    user = current_user()
    page = (Activity.query.filter_by(user_id=user.id)
            .order_by(Activity.created_at.desc()).paginate(per_page=50, error_out=False))
    return render_template("my_activity.html", page=page)
