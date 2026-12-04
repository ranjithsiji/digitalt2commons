import hashlib
import os
import re
from datetime import timedelta
from urllib.parse import urlsplit

from flask import (Blueprint, abort, current_app, flash, jsonify, redirect,
                   render_template, request, session, url_for)

from app import auth, metadata, settings, wikidata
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
    artifact["wikidata"] = wikidata.item_for_dimu_id(
        unique_id, current_app.config["USER_AGENT"])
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


def _translations(artifact):
    """English machine translations of the title and the museum's text
    ({"title", "description"}, each possibly None), or {} when switched off,
    already English or the service is unavailable."""
    lang = metadata.language_of(artifact)
    if lang == "en" or not settings.get("translate_to_english"):
        return {}
    translator = dimu.translator
    found = {"title": translator.translate_title(artifact.get("title"), lang),
             "description": translator.translate(metadata.museum_text(artifact), lang)}
    return found if any(found.values()) else {}


def _build_preview(artifact, image_index, draft=None, warnings=None):
    images = metadata.get_images(artifact)
    image = images[image_index] if images else None
    license_info = _license(artifact, image)
    filename = metadata.make_filename(artifact, image_index)
    caption = metadata.default_caption(artifact)
    caption_lang = metadata.language_of(artifact)
    has_draft = bool(draft and draft.get("unique_id") == artifact["unique_id"]
                     and draft.get("image_index") == image_index)
    # A saved draft already holds the (possibly corrected) translation.
    translations = {} if has_draft else _translations(artifact)
    english = translations.get("description")
    # The textarea shows plain lines; the wikitext has them joined with <br />.
    english = metadata.clean_translation(english).replace("<br />\n", "\n") if english else ""
    caption_en = metadata.default_caption(artifact, translations["title"]) \
        if translations.get("title") else ""
    wikitext = metadata.build_wikitext(
        artifact, image, license_info, categories=_categories(artifact),
        extended_templates=settings.get("commons_templates_extended"),
        translations=translations, image_index=image_index,
        wikidata=artifact.get("wikidata"))
    add_sdc = settings.get("add_sdc_default")
    add_english_caption = add_english_description = True
    if has_draft:
        filename, wikitext = draft["filename"], draft["wikitext"]
        add_sdc = draft.get("add_sdc", add_sdc)
        caption = draft.get("caption", caption)
        caption_lang = draft.get("caption_lang", caption_lang)
        caption_en = draft.get("caption_en", "")
        english = draft.get("english", "")
        add_english_caption = draft.get("add_english_caption", True)
        add_english_description = draft.get("add_english_description", True)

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
                caption_en=caption_en, english=english, add_english_caption=add_english_caption,
                add_english_description=add_english_description,
                original_text=metadata.museum_text(artifact),
                machine_translated=bool(translations),
                wikidata_item=artifact.get("wikidata"),
                copyright_warning=metadata.copyright_warning(artifact),
                all_filenames=metadata.object_filenames(artifact, filename, image_index),
                batch=[i for i, img in enumerate(images)
                       if _license(artifact, img)["free"]],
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


def _form_options(artifact):
    """Caption and structured data choices from the preview form."""
    # The tick boxes are only on the page when English applies; no boxes = on.
    asked = bool(request.form.get("english_choice"))
    add_caption = bool(request.form.get("add_english_caption")) or not asked
    add_description = bool(request.form.get("add_english_description")) or not asked
    return {"add_sdc": bool(request.form.get("add_sdc")),
            "add_english_caption": add_caption,
            "add_english_description": add_description,
            "caption": " ".join(request.form.get("caption", "").split())[
                :metadata.MAX_CAPTION_LENGTH],
            "caption_lang": _lang_code(request.form.get("caption_lang"))
            or metadata.language_of(artifact),
            "caption_en": " ".join(request.form.get("caption_en", "").split())[
                :metadata.MAX_CAPTION_LENGTH] if add_caption else "",
            "english": request.form.get("english", "").strip()}


def _form_wikitext(opts):
    """The description from the form, without English when that was unticked
    (the page's script already takes it out; this covers pages without it)."""
    wikitext = request.form.get("wikitext", "").strip()
    return wikitext if opts["add_english_description"] else metadata.strip_english(wikitext)


def _with_gallery(wikitext, artifact, from_index, to_index, filename):
    """The description for image ``to_index``, with |other versions= listing
    the object's other images under the names the user chose."""
    return metadata.adapt_wikitext(
        wikitext, artifact, from_index, to_index,
        metadata.object_filenames(artifact, filename, from_index),
        old_filenames=metadata.object_filenames(artifact))


