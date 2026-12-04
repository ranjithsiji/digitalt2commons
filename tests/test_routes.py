import json
from urllib.parse import parse_qs, urlparse

import responses

from tests.conftest import NC_THING, PD_PHOTO

API = "https://api.dimu.org/api/artifact"
COMMONS = "https://commons.wikimedia.org/w/api.php"
OAUTH = "https://commons.wikimedia.org/w/rest.php/oauth2"


def _mock_commons_lookups():
    responses.get(COMMONS, json={"query": {"pages": [{"missing": True}], "allimages": []}})


@responses.activate
def test_process_redirects_to_preview(client):
    responses.get(API, json=PD_PHOTO)
    r = client.post("/process", data={"dm_url": "https://digitaltmuseum.se/021018179726/x"})
    assert r.status_code == 302 and r.location.endswith("/preview/021018179726")


def test_process_bad_url(client):
    r = client.post("/process", data={"dm_url": "https://example.com"}, follow_redirects=True)
    assert b"does not look like a DigitaltMuseum link" in r.data


@responses.activate
def test_preview_free_and_nonfree(client):
    responses.get(API, json=PD_PHOTO)
    _mock_commons_lookups()
    r = client.get("/preview/021018179726")
    assert r.status_code == 200
    assert b"DigitaltMuseum Sweden|J\xc3\x84M" in r.data
    assert b"Log in and upload" in r.data
    # Only documented image addresses on the page; no full-resolution link.
    assert b"https://ems.dimu.org/image/" in r.data and b"dimension=1200x1200" in r.data
    assert b"mm.dimu.org" not in r.data and b"dimension=max" not in r.data
    assert b"Full-resolution" not in r.data

    responses.replace(responses.GET, API, json=NC_THING)
    r = client.get("/preview/011023290718?image=1")
    assert b"This image cannot be uploaded" in r.data
    assert b", bilde 2.jpg" in r.data


@responses.activate
def test_upload_requires_login_and_keeps_draft(client):
    responses.get(API, json=PD_PHOTO)
    r = client.post("/upload/021018179726", data={
        "image_index": 0, "filename": "My file.jpg", "wikitext": "edited text"})
    assert r.status_code == 302 and r.location.endswith("/login")
    _mock_commons_lookups()
    r = client.get("/preview/021018179726")
    assert b"edited text" in r.data and b"My file.jpg" in r.data


def test_login_redirects_with_pkce(client):
    r = client.get("/login")
    assert r.status_code == 302
    url = urlparse(r.location)
    assert url.netloc == "commons.wikimedia.org" and url.path.endswith("/oauth2/authorize")
    q = parse_qs(url.query)
    assert q["client_id"] == ["cid"] and q["code_challenge_method"] == ["S256"]
    assert "editpage" in q["scope"][0].split()
    with client.session_transaction() as s:
        assert s["oauth_state"][0] == q["state"][0]


@responses.activate
def test_full_flow(client):
    responses.get(API, json=PD_PHOTO)
    # login
    r = client.get("/login")
    state = parse_qs(urlparse(r.location).query)["state"][0]
    responses.post(f"{OAUTH}/access_token", json={
        "access_token": "AT", "refresh_token": "RT", "expires_in": 14400})
    responses.get(f"{OAUTH}/resource/profile", json={"username": "Tester"})
    r = client.get(f"/oauth_callback?code=abc&state={state}")
    assert r.status_code == 302
    assert b"Tester" in client.get("/").data

    # upload
    responses.get("https://mm.dimu.org/image/0231yxCPjBKh", body=b"\xff\xd8jpeg",
                  content_type="image/jpeg")
    responses.get(COMMONS, json={"query": {"tokens": {"csrftoken": "tok+\\"},
                                           "pages": [{"missing": True}], "allimages": []}})
    responses.post(COMMONS, json={"upload": {"result": "Success", "filename": "My_file.jpg",
                                             "imageinfo": {"descriptionurl": "https://c/F"}}})
    r = client.post("/upload/021018179726", data={
        "image_index": 0, "filename": "My file.jpg", "wikitext": "text", "add_sdc": "1",
        "caption": "Tugboat Simson", "caption_lang": "en"})
    assert r.status_code == 200 and b"Upload successful" in r.data
    posts = [c for c in responses.calls if c.request.method == "POST" and COMMONS in c.request.url]
    assert len(posts) == 2  # upload + wbeditentity
    assert posts[0].request.headers["Authorization"] == "Bearer AT"
    assert b'name="action"\r\n\r\nupload' in posts[0].request.body
    body = parse_qs(posts[1].request.body)
    assert body["action"] == ["wbeditentity"] and body["title"] == ["File:My_file.jpg"]
    data = json.loads(body["data"][0])
    assert data["labels"]["en"]["value"] == "Tugboat Simson"


@responses.activate
def test_upload_warning_shown(client, login_as):
    responses.get(API, json=PD_PHOTO)
    login_as()
    responses.get("https://mm.dimu.org/image/0231yxCPjBKh", body=b"jpeg",
                  content_type="image/jpeg")
    responses.get(COMMONS, json={"query": {"tokens": {"csrftoken": "tok"},
                                           "pages": [{"missing": True}], "allimages": []}})
    responses.post(COMMONS, json={"upload": {"result": "Warning",
                                             "warnings": {"duplicate-archive": "X.jpg"}}})
    r = client.post("/upload/021018179726", data={
        "image_index": 0, "filename": "f.jpg", "wikitext": "t"}, follow_redirects=True)
    assert b"duplicate-archive" in r.data
    assert b"Ignore the warnings above" in r.data
