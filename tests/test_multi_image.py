from urllib.parse import parse_qs

import responses

from app import metadata, wikidata
from app.models import Upload
from tests.conftest import NC_THING

API = "https://api.dimu.org/api/artifact"
COMMONS = "https://commons.wikimedia.org/w/api.php"
WIKIDATA = "https://www.wikidata.org/w/api.php"

FREE_THING = {**NC_THING, "unique_id": "011023290719",
              "licenses": [{"code": "by-sa", "system": "CC"}]}


def _mock_upload(item=None):
    responses.get(API, json=FREE_THING)
    responses.get(WIKIDATA, json={"query": {"search": [{"title": item}] if item else []}})
    for media in ("03VUqymD2h", "03VUqymD2i"):
        responses.get(f"https://mm.dimu.org/image/{media}", body=b"\xff\xd8" + media.encode(),
                      content_type="image/jpeg")
    responses.get(COMMONS, json={"query": {"tokens": {"csrftoken": "tok"},
                                           "pages": [{"missing": True}], "allimages": []}})
    responses.post(COMMONS, json={"upload": {"result": "Success", "filename": "X.jpg",
                                             "imageinfo": {"descriptionurl": "https://c/X"}}})


def _upload_body():
    """Form fields of the last upload sent to Commons (multipart)."""
    body = [c.request.body for c in responses.calls
            if c.request.method == "POST" and c.request.url == COMMONS][-1]
    return body.decode("utf-8", "replace") if isinstance(body, bytes) else body


@responses.activate
def test_upload_other_image_of_object(app, client, login_as):
    _mock_upload()
    login_as()
    names = metadata.object_filenames(FREE_THING)
    wikitext = metadata.build_wikitext(FREE_THING, image_index=0)
    r = client.post("/upload/011023290719/image/1", data={
        "image_index": 0, "filename": "Glue clamp, bilde 1.jpg",
        "wikitext": wikitext.replace("|description      = ",
                                     "|description      = My checked text")})
    assert r.status_code == 200 and r.json["status"] == "success"
    body = _upload_body()
    assert "Glue clamp, bilde 2.jpg" in body  # the file name follows the user's
    assert "My checked text" in body
    assert "<gallery>\nFile:Glue clamp, bilde 1.jpg\n</gallery>" in body
    assert names[0] not in body
    assert "03VUqymD2i" in body and "03VUqymD2h" not in body
    with app.app_context():
        row = Upload.query.one()
        assert (row.image_index, row.media_id, row.status) == (1, "03VUqymD2i", "success")


@responses.activate
def test_single_upload_uses_users_names_in_gallery(app, client, login_as):
    _mock_upload()
    login_as()
    wikitext = metadata.build_wikitext(FREE_THING, image_index=1)
    client.post("/upload/011023290719", data={
        "image_index": 1, "filename": "Clamp, bilde 2.jpg", "wikitext": wikitext})
    assert "<gallery>\nFile:Clamp, bilde 1.jpg\n</gallery>" in _upload_body()


@responses.activate
def test_upload_all_needs_login_and_skips_other_licenses(app, client, login_as):
    r = client.post("/upload/011023290719/image/1", data={"wikitext": "x"})
    assert r.status_code == 401 and r.json["status"] == "login"
    mixed = {**FREE_THING, "images": [
        FREE_THING["images"][0],
        {**FREE_THING["images"][1], "licenses": [{"code": "by", "system": "CC"}]}]}
    responses.get(API, json=mixed)
    responses.get(WIKIDATA, json={"query": {"search": []}})
    login_as()
    r = client.post("/upload/011023290719/image/1", data={
        "image_index": 0, "filename": "f.jpg", "wikitext": "x"})
    assert r.json["status"] == "skipped" and "different license" in r.json["message"]


@responses.activate
def test_preview_lists_all_images_and_wikidata(app, client, login_as):
    _mock_upload(item="Q63753224")
    login_as()
    page = client.get("/preview/011023290719").data.decode()
    assert 'id="uploadSelected"' in page and "Upload 2 selected images" in page
    assert page.count('class="upload-pick" value=') == 2 and 'data-pick="all"' in page
    assert "bilde 1.jpg" in page and "bilde 2.jpg" in page
    assert "Q63753224" in page and "|wikidata       = Q63753224" in page


@responses.activate
def test_wikidata_lookup(app):
    responses.get(WIKIDATA, json={"query": {"search": [{"title": "Q63753224"}]}})
    assert wikidata.item_for_dimu_id("011023131192", "test") == "Q63753224"
    assert parse_qs(responses.calls[0].request.url.split("?")[1])["srsearch"] == \
        ["haswbstatement:P7847=011023131192"]
    assert wikidata.item_for_dimu_id("011023131192", "test") == "Q63753224"  # cached
    assert len(responses.calls) == 1
    responses.replace(responses.GET, WIKIDATA, json={"query": {"search": [
        {"title": "Q1"}, {"title": "Q2"}]}})
    assert wikidata.item_for_dimu_id("011023131193", "test") is None  # ambiguous
    assert wikidata.item_for_dimu_id("not-an-id", "test") is None


@responses.activate
def test_preview_image_picker(app, client):
    mixed = {**FREE_THING, "images": [
        FREE_THING["images"][0],
        {**FREE_THING["images"][1], "licenses": [{"code": "by-nc", "system": "CC"}]}]}
    responses.get(API, json=mixed)
    responses.get(WIKIDATA, json={"query": {"search": []}})
    responses.get(COMMONS, json={"query": {"pages": [{"missing": True}], "allimages": []}})
    page = client.get("/preview/011023290719").data.decode()
    # A non-free image cannot be ticked; logged out users get a login button.
    assert 'value="1"\n                                   disabled' in page
    assert "license not free" in page and "Log in to upload several images" in page
    assert 'id="uploadSelected"' not in page
    assert "You are responsible for what you upload" in page
    assert 'data-logged-in="0"' in page