def _upload_refusal(user):
    """Why ``user`` cannot upload now, or None."""
    if not settings.get("uploads_enabled") and not user.is_admin:
        return "Uploads are switched off at the moment. Please try again later."
    limit = settings.get("daily_upload_limit")
    if limit and not user.is_admin and _uploads_today(user) >= limit:
        auth.log("upload_limit", f"Daily limit of {limit} reached", user=user)
        return f"You have reached the limit of {limit} uploads in 24 hours."
    return None


def _upload_one(user, artifact, image_index, filename, wikitext, opts, ignore=False):
    """Download one image, upload it with ``wikitext`` and add its caption and
    structured data. Returns {"status": success | duplicate | warning |
    failed, ...}. Raises AuthExpired when the Commons login has expired."""
    image = metadata.get_images(artifact)[image_index]
    license_info = _license(artifact, image)
    record = dict(user=user, artifact=artifact, image=image, image_index=image_index,
                  license_info=license_info, filename=filename, caption=opts["caption"])
    try:
        file_bytes, content_type = dm_client().download_image(image["mediaId"])
    except DigitaltMuseumError as exc:
        _record_upload(status="failed", message=f"Download: {exc}", **record)
        return {"status": "failed", "stage": "download", "message": str(exc)}
    record["file_bytes"] = file_bytes

    if not ignore:
        dupes = WikimediaUploader.find_duplicates(
            hashlib.sha1(file_bytes).hexdigest(), current_app.config["USER_AGENT"])
        if dupes:
            _record_upload(status="duplicate",
                           message="Already on Commons: " + ", ".join(dupes), **record)
            return {"status": "duplicate", "duplicates": dupes,
                    "message": "Already on Commons: " + ", ".join(dupes)}

    up = uploader()
    try:
        result = up.upload(filename, file_bytes, wikitext,
                           comment=f"Uploaded from DigitaltMuseum: "
                                   f"{metadata.object_url(artifact)}",
                           ignore_warnings=ignore, content_type=content_type)
    except CommonsError as exc:
        current_app.logger.error("Upload failed: %s", exc)
        _record_upload(status="failed", message=str(exc), **record)
        _save_token(up)
        return {"status": "failed", "stage": "upload", "message": str(exc)}
    finally:
        _save_token(up)

    if result.get("result") == "Warning":
        warnings = result.get("warnings") or {}
        _record_upload(status="warning", message=", ".join(sorted(warnings)), **record)
        return {"status": "warning", "warnings": warnings,
                "message": "Commons warnings: " + ", ".join(sorted(warnings))}

    final_name = result.get("filename") or filename
    sdc_warning = None
    if opts["add_sdc"] or opts["caption"] or opts["caption_en"]:
        sd = metadata.build_structured_data(artifact, license_info, image, opts["caption"],
                                            opts["caption_lang"], opts["caption_en"],
                                            wikidata=artifact.get("wikidata"))
        if not opts["add_sdc"]:
            sd.pop("claims", None)
        sdc_warning = up.add_structured_data(final_name, sd)
        _save_token(up)
    commons_url = result.get("imageinfo", {}).get("descriptionurl") or \
        f"https://commons.wikimedia.org/wiki/File:{final_name.replace(' ', '_')}"
    record["filename"] = final_name
    _record_upload(status="success", message=sdc_warning, commons_url=commons_url,
                   sdc_added=bool(opts["add_sdc"] or opts["caption"]) and not sdc_warning,
                   **record)
    return {"status": "success", "filename": final_name, "commons_url": commons_url,
            "sdc_warning": sdc_warning}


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
    license_info = _license(artifact, images[image_index])

    filename = metadata.sanitize_filename(
        os.path.splitext(request.form.get("filename", ""))[0]) + ".jpg"
    opts = _form_options(artifact)
    wikitext = _form_wikitext(opts)
    draft = {"unique_id": unique_id, "image_index": image_index, "filename": filename,
             "wikitext": wikitext, **opts}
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
    refusal = _upload_refusal(user)
    if refusal:
        flash(refusal, "error")
        return back

    wikitext = _with_gallery(wikitext, artifact, image_index, image_index, filename)
    try:
        result = _upload_one(user, artifact, image_index, filename, wikitext, opts,
                             ignore=bool(request.form.get("ignore_warnings")))
    except AuthExpired as exc:
        return _auth_expired(exc, user, unique_id)

    if result["status"] == "failed":
        if result["stage"] == "download":
            flash(result["message"], "error")
            return back
        return render_template("result.html", success=False, error=result["message"],
                               unique_id=unique_id)
    if result["status"] in ("duplicate", "warning"):
        draft["warnings"] = result.get("warnings") or {"duplicate": result["duplicates"]}
        store.save(draft, session["draft_id"])
        flash("This image is already on Commons." if result["status"] == "duplicate"
              else "Commons returned warnings; the file was not uploaded.", "error")
        return back
    store.delete(session.pop("draft_id", None))
    return render_template("result.html", success=True, commons_url=result["commons_url"],
                           filename=result["filename"],
                           object_url=metadata.object_url(artifact),
                           sdc_warning=result["sdc_warning"])


