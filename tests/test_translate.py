import json

import responses

from app import metadata
from app.translate import MintTranslator
from tests.conftest import PD_PHOTO

MINT = "https://translate.wmcloud.org/api/translate"
API = "https://api.dimu.org/api/artifact"
COMMONS = "https://commons.wikimedia.org/w/api.php"

ENGLISH = {
    "Titel: Bogserbåten \"Simson\".": 'Title: The tugboat "Simson".',
    "Bogserbåt i hamnen.": "Tugboat in the harbour.",
    "Foto taget från kajen.": "Photo taken from the quay.",
}


def _mint(request):
    body = json.loads(request.body)
    assert body["format"] == "text" and body["target_language"] == "en"
    return 200, {}, json.dumps({"translation": ENGLISH.get(body["content"], "?"),
                                "sourcelanguage": body["source_language"],
                                "targetlanguage": "en", "model": "nllb200-600M"})


@responses.activate
def test_translates_line_by_line():
    responses.add_callback(responses.POST, MINT, callback=_mint)
    t = MintTranslator()
    assert t.translate("Bogserbåt i hamnen.<br />\nFoto taget från kajen.", "sv") == \
        "Tugboat in the harbour.<br />\nPhoto taken from the quay."
    assert [json.loads(c.request.body)["source_language"] for c in responses.calls] == \
        ["sv", "sv"]
    # Cached: no new requests.
    t.translate("Bogserbåt i hamnen.", "sv")
    assert len(responses.calls) == 2


@responses.activate
def test_norwegian_bokmal_is_sent_as_no_and_numbers_are_kept():
    responses.add_callback(responses.POST, MINT, callback=_mint)
    MintTranslator().translate("1966<br />Bogserbåt i hamnen.", "nb")
    assert len(responses.calls) == 1
    assert json.loads(responses.calls[0].request.body)["source_language"] == "no"


@responses.activate
def test_title_is_sent_with_a_label():
    responses.add_callback(responses.POST, MINT, callback=_mint)
    assert MintTranslator().translate_title('Bogserbåten "Simson".', "sv") == \
        'The tugboat "Simson".'
    assert json.loads(responses.calls[0].request.body)["content"] == \
        'Titel: Bogserbåten "Simson".'


@responses.activate
def test_failure_and_english_give_none():
    responses.post(MINT, status=503)
    t = MintTranslator()
    assert t.translate("Bogserbåt i hamnen.", "sv") is None
    assert t.translate("Already English", "en") is None
    assert t.translate("", "sv") is None


def test_wikitext_has_both_languages():
    artifact = {**PD_PHOTO, "description": "Bogserbåt i hamnen."}
    text = metadata.build_wikitext(artifact, translations={
        "title": 'The tugboat "Simson".', "description": "Tugboat in | the harbour."})
    assert '{{sv|1=Bogserbåten "Simson".}} {{en|1=The tugboat "Simson".}}' in text
    assert "{{sv|1=Bogserbåt i hamnen.}}<br />\n{{en|1=Tugboat in &#124; the harbour.}}" in text


def test_english_caption_in_structured_data():
    lic = metadata.get_license(PD_PHOTO)
    data = metadata.build_structured_data(PD_PHOTO, lic, caption="Bogserbåten",
                                          caption_lang="sv", caption_en="The tugboat")
    assert data["labels"] == {"sv": {"language": "sv", "value": "Bogserbåten"},
                              "en": {"language": "en", "value": "The tugboat"}}


def _preview_mocks(artifact):
    responses.get(API, json=artifact)
    responses.get(COMMONS, json={"query": {"pages": [{"missing": True}], "allimages": []}})
    responses.add_callback(responses.POST, MINT, callback=_mint)


@responses.activate
def test_preview_shows_translation(app, client):
    app.config["TRANSLATE_TO_ENGLISH"] = True
    _preview_mocks({**PD_PHOTO, "description": "Bogserbåt i hamnen.\nFoto taget från kajen."})
    page = client.get("/preview/021018179726").data.decode()
    assert "machine translation" in page
    assert 'id="english"' in page and "Tugboat in the harbour.\nPhoto taken from the quay." in page
    assert "{{en|1=Tugboat in the harbour.&lt;br /&gt;\nPhoto taken from the quay.}}" in page
    assert 'name="caption_en" value="The tugboat &#34;Simson&#34;.' in page


@responses.activate
def test_preview_without_translation_when_switched_off(app, client):
    _preview_mocks({**PD_PHOTO, "description": "Bogserbåt i hamnen."})
    page = client.get("/preview/021018179726").data.decode()
    assert 'id="english"' not in page and "{{en|1=" not in page
    assert not [c for c in responses.calls if c.request.url == MINT]


