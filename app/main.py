import hashlib
import os
import re

from flask import (Blueprint, abort, current_app, flash, redirect, render_template,
                   request, session, url_for)

from app import metadata
from app.dm_api import DigitaltMuseumClient, DigitaltMuseumError
from app.drafts import DraftStore
from app.extensions import dimu
from app.uploader import AuthExpired, CommonsError, WikimediaUploader

bp = Blueprint("main", __name__)

# Warnings that ignorewarnings would turn into overwriting someone else's file.
BLOCKING_WARNINGS = {"exists", "exists-normalized", "page-exists", "badfilename",
                     "was-deleted", "filetype-unwanted-type"}


def dm_client():
    return dimu.client


def drafts():
    return DraftStore(os.path.join(current_app.instance_path, "drafts"))


def logged_in():
    return bool(session.get("wm_token"))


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


@bp.app_context_processor
def inject_user():
    return {"wm_user": session.get("wm_user"), "logged_in": logged_in()}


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
    return metadata.get_license(artifact, image,
                                current_app.config.get("DM_CC_VERSION", "4.0"))


def _build_preview(artifact, image_index, draft=None, warnings=None):
    images = metadata.get_images(artifact)
    image = images[image_index] if images else None
    license_info = _license(artifact, image)
    filename = metadata.make_filename(artifact, image_index)
    caption = metadata.default_caption(artifact)
    caption_lang = metadata.language_of(artifact)
    wikitext = metadata.build_wikitext(
        artifact, image, license_info,
        extended_templates=current_app.config["COMMONS_TEMPLATES_EXTENDED"])
    add_sdc = True
    if draft and draft.get("unique_id") == artifact["unique_id"] \
            and draft.get("image_index") == image_index:
        filename, wikitext = draft["filename"], draft["wikitext"]
        add_sdc = draft.get("add_sdc", True)
        caption = draft.get("caption", caption)
        caption_lang = draft.get("caption_lang", caption_lang)

    notes = []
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
    return render_template("preview.html", **ctx)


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
    if not logged_in():
        session["after_login"] = url_for("main.preview", unique_id=unique_id)
        flash("Log in to Wikimedia Commons, then press Upload again.", "info")
        return redirect(url_for("main.login"))

    try:
        file_bytes, content_type = dm_client().download_image(image["mediaId"])
    except DigitaltMuseumError as exc:
        flash(str(exc), "error")
        return back

    ignore = bool(request.form.get("ignore_warnings"))
    if not ignore:
        dupes = WikimediaUploader.find_duplicates(
            hashlib.sha1(file_bytes).hexdigest(), current_app.config["USER_AGENT"])
        if dupes:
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
        for key in ("wm_token", "wm_user"):
            session.pop(key, None)
        session["after_login"] = url_for("main.preview", unique_id=unique_id)
        flash("Your Commons login has expired. Log in again, then press Upload.", "error")
        return redirect(url_for("main.login"))
    except CommonsError as exc:
        current_app.logger.error("Upload failed: %s", exc)
        _save_token(up)
        return render_template("result.html", success=False, error=str(exc),
                               unique_id=unique_id)

    _save_token(up)
    if result.get("result") == "Warning":
        warnings = result.get("warnings") or {}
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


@bp.route("/oauth_callback")
def oauth_callback():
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
        session["wm_token"] = up.fetch_token(code, pending[1])
        session["wm_user"] = up.get_username()
    except CommonsError as exc:
        current_app.logger.error("OAuth callback failed: %s", exc)
        flash(str(exc), "error")
        return redirect(url_for("main.index"))
    flash(f"Logged in to Commons as {session.get('wm_user') or 'you'}.", "success")
    return redirect(session.pop("after_login", None) or url_for("main.index"))


@bp.route("/logout", methods=["POST"])
def logout():
    for key in ("wm_token", "wm_user", "oauth_state"):
        session.pop(key, None)
    flash("Logged out.", "success")
    return redirect(url_for("main.index"))
