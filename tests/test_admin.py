from urllib.parse import parse_qs, urlparse

import responses

from app import settings
from app.extensions import db
from app.models import Activity, Upload, User
from tests.conftest import PD_PHOTO

API = "https://api.dimu.org/api/artifact"
COMMONS = "https://commons.wikimedia.org/w/api.php"
OAUTH = "https://commons.wikimedia.org/w/rest.php/oauth2"


def _oauth_login(client, username="Tester", sub="42", login_url="/login", **kwargs):
    r = client.get(login_url, **kwargs)
    state = parse_qs(urlparse(r.location).query)["state"][0]
    responses.post(f"{OAUTH}/access_token", json={
        "access_token": "AT", "refresh_token": "RT", "expires_in": 14400})
    responses.get(f"{OAUTH}/resource/profile", json={"username": username, "sub": sub})
    return client.get(f"/wikicallback?code=abc&state={state}")


@responses.activate
def test_login_creates_user_and_logs(app, client):
    r = _oauth_login(client)
    assert r.status_code == 302 and r.location.endswith("/search")  # default
    with app.app_context():
        user = User.query.one()
        assert (user.username, user.wm_id, user.login_count, user.is_admin) == \
            ("Tester", "42", 1, False)
        assert [a.action for a in Activity.query.all()] == ["login"]
    assert b"My dashboard" in client.get("/dashboard/").data


@responses.activate
def test_bootstrap_admin(app, client):
    app.config["ADMIN_USERS"] = ["Boss_Person"]
    _oauth_login(client, "Boss Person")
    with app.app_context():
        assert User.query.one().is_admin
    assert client.get("/admin/").status_code == 200


@responses.activate
def test_blocked_user_cannot_log_in(app, client):
    with app.app_context():
        db.session.add(User(username="Tester", wm_id="42", is_blocked=True,
                            block_reason="Spam"))
        db.session.commit()
    r = _oauth_login(client)
    assert r.location.endswith("/")
    assert b"blocked from using this tool: Spam" in client.get("/").data
    assert client.get("/dashboard/").status_code == 302


@responses.activate
def test_new_users_can_be_closed(app, client):
    with app.test_request_context():
        settings.save({"new_users_allowed": False})
    _oauth_login(client, "Newcomer")
    with app.app_context():
        assert User.query.count() == 0
        assert Activity.query.one().action == "login_refused"


def test_dashboard_needs_login(client):
    r = client.get("/dashboard/")
    assert r.status_code == 302 and "/login" in r.location


def test_admin_needs_admin(client, login_as):
    assert client.get("/admin/").status_code == 302
    login_as("Normal")
    assert client.get("/admin/").status_code == 403
    assert client.get("/admin/settings").status_code == 403


def _add_uploads(app, user_id):
    with app.app_context():
        for status in ("success", "failed", "duplicate"):
            db.session.add(Upload(user_id=user_id, status=status, unique_id="021018179726",
                                  owner="S-JVM", object_title="Simson", media_id="abc",
                                  filename=f"{status}.jpg", license="Public Domain Mark 1.0",
                                  commons_url="https://c/F" if status == "success" else None))
        db.session.add(Activity(user_id=user_id, action="upload_success", detail="ok"))
        db.session.commit()


def test_dashboard_shows_own_uploads(app, client, login_as):
    user_id = login_as()
    other = login_as("Other")
    _add_uploads(app, user_id)
    _add_uploads(app, other)
    login_as()
    page = client.get("/dashboard/").data.decode()
    assert "success.jpg" in page and "failed.jpg" in page
    assert page.count("success.jpg") == 1  # not the other user's
    assert "failed.jpg" not in client.get("/dashboard/?status=success").data.decode()
    assert client.get("/dashboard/activity").status_code == 200


def test_admin_pages_render(app, client, login_as):
    admin_id = login_as("Admin", admin=True)
    _add_uploads(app, admin_id)
    for url in ("/admin/", "/admin/users", "/admin/users?show=admins&sort=uploads&q=Ad",
                f"/admin/users/{admin_id}", "/admin/activity?action=upload_success",
                "/admin/uploads?status=failed&owner=S-JVM", "/admin/settings"):
        r = client.get(url)
        assert r.status_code == 200, url
    csv = client.get("/admin/uploads.csv?status=success")
    assert csv.mimetype == "text/csv"
    assert "success.jpg" in csv.data.decode() and "failed.jpg" not in csv.data.decode()