@responses.activate
def test_upload_sends_english_caption(app, client, login_as):
    responses.get(API, json=PD_PHOTO)
    login_as()
    responses.get("https://mm.dimu.org/image/0231yxCPjBKh", body=b"\xff\xd8jpeg",
                  content_type="image/jpeg")
    responses.get(COMMONS, json={"query": {"tokens": {"csrftoken": "tok"},
                                           "pages": [{"missing": True}], "allimages": []}})
    responses.post(COMMONS, json={"upload": {"result": "Success", "filename": "F.jpg",
                                             "imageinfo": {"descriptionurl": "https://c/F"}}})
    responses.post(COMMONS, json={"success": 1})
    client.post("/upload/021018179726", data={
        "image_index": 0, "filename": "F.jpg", "wikitext": "text", "caption": "Bogserbåten",
        "caption_lang": "sv", "caption_en": "The tugboat"})
    bodies = [c.request.body for c in responses.calls if c.request.method == "POST"]
    bodies = [b.decode("utf-8", "replace") if isinstance(b, bytes) else (b or "") for b in bodies]
    edit = [b for b in bodies if "wbeditentity" in b]
    assert edit and "The+tugboat" in edit[0]


def test_strip_english():
    text = ('|title = {{sv|1=Vas}} {{en|1=Vase}}\n'
            '|description = {{sv|1=Hög vas}}<br />\n{{en|1=Tall vase<br />\nSigned}}<br />\nSubjects: Glas')
    assert metadata.strip_english(text) == \
        '|title = {{sv|1=Vas}}\n|description = {{sv|1=Hög vas}}<br />\nSubjects: Glas'


@responses.activate
def test_unticked_english_is_left_out(app, client, login_as):
    responses.get(API, json=PD_PHOTO)
    login_as()
    responses.get("https://mm.dimu.org/image/0231yxCPjBKh", body=b"\xff\xd8jpeg",
                  content_type="image/jpeg")
    responses.get(COMMONS, json={"query": {"tokens": {"csrftoken": "tok"},
                                           "pages": [{"missing": True}], "allimages": []}})
    responses.post(COMMONS, json={"upload": {"result": "Success", "filename": "F.jpg",
                                             "imageinfo": {"descriptionurl": "https://c/F"}}})
    responses.post(COMMONS, json={"success": 1})
    client.post("/upload/021018179726", data={
        "image_index": 0, "filename": "F.jpg", "caption": "Bogserbåten", "caption_lang": "sv",
        "english_choice": "1", "caption_en": "The tugboat",
        "wikitext": "|title = {{sv|1=Bogserbåten}} {{en|1=The tugboat}}"})
    bodies = [c.request.body for c in responses.calls if c.request.method == "POST"]
    bodies = [b.decode("utf-8", "replace") if isinstance(b, bytes) else (b or "") for b in bodies]
    assert "{{sv|1=Bogserbåten}}" in bodies[0] and "{{en|1=" not in bodies[0]
    assert "tugboat" not in bodies[1]  # no English caption


@responses.activate
def test_preview_has_english_tick_box(app, client):
    app.config["TRANSLATE_TO_ENGLISH"] = True
    _preview_mocks({**PD_PHOTO, "description": "Bogserbåt i hamnen."})
    page = client.get("/preview/021018179726").data.decode()
    assert 'id="addEnglishCaption" name="add_english_caption" value="1"' in page
    assert 'id="addEnglishDescription" name="add_english_description" value="1"' in page
    assert page.count("checked>") >= 2
    assert 'class="button is-upload is-medium"' in page


@responses.activate
def test_english_caption_and_description_are_separate(app, client, login_as):
    responses.get(API, json=PD_PHOTO)
    login_as()
    responses.get("https://mm.dimu.org/image/0231yxCPjBKh", body=b"\xff\xd8jpeg",
                  content_type="image/jpeg")
    responses.get(COMMONS, json={"query": {"tokens": {"csrftoken": "tok"},
                                           "pages": [{"missing": True}], "allimages": []}})
    responses.post(COMMONS, json={"upload": {"result": "Success", "filename": "F.jpg",
                                             "imageinfo": {"descriptionurl": "https://c/F"}}})
    responses.post(COMMONS, json={"success": 1})
    # Keep the English caption, leave the English description out.
    client.post("/upload/021018179726", data={
        "image_index": 0, "filename": "F.jpg", "caption": "Bogserbåten", "caption_lang": "sv",
        "english_choice": "1", "add_english_caption": "1", "caption_en": "The tugboat",
        "wikitext": "|title = {{sv|1=Bogserbåten}} {{en|1=The tugboat}}"})
    bodies = [c.request.body for c in responses.calls if c.request.method == "POST"]
    bodies = [b.decode("utf-8", "replace") if isinstance(b, bytes) else (b or "") for b in bodies]
    assert "{{en|1=" not in bodies[0]
    assert "The+tugboat" in bodies[1]
