from urllib.parse import parse_qs, urlparse

import responses

from app.dm_api import solr_query
from tests.conftest import PD_PHOTO

SOLR = "https://api.dimu.org/api/solr/select"
API = "https://api.dimu.org/api/artifact"

DOCS = {"response": {"numFound": 30, "docs": [
    {"artifact.uniqueId": "021026704191", "artifact.ingress.title": "Glasskulptur",
     "identifier.id": "M 48749", "identifier.owner": "S-KPS", "artifact.type": "Thing",
     "artifact.ingress.license": ["CC by"], "artifact.defaultMediaIdentifier": "022yi14fL7WQ",
     "artifact.pictureCount": 2},
    {"artifact.uniqueId": "011023775513", "artifact.ingress.title": "Konserveringsburk",
     "identifier.owner": "S-NM", "artifact.ingress.license": ["CC by-nc-nd"]}]},
    "facet_counts": {"facet_fields": {"artifact.type": ["Thing", 25, "Photograph", 5, "Story", 0],
                                      "identifier.owner": ["S-KPS", 20, "S-NM", 10]}}}


def test_solr_query_escapes():
    assert solr_query("") == "*:*"
    assert solr_query('kosta "glass vase"') == 'kosta AND "glass vase"'
    assert solr_query("a:b (c) -d") == r"a\:b AND \(c\) AND \-d"
    assert solr_query('odd "quote') == r'odd AND \"quote'


@responses.activate
def test_search_page(client):
    responses.get(SOLR, json=DOCS)
    page = client.get("/search?q=kosta&country=se&type=Thing").data.decode()
    assert "Glasskulptur" in page and "/preview/021026704191" in page
    assert "by-nc-nd" in page and "30</strong> objects" in page
    params = parse_qs(urlparse(responses.calls[0].request.url).query)
    assert params["q"] == ["kosta"]
    fq = params["fq"]
    assert "identifier.owner:S-*" in fq and 'artifact.type:"Thing"' in fq
    assert any(f.startswith("artifact.ingress.license:(") for f in fq)


@responses.activate
def test_search_all_licenses(client):
    responses.get(SOLR, json=DOCS)
    client.get("/search?q=kosta&free=0&page=2")
    params = parse_qs(urlparse(responses.calls[0].request.url).query)
    assert not any(f.startswith("artifact.ingress.license") for f in params["fq"])
    assert params["start"] == ["24"]


@responses.activate
def test_search_with_a_link_opens_the_preview(client):
    responses.get(API, json=PD_PHOTO)
    r = client.get("/search?q=https://digitaltmuseum.se/021018179726/bogserbaten")
    assert r.status_code == 302 and r.location.endswith("/preview/021018179726")


def test_empty_search_and_home(client):
    assert b"Type a few words" in client.get("/search").data
    home = client.get("/").data.decode()
    assert 'action="/search"' in home and 'action="/process"' in home
