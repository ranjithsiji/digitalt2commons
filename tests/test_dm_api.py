import pytest
import responses

from app.dm_api import DigitaltMuseumClient, DigitaltMuseumError, parse_artifact_reference


@pytest.mark.parametrize("text,expected", [
    ("https://digitaltmuseum.se/021018179726/bogserbaten-simson", ("unique_id", "021018179726")),
    ("https://digitaltmuseum.no/mh/011023290718/limklemme", ("unique_id", "011023290718")),
    ("digitaltmuseum.org/011023290718", ("unique_id", "011023290718")),
    ("https://www.digitaltmuseum.no/011023290718?i=1", ("unique_id", "011023290718")),
    ("  021018179726 ", ("unique_id", "021018179726")),
    ("CE369FA7-E689-4355-A3C7-9B0366DA2DC6", ("uuid", "ce369fa7-e689-4355-a3c7-9b0366da2dc6")),
])
def test_parse_reference(text, expected):
    assert parse_artifact_reference(text) == expected


@pytest.mark.parametrize("text", ["", "https://example.com/021018179726",
                                  "https://digitaltmuseum.se/search/?q=vas"])
def test_parse_reference_rejects(text):
    with pytest.raises(DigitaltMuseumError):
        parse_artifact_reference(text)


def test_shown_images_use_documented_addresses():
    assert DigitaltMuseumClient.preview_image_url("abc") == \
        "https://ems.dimu.org/image/abc?dimension=1200x1200"
    assert DigitaltMuseumClient.thumbnail_url("abc") == \
        "https://ems.dimu.org/image/abc?dimension=250x250"
    with pytest.raises(ValueError):
        DigitaltMuseumClient.shown_image_url("abc", "max")


def test_full_image_url_is_max_jpeg():
    url = DigitaltMuseumClient.full_image_url("abc")
    assert url == "https://mm.dimu.org/image/abc?dimension=max&mediaType=image/jpeg"


@responses.activate
def test_get_artifact_caches_and_sends_key():
    responses.get("https://api.dimu.org/api/artifact",
                  json={"unique_id": "021018179726", "images": []})
    client = DigitaltMuseumClient(api_key="k")
    client.get_artifact("021018179726")
    client.get_artifact("021018179726")
    assert len(responses.calls) == 1
    assert "api.key=k" in responses.calls[0].request.url
    assert "mapping=simple_json" in responses.calls[0].request.url


@responses.activate
def test_get_artifact_not_found():
    responses.get("https://api.dimu.org/api/artifact", json={"error": "Not found"}, status=404)
    with pytest.raises(DigitaltMuseumError, match="not found"):
        DigitaltMuseumClient().get_artifact("1234567890")


@responses.activate
def test_download_rejects_html():
    responses.get("https://mm.dimu.org/image/abc", body="<html>", content_type="text/html")
    with pytest.raises(DigitaltMuseumError, match="not an image"):
        DigitaltMuseumClient().download_image("abc")


@responses.activate
def test_get_details_from_full_record():
    responses.get("https://api.dimu.org/api/solr/select",
                  json={"response": {"docs": [{"artifact.uuid": "u-1"}]}})
    responses.get("https://api.dimu.org/artifact/uuid/u-1",
                  json={"measures": [{"measure": 1}], "title": "x", "material": None})
    client = DigitaltMuseumClient(api_key="k")
    assert client.get_details("021026704191") == {"measures": [{"measure": 1}]}


@responses.activate
def test_get_details_failure_is_empty():
    responses.get("https://api.dimu.org/api/solr/select", status=500)
    assert DigitaltMuseumClient(api_key="k").get_details("021026704191") == {}