def _auth_expired(exc, user, unique_id):
    current_app.logger.warning("Commons auth expired: %s", exc)
    auth.log("login_expired", str(exc), user=user)
    auth.end_session()
    session["after_login"] = url_for("main.preview", unique_id=unique_id)
    flash("Your Commons login has expired. Log in again, then press Upload.", "error")
    return redirect(url_for("main.login"))


@bp.route("/upload/<unique_id>/image/<int:target>", methods=["POST"])
def upload_image(unique_id, target):
    """One image of "Upload all images": the preview's description, made to
    fit image ``target``. Answers JSON for the page's progress list."""
    def answer(status, message="", code=200, **extra):
        return jsonify(status=status, message=message, image=target, **extra), code

    if not unique_id.isdigit():
        abort(404)
    user = current_user()
    if user is None:
        return answer("login", "Log in to Wikimedia Commons first.", 401,
                      login_url=url_for("main.login"))
    artifact = _load_artifact(unique_id)
    if artifact is None:
        return answer("failed", "Could not load the object from DigitaltMuseum.", 502)
    images = metadata.get_images(artifact)
    source = request.form.get("image_index", 0, type=int)
    if not (0 <= source < len(images) and 0 <= target < len(images)):
        return answer("failed", "No such image.", 400)
    opts = _form_options(artifact)
    wikitext = _form_wikitext(opts)
    if not wikitext:
        return answer("failed", "The file description cannot be empty.", 400)
    refusal = _upload_refusal(user)
    if refusal:
        return answer("refused", refusal, 403)

    source_license = _license(artifact, images[source])
    license_info = _license(artifact, images[target])
    if not license_info["free"]:
        return answer("skipped", f"Not uploaded: its license ({license_info['label']}) "
                                 "is not allowed on Commons.")
    if license_info.get("template") != source_license.get("template"):
        return answer("skipped", f"Not uploaded: it has a different license "
                                 f"({license_info['label']}). Open it on its own to upload it.")

    filename = metadata.sanitize_filename(
        os.path.splitext(request.form.get("filename", ""))[0]) + ".jpg"
    target_name = metadata.numbered_filename(filename, artifact, target)
    wikitext = _with_gallery(wikitext, artifact, source, target, filename)
    try:
        result = _upload_one(user, artifact, target, target_name, wikitext, opts)
    except AuthExpired as exc:
        current_app.logger.warning("Commons auth expired: %s", exc)
        auth.log("login_expired", str(exc), user=user)
        return answer("login", "Your Commons login has expired. Log in again.", 401,
                      login_url=url_for("main.login"))
    result.setdefault("filename", target_name)
    return answer(**result)


# Pages login must not return to (they would loop or fail).
NO_RETURN = ("/login", "/wikicallback", "/oauth_callback", "/logout")


def safe_return_path(value):
    """A path on this site to come back to after login ("/search?q=vas"),
    or None. Absolute URLs to other sites are refused (open redirect)."""
    value = (value or "").strip()
    if not value:
        return None
    parsed = urlsplit(value)
    if parsed.scheme or parsed.netloc:
        if parsed.netloc != request.host or parsed.scheme not in ("http", "https"):
            return None
    path = parsed.path or "/"
    if not path.startswith("/") or path.startswith("//") or "\\" in value:
        return None
    if path.rstrip("/") in NO_RETURN or any(path.startswith(p + "/") for p in NO_RETURN):
        return None
    return path + (f"?{parsed.query}" if parsed.query else "")


@bp.route("/login")
def login():
    # Where to go after login: ?next=, else the page the link was on.
    back = safe_return_path(request.args.get("next")) \
        or safe_return_path(request.headers.get("Referer"))
    if back:
        session["after_login"] = back
    try:
        auth_url, state, verifier = WikimediaUploader(current_app.config).authorization_url()
    except CommonsError as exc:
        flash(str(exc), "error")
        return redirect(session.get("after_login") or url_for("main.search"))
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
        return redirect(session.pop("after_login", None) or url_for("main.search"))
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
    # Back to the page the user logged in from, else the search page.
    return redirect(safe_return_path(session.pop("after_login", None))
                    or url_for("main.search"))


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
