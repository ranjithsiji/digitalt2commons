import hashlib
import os
import re
from datetime import timedelta

from flask import (Blueprint, abort, current_app, flash, redirect, render_template,
                   request, session, url_for)

from app import auth, metadata, settings
from app.auth import current_user
from app.dm_api import DigitaltMuseumClient, DigitaltMuseumError, parse_artifact_reference
from app.drafts import DraftStore
from app.extensions import db, dimu
from app.models import Upload, utcnow
from app.uploader import AuthExpired, CommonsError, WikimediaUploader

bp = Blueprint("main", __name__)

# Warnings that ignorewarnings would turn into overwriting someone else's file.
BLOCKING_WARNINGS = {"exists", "exists-normalized", "page-exists", "badfilename",
                     "was-deleted", "filetype-unwanted-type"}


def dm_client():
    return dimu.client


def drafts():
    return DraftStore(os.path.join(current_app.instance_path, "drafts"))


def uploader():
    return WikimediaUploader(current_app.config, session.get("wm_token"))


def _save_token(up):
    """Keep a refreshed OAuth token in the session."""
    if up.token_changed:
        session["wm_token"] = up.token


def _lang_code(value):
    """A language code such as en, sv, nb or zh-hans, or ''."""
    value = (value or "").strip().lower()
    return value if re.fullmatch(r"[a-z]{2,3}(-[a-z0-9]{2,8})*", value) else ""


def _load_artifact(unique_id):
    """The simple_json record plus ``details`` (measures, materials,
    techniques, inscriptions) from the full record."""
    client = dm_client()
    try:
        artifact = dict(client.get_artifact(unique_id))
    except DigitaltMuseumError as exc:
        flash(str(exc), "error")
        return None
    artifact["details"] = client.get_details(unique_id)
    return artifact


def _license(artifact, image):
    return metadata.get_license(artifact, image, settings.get("cc_version"))


def _categories(artifact):
    """The usual categories plus the admin's extra ones."""
    cats = metadata.build_categories(artifact, settings.get("commons_templates_extended"))
    return cats + [c for c in settings.get("extra_categories") if c not in cats]


def _uploads_today(user):
    since = utcnow() - timedelta(days=1)
    return user.uploads.filter(Upload.status == "success",
                               Upload.created_at >= since).count()


def _record_upload(user, artifact, image, image_index, license_info, status, *,
                   filename=None, message=None, commons_url=None, caption=None,
                   sdc_added=False, file_bytes=None):
    """Keep the attempt in the uploads table and the activity log."""
    try:
        row = Upload(
            user_id=user.id, status=status, message=(message or None),
            unique_id=artifact["unique_id"], owner=artifact.get("owner"),
            identifier=(artifact.get("identifier") or "")[:255] or None,
            object_title=(artifact.get("title") or "")[:500] or None,
            object_url=metadata.object_url(artifact),
            media_id=(image or {}).get("mediaId"), image_index=image_index,
            license=license_info.get("label"), filename=filename,
            commons_url=commons_url, caption=caption or None, sdc_added=sdc_added,
            size_bytes=len(file_bytes) if file_bytes else None,
            sha1=hashlib.sha1(file_bytes).hexdigest() if file_bytes else None)
        db.session.add(row)
        db.session.commit()
    except Exception:  # noqa: BLE001  (the upload itself must not fail on this)
        current_app.logger.exception("Could not record upload of %s", filename)
        db.session.rollback()
    auth.log(f"upload_{status}", message, target=commons_url or filename or
             metadata.object_url(artifact), user=user)