def test_admin_manages_users(app, client, login_as):
    target = login_as("Someone")
    admin = login_as("Admin", admin=True)
    client.post(f"/admin/users/{target}", data={"action": "block", "reason": "Vandalism"})
    client.post(f"/admin/users/{target}", data={"action": "make_admin"})
    client.post(f"/admin/users/{target}", data={"action": "note", "note": "Talked to them"})
    r = client.post(f"/admin/users/{admin}", data={"action": "block"}, follow_redirects=True)
    assert b"cannot remove your own admin rights or block yourself" in r.data
    with app.app_context():
        user = db.session.get(User, target)
        assert user.is_blocked and user.block_reason == "Vandalism"
        assert user.is_admin and user.note == "Talked to them"
        assert not db.session.get(User, admin).is_blocked
        assert Activity.query.filter_by(action="admin_user").count() == 3


def test_blocked_session_is_logged_out(app, client, login_as):
    user_id = login_as()
    with app.app_context():
        db.session.get(User, user_id).is_blocked = True
        db.session.commit()
    # A blocked user's session no longer counts as logged in.
    assert client.get("/dashboard/").status_code == 302


def test_settings_save_and_apply(app, client, login_as):
    login_as("Admin", admin=True)
    r = client.post("/admin/settings", data={
        "uploads_enabled": "", "new_users_allowed": "1", "announcement": "Maintenance today",
        "announcement_level": "warning", "daily_upload_limit": "5", "cc_version": "3.0",
        "extra_categories": "[[Category:Uploaded with Digitalt2Commons]]\n\n",
        "add_sdc_default": "1"}, follow_redirects=True)
    assert b"Settings saved" in r.data and b"Maintenance today" in r.data
    with app.test_request_context():
        assert settings.get("uploads_enabled") is False
        assert settings.get("daily_upload_limit") == 5
        assert settings.get("extra_categories") == ["Uploaded with Digitalt2Commons"]
        assert settings.get("commons_templates_extended") is False  # default, not stored
    r = client.post("/admin/settings", data={"daily_upload_limit": "-1", "cc_version": "9"})
    assert b"nothing was saved" in r.data
    client.post("/admin/settings", data={"reset": "announcement"})
    with app.test_request_context():
        assert settings.get("announcement") == ""


@responses.activate
def test_settings_change_preview_and_upload(app, client, login_as):
    responses.get(API, json=PD_PHOTO)
    responses.get(COMMONS, json={"query": {"pages": [{"missing": True}], "allimages": []}})
    with app.test_request_context():
        settings.save({"uploads_enabled": False, "extra_categories": ["Test cat"],
                       "add_sdc_default": False})
    page = client.get("/preview/021018179726").data.decode()
    assert "[[Category:Test cat]]" in page
    assert "Uploads are switched off" in page
    assert 'name="add_sdc" value="1" checked' not in page
    login_as()
    r = client.post("/upload/021018179726", data={
        "image_index": 0, "filename": "f.jpg", "wikitext": "t"}, follow_redirects=True)
    assert b"Uploads are switched off at the moment" in r.data
    with app.app_context():
        assert Upload.query.count() == 0


@responses.activate
def test_daily_limit(app, client, login_as):
    responses.get(API, json=PD_PHOTO)
    responses.get(COMMONS, json={"query": {"pages": [{"missing": True}], "allimages": []}})
    user_id = login_as()
    _add_uploads(app, user_id)  # one success
    with app.test_request_context():
        settings.save({"daily_upload_limit": 1})
    r = client.post("/upload/021018179726", data={
        "image_index": 0, "filename": "f.jpg", "wikitext": "t"}, follow_redirects=True)
    assert b"limit of 1 uploads" in r.data


@responses.activate
def test_upload_is_recorded(app, client, login_as):
    responses.get(API, json=PD_PHOTO)
    login_as()
    responses.get("https://mm.dimu.org/image/0231yxCPjBKh", body=b"\xff\xd8jpeg",
                  content_type="image/jpeg")
    responses.get(COMMONS, json={"query": {"tokens": {"csrftoken": "tok+\\"},
                                           "pages": [{"missing": True}], "allimages": []}})
    responses.post(COMMONS, json={"upload": {"result": "Success", "filename": "My_file.jpg",
                                             "imageinfo": {"descriptionurl": "https://c/F"}}})
    responses.post(COMMONS, json={"success": 1})
    client.post("/upload/021018179726", data={
        "image_index": 0, "filename": "My file.jpg", "wikitext": "text", "add_sdc": "1",
        "caption": "Tugboat", "caption_lang": "en"})
    with app.app_context():
        row = Upload.query.one()
        assert (row.status, row.filename, row.commons_url, row.owner, row.caption) == \
            ("success", "My_file.jpg", "https://c/F", "S-JVM", "Tugboat")
        assert row.sdc_added and row.size_bytes == 6 and len(row.sha1) == 40
        assert Activity.query.filter_by(action="upload_success").count() == 1


