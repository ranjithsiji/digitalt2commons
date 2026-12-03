import json
import time
from urllib.parse import parse_qs

import responses

from app.uploader import WikimediaUploader

COMMONS = "https://commons.wikimedia.org/w/api.php"
CONFIG = {"WIKIMEDIA_OAUTH": {"client_id": "c", "client_secret": "s"}}
TOKEN = {"access_token": "AT", "refresh_token": "RT", "expires_at": time.time() + 3600}


@responses.activate
def test_caption_added_alone_when_statements_refused():
    responses.get(COMMONS, json={"query": {"tokens": {"csrftoken": "tok+\\"}}})
    responses.post(COMMONS, json={"error": {"code": "modification-failed", "info": "bad claim"}})
    responses.post(COMMONS, json={"success": 1})
    up = WikimediaUploader(CONFIG, dict(TOKEN))
    data = {"labels": {"en": {"language": "en", "value": "Cap"}}, "claims": [{"x": 1}]}
    warning = up.add_structured_data("F.jpg", data)
    assert warning.startswith("The caption was added")
    posts = [c for c in responses.calls if c.request.method == "POST"]
    second = json.loads(parse_qs(posts[1].request.body)["data"][0])
    assert second == {"labels": data["labels"]}


@responses.activate
def test_permission_denied_asks_to_log_in_again():
    responses.get(COMMONS, json={"query": {"tokens": {"csrftoken": "tok+\\"}}})
    responses.post(COMMONS, json={"error": {"code": "permissiondenied", "info": "no"}})
    up = WikimediaUploader(CONFIG, dict(TOKEN))
    labels = {"en": {"language": "en", "value": "Cap"}}
    warning = up.add_structured_data("F.jpg", {"labels": labels})
    assert "log in again" in warning