def _build_preview(artifact, image_index, draft=None, warnings=None):
    images = metadata.get_images(artifact)
    image = images[image_index] if images else None
    license_info = _license(artifact, image)
    filename = metadata.make_filename(artifact, image_index)
    caption = metadata.default_caption(artifact)
    caption_lang = metadata.language_of(artifact)
    wikitext = metadata.build_wikitext(
        artifact, image, license_info, categories=_categories(artifact),
        extended_templates=settings.get("commons_templates_extended"))
    add_sdc = settings.get("add_sdc_default")
    if draft and draft.get("unique_id") == artifact["unique_id"] \
            and draft.get("image_index") == image_index:
        filename, wikitext = draft["filename"], draft["wikitext"]
        add_sdc = draft.get("add_sdc", add_sdc)
        caption = draft.get("caption", caption)
        caption_lang = draft.get("caption_lang", caption_lang)

    notes = []
    if not settings.get("uploads_enabled"):
        notes.append("Uploads are switched off at the moment. You can still prepare "
                     "the description.")
    if license_info["key"] == "pdm" and not metadata.suggest_pd_reason(artifact):
        notes.append("This image has a Public Domain Mark. {{PDMark-owner}} is not a "
                     "license on Commons, so add a public domain template that explains "
                     "why the image is free (see the comment in the wikitext).")
    exists = WikimediaUploader.file_exists(filename, current_app.config["USER_AGENT"])
    if exists:
        notes.append(f'A file named "{filename}" already exists on Commons. '
                     "Choose a different file name.")
    return dict(artifact=artifact, images=images, image=image, image_index=image_index,
                license_info=license_info, filename=filename, wikitext=wikitext,
                add_sdc=add_sdc, notes=notes, caption=caption, caption_lang=caption_lang,
                caption_max=metadata.MAX_CAPTION_LENGTH,
                details=metadata.get_details(artifact), upload_warnings=warnings or {},
                object_url=metadata.object_url(artifact),
                full_url=image and DigitaltMuseumClient.full_image_url(image["mediaId"]),
                preview_url=image and DigitaltMuseumClient.preview_image_url(image["mediaId"]),
                thumb=DigitaltMuseumClient.thumbnail_url)


@bp.route("/")
def index():
    return render_template("index.html")


SEARCH_TYPES = ["Photograph", "Thing", "Fineart", "Artdesign", "Building", "Architecture"]