@responses.activate
def test_failed_upload_is_recorded(app, client, login_as):
    responses.get(API, json=PD_PHOTO)
    login_as()
    responses.get("https://mm.dimu.org/image/0231yxCPjBKh", body=b"\xff\xd8jpeg",
                  content_type="image/jpeg")
    responses.get(COMMONS, json={"query": {"tokens": {"csrftoken": "tok+\\"},
                                           "pages": [{"missing": True}], "allimages": []}})
    responses.post(COMMONS, json={"error": {"code": "fileexists-no-change", "info": "Same"}})
    r = client.post("/upload/021018179726", data={
        "image_index": 0, "filename": "f.jpg", "wikitext": "t"})
    assert b"Upload failed" in r.data
    with app.app_context():
        row = Upload.query.one()
        assert row.status == "failed" and "fileexists-no-change" in row.message


def test_csrf_is_enforced(app, client, login_as):
    app.config["CSRF_ENABLED"] = True
    login_as("Admin", admin=True)
    r = client.post("/admin/settings", data={"announcement": "x"})
    assert r.status_code == 400
    client.get("/admin/settings")
    with client.session_transaction() as s:
        token = s["csrf_token"]
    r = client.post("/admin/settings", data={"announcement": "x", "csrf_token": token,
                                             "cc_version": "4.0", "announcement_level": "info",
                                             "daily_upload_limit": "0"})
    assert r.status_code == 302


def test_about_and_errors(client):
    page = client.get("/about").data.decode()
    assert "About Digitalt2Commons" in page and "{{Photograph}}" in page
    assert "Your data" in page
    assert "you are responsible for every file uploaded from your" in page
    r = client.get("/no-such-page")
    assert r.status_code == 404 and b"This page does not exist" in r.data


def test_theme_toggle_present(client):
    page = client.get("/").data.decode()
    assert 'id="themeToggle"' in page and "data-theme" in page
    assert "css/theme.css" in page


def test_cli_make_admin(app):
    runner = app.test_cli_runner()
    result = runner.invoke(args=["make-admin", "Some_Body"])
    assert "now an admin" in result.output
    with app.app_context():
        assert User.query.filter_by(username="Some Body").one().is_admin


def test_cli_init_db_runs_migrations(app):
    from sqlalchemy import inspect, text

    runner = app.test_cli_runner()
    # The test database was made by create_all: it is marked, not re-created.
    result = runner.invoke(args=["init-db"])
    assert result.exit_code == 0, result.output
    assert "marked as migration 0001_initial" in result.output
    with app.app_context():
        assert db.session.execute(text("SELECT version_num FROM alembic_version")).scalar() \
            == "0001_initial"
        assert {"users", "uploads", "activity", "settings"} <= set(inspect(db.engine).get_table_names())
    assert "up to date" in runner.invoke(args=["init-db"]).output


def test_tables_are_auto_created_only_for_sqlite(tmp_path):
    from app import _auto_create_tables, create_app

    app = create_app("testing", instance_path=str(tmp_path))
    assert _auto_create_tables(app)
    app.config["SQLALCHEMY_DATABASE_URI"] = "mysql+pymysql://u:p@tools.db.svc.wikimedia.cloud/x"
    assert not _auto_create_tables(app)
    app.config["AUTO_CREATE_TABLES"] = "true"
    assert _auto_create_tables(app)


@responses.activate
def test_login_returns_to_previous_page(app, client):
    r = _oauth_login(client, login_url="/login?next=/search%3Fq%3Dvas%26country%3Dse")
    assert r.location.endswith("/search?q=vas&country=se")


@responses.activate
def test_login_returns_to_referer_page(app, client):
    r = _oauth_login(client, headers={"Referer": "http://localhost/preview/021018179726?image=1"})
    assert r.location.endswith("/preview/021018179726?image=1")


@responses.activate
def test_login_never_returns_to_another_site(app, client):
    for bad in ("https://evil.example/x", "//evil.example/x", "/login", "/wikicallback?code=1",
                "javascript:alert(1)"):
        with client.session_transaction() as s:
            s.clear()
        r = _oauth_login(client, login_url="/login?next=" + bad.replace("&", "%26"))
        assert r.location.endswith("/search"), bad


def test_header_login_link_carries_current_page(client):
    page = client.get("/search?q=vas").data.decode()
    assert "/login?next=/search?q%3Dvas" in page or "/login?next=%2Fsearch%3Fq%3Dvas" in page


def test_footer_links(client):
    page = client.get("/about").data.decode()
    assert 'href="https://dok.digitaltmuseum.org/en"' in page
    assert 'href="https://dok.digitaltmuseum.org/en/terms-of-use"' in page
    assert "https://github.com/Ranjithsiji/digitalt2commons/issues" in page
    assert "Not affiliated with DigitaltMuseum" in page