@bp.route("/search")
def search():
    """Search DigitaltMuseum. A pasted object link or id goes straight to its preview."""
    text = request.args.get("q", "").strip()
    if text:
        try:
            parse_artifact_reference(text)
        except DigitaltMuseumError:
            pass
        else:
            try:
                artifact = dm_client().get_artifact_by_reference(text)
            except DigitaltMuseumError as exc:
                flash(str(exc), "error")
                return redirect(url_for("main.index"))
            return redirect(url_for("main.preview", unique_id=artifact["unique_id"]))

    free_only = request.args.get("free", "1") != "0"
    country = request.args.get("country") if request.args.get("country") in ("no", "se") else None
    artifact_type = request.args.get("type") if request.args.get("type") in SEARCH_TYPES else None
    owner = request.args.get("owner", "").strip()[:32] or None
    page = request.args.get("page", 1, type=int)
    result, error = None, None
    if text or owner:
        try:
            result = dm_client().search_artifacts(text, page=page, free_only=free_only,
                                                  country=country, artifact_type=artifact_type,
                                                  owner=owner)
        except DigitaltMuseumError as exc:
            error = str(exc)
    uploaded = set()
    if result and result["items"]:
        ids = [i["unique_id"] for i in result["items"]]
        uploaded = {u for (u,) in db.session.query(Upload.unique_id)
                    .filter(Upload.unique_id.in_(ids), Upload.status == "success")}
        if current_user() is not None and page == 1:
            auth.log("search", f"{text or owner} ({result['total']} results)")
    pages = 0
    if result:
        # Solr pages deep results slowly; 100 pages is plenty for browsing.
        pages = min(100, -(-result["total"] // result["rows"]))
    return render_template("search.html", q=text, result=result, error=error,
                           free_only=free_only, country=country, artifact_type=artifact_type,
                           owner=owner, types=SEARCH_TYPES, uploaded=uploaded, pages=pages,
                           thumb=DigitaltMuseumClient.thumbnail_url)


@bp.route("/process", methods=["POST"])
def process_url():
    """Resolve a DigitaltMuseum URL or id and go to the preview."""
    text = request.form.get("dm_url", "")
    try:
        artifact = dm_client().get_artifact_by_reference(text)
    except DigitaltMuseumError as exc:
        flash(str(exc), "error")
        return redirect(url_for("main.index"))
    if not metadata.get_images(artifact):
        flash("This object has no images on DigitaltMuseum.", "error")
        return redirect(url_for("main.index"))
    return redirect(url_for("main.preview", unique_id=artifact["unique_id"]))


@bp.route("/preview/<unique_id>")
def preview(unique_id):
    if not unique_id.isdigit():
        abort(404)
    artifact = _load_artifact(unique_id)
    if artifact is None:
        return redirect(url_for("main.index"))
    images = metadata.get_images(artifact)
    if not images:
        flash("This object has no images on DigitaltMuseum.", "error")
        return redirect(url_for("main.index"))
    image_index = request.args.get("image", 0, type=int)
    if not 0 <= image_index < len(images):
        image_index = 0

    draft = drafts().load(session.get("draft_id"))
    if draft and draft.get("unique_id") == unique_id and "image" not in request.args:
        image_index = draft.get("image_index", 0)
    ctx = _build_preview(artifact, image_index, draft,
                         warnings=(draft or {}).get("warnings")
                         if draft and draft.get("unique_id") == unique_id else None)
    _log_view(artifact)
    return render_template("preview.html", **ctx)


def _log_view(artifact):
    """Log the objects a logged-in user opens, once per object per session."""
    if current_user() is None:
        return
    seen = session.get("viewed") or []
    if artifact["unique_id"] in seen:
        return
    session["viewed"] = (seen + [artifact["unique_id"]])[-50:]
    title = artifact.get("title") or artifact["unique_id"]
    auth.log("view_object", f"{title} ({artifact.get('owner')})",
             target=metadata.object_url(artifact))


@bp.route("/upload/<unique_id>", methods=["POST"])
def upload(unique_id):
    if not unique_id.isdigit():
        abort(404)
    artifact = _load_artifact(unique_id)
    if artifact is None:
        return redirect(url_for("main.index"))
    images = metadata.get_images(artifact)
    image_index = request.form.get("image_index", 0, type=int)
    if not 0 <= image_index < len(images):
        abort(400)
    image = images[image_index]
    license_info = _license(artifact, image)

    filename = metadata.sanitize_filename(
        os.path.splitext(request.form.get("filename", ""))[0]) + ".jpg"
    wikitext = request.form.get("wikitext", "").strip()
    draft = {"unique_id": unique_id, "image_index": image_index, "filename": filename,
             "wikitext": wikitext, "add_sdc": bool(request.form.get("add_sdc")),
             "caption": " ".join(request.form.get("caption", "").split())[
                 :metadata.MAX_CAPTION_LENGTH],
             "caption_lang": _lang_code(request.form.get("caption_lang"))
             or metadata.language_of(artifact)}
    store = drafts()
    session["draft_id"] = store.save(draft, session.get("draft_id"))

    back = redirect(url_for("main.preview", unique_id=unique_id))
    if not license_info["free"]:
        flash(f"Cannot upload: the license ({license_info['label']}) is not allowed "
              "on Wikimedia Commons.", "error")
        return back
    if not wikitext:
        flash("The file description cannot be empty.", "error")
        return back
    user = current_user()
    if user is None:
        session["after_login"] = url_for("main.preview", unique_id=unique_id)
        flash("Log in to Wikimedia Commons, then press Upload again.", "info")
        return redirect(url_for("main.login"))
    if not settings.get("uploads_enabled") and not user.is_admin:
        flash("Uploads are switched off at the moment. Please try again later.", "error")
        return back
    limit = settings.get("daily_upload_limit")
    if limit and not user.is_admin and _uploads_today(user) >= limit:
        auth.log("upload_limit", f"Daily limit of {limit} reached", user=user)
        flash(f"You have reached the limit of {limit} uploads in 24 hours.", "error")
        return back
    record = dict(user=user, artifact=artifact, image=image, image_index=image_index,
                  license_info=license_info, filename=filename, caption=draft["caption"])

    try:
        file_bytes, content_type = dm_client().download_image(image["mediaId"])
    except DigitaltMuseumError as exc:
        _record_upload(status="failed", message=f"Download: {exc}", **record)
        flash(str(exc), "error")
        return back
    record["file_bytes"] = file_bytes

    ignore = bool(request.form.get("ignore_warnings"))
    if not ignore:
        dupes = WikimediaUploader.find_duplicates(
            hashlib.sha1(file_bytes).hexdigest(), current_app.config["USER_AGENT"])
        if dupes:
            _record_upload(status="duplicate", message="Already on Commons: " + ", ".join(dupes),
                           **record)
            draft["warnings"] = {"duplicate": dupes}
            store.save(draft, session["draft_id"])
            flash("This image is already on Commons.", "error")
            return back

    up = uploader()
    try:
        result = up.upload(filename, file_bytes, wikitext,
                           comment=f"Uploaded from DigitaltMuseum: "
                                   f"{metadata.object_url(artifact)}",
                           ignore_warnings=ignore, content_type=content_type)
    except AuthExpired as exc:
        current_app.logger.warning("Commons auth expired: %s", exc)
        auth.log("login_expired", str(exc), user=user)
        auth.end_session()
        session["after_login"] = url_for("main.preview", unique_id=unique_id)
        flash("Your Commons login has expired. Log in again, then press Upload.", "error")
        return redirect(url_for("main.login"))
    except CommonsError as exc:
        current_app.logger.error("Upload failed: %s", exc)
        _record_upload(status="failed", message=str(exc), **record)
        _save_token(up)
        return render_template("result.html", success=False, error=str(exc),
                               unique_id=unique_id)

    _save_token(up)
    if result.get("result") == "Warning":
        warnings = result.get("warnings") or {}
        _record_upload(status="warning", message=", ".join(sorted(warnings)), **record)
        draft["warnings"] = warnings
        store.save(draft, session["draft_id"])
        flash("Commons returned warnings; the file was not uploaded.", "error")
        return back

    final_name = result.get("filename") or filename
    sdc_warning = None
    if draft["add_sdc"] or draft["caption"]:
        sd = metadata.build_structured_data(artifact, license_info, image,
                                            draft["caption"], draft["caption_lang"])
        if not draft["add_sdc"]:
            sd.pop("claims", None)
        sdc_warning = up.add_structured_data(final_name, sd)
        _save_token(up)
    store.delete(session.pop("draft_id", None))
    commons_url = result.get("imageinfo", {}).get("descriptionurl") or \
        f"https://commons.wikimedia.org/wiki/File:{final_name.replace(' ', '_')}"
    record["filename"] = final_name
    _record_upload(status="success", message=sdc_warning, commons_url=commons_url,
                   sdc_added=bool(draft["add_sdc"] or draft["caption"]) and not sdc_warning,
                   **record)
    return render_template("result.html", success=True, commons_url=commons_url,
                           filename=final_name, object_url=metadata.object_url(artifact),
                           sdc_warning=sdc_warning)


@bp.route("/login")
def login():
    try:
        auth_url, state, verifier = WikimediaUploader(current_app.config).authorization_url()
    except CommonsError as exc:
        flash(str(exc), "error")
        return redirect(session.get("after_login") or url_for("main.index"))
    session["oauth_state"] = [state, verifier]
    return redirect(auth_url)


@bp.route("/wikicallback")
@bp.route("/oauth_callback")
def oauth_callback():
    """OAuth 2 redirect target. The registered consumer uses /wikicallback;
    /oauth_callback is kept for consumers registered with that path."""
    pending = session.pop("oauth_state", None)
    code = request.args.get("code")
    if request.args.get("error"):
        flash(f"Commons login was cancelled ({request.args.get('error')}).", "error")
        return redirect(session.pop("after_login", None) or url_for("main.index"))
    if not pending or not code or request.args.get("state") != pending[0]:
        flash("Commons login failed or expired. Please try again.", "error")
        return redirect(url_for("main.index"))
    up = WikimediaUploader(current_app.config)
    try:
        token = up.fetch_token(code, pending[1])
        profile = up.get_profile()
    except CommonsError as exc:
        current_app.logger.error("OAuth callback failed: %s", exc)
        flash(str(exc), "error")
        return redirect(url_for("main.index"))
    user, problem = auth.record_login(profile)
    if problem:
        auth.end_session()
        flash(problem, "error")
        return redirect(url_for("main.index"))
    session["wm_token"] = token
    session["wm_user"] = user.username
    session["user_id"] = user.id
    flash(f"Logged in to Commons as {user.username}.", "success")
    return redirect(session.pop("after_login", None) or url_for("dashboard.index"))


@bp.route("/logout", methods=["POST"])
def logout():
    if current_user() is not None:
        auth.log("logout")
    auth.end_session()
    flash("Logged out.", "success")
    return redirect(url_for("main.index"))


@bp.route("/about")
def about():
    from app.metadata import LICENSES
    free = [label for label, _, is_free, _, _ in LICENSES.values() if is_free]
    return render_template("about.html", free_licenses=free,
                           source_url=current_app.config.get("SOURCE_URL"),
                           issues_url=current_app.config.get("ISSUES_URL"))
