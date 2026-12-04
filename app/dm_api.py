"""Client for the DigitaltMuseum (DiMu) public API.

API docs: https://api.dimu.org/doc/public_api.html
"""
import logging
import re
import threading
import time
from urllib.parse import urlparse

import requests
from requests.exceptions import RequestException

logger = logging.getLogger(__name__)

# Images shown on our pages use the image server and sizes that the API
# documentation describes (https://api.dimu.org/doc/public_api.html,
# "Bilde for objektet"): ems.dimu.org/image/<id>?dimension=<size>.
SHOWN_IMAGE_BASE = "https://ems.dimu.org/image"
SHOWN_DIMENSIONS = ("57x57-crop", "145x105", "167x167", "174x156-crop", "250x250", "400x400",
                    "600x380", "600x600", "720x480", "800x800", "1200x1200")
# The upload itself fetches the largest image on the server side
# (``dimension=max``, as JPEG). The documentation does not describe that
# address, so it is never shown as a link: not on our pages, not on Commons.
IMAGE_BASE = "https://mm.dimu.org/image"

DM_HOSTS = ("digitaltmuseum.org", "digitaltmuseum.no", "digitaltmuseum.se")

# Unique ids ("dimu codes") are long digit strings, e.g. 021018179726.
UNIQUE_ID_RE = re.compile(r"^\d{9,}$")
UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)


# artifact.ingress.license values (Solr) of licenses Commons accepts. The
# index has several spellings of the same license.
FREE_LICENSE_VALUES = ("CC by", "CC by-sa", "CC pdm", "CC CC0 1.0", "CC CC0", "CC PDM",
                       "CC BY-SA", "CC CC BY-SA", "CC BY", "CC cc0")

_SOLR_SPECIAL = re.compile(r'([+\-!(){}\[\]^"~*?:\\/]|&&|\|\|)')


def solr_escape(text):
    return _SOLR_SPECIAL.sub(r"\\\1", text)


def solr_query(text):
    """Free text from a search box as a Solr query: every word must match.
    Balanced double quotes keep a phrase; all other syntax is escaped."""
    text = " ".join((text or "").split())
    if not text:
        return "*:*"
    parts = re.split(r'("[^"]+")', text) if text.count('"') % 2 == 0 else [text]
    out = []
    for part in parts:
        if part.startswith('"') and part.endswith('"') and len(part) > 2:
            out.append('"' + solr_escape(part[1:-1]) + '"')
        else:
            out.extend(solr_escape(w) for w in part.split())
    return " AND ".join(w for w in out if w) or "*:*"


class DigitaltMuseumError(ValueError):
    """Raised when an artifact cannot be found or fetched."""


def parse_artifact_reference(text):
    """Turn user input into ``("unique_id", value)`` or ``("uuid", value)``.

    Accepts:
      * https://digitaltmuseum.se/021018179726/bogserbaten-simson
      * https://digitaltmuseum.no/mh/011023290718/limklemme (museum sub-sites)
      * https://digitaltmuseum.org/011023290718
      * a bare unique id (021018179726) or artifact UUID
    """
    text = (text or "").strip()
    if not text:
        raise DigitaltMuseumError("Please enter a DigitaltMuseum URL or object id.")

    if UNIQUE_ID_RE.match(text):
        return "unique_id", text
    if UUID_RE.match(text):
        return "uuid", text.lower()

    if "://" not in text:
        text = "https://" + text
    parsed = urlparse(text)
    host = (parsed.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    if host not in DM_HOSTS:
        raise DigitaltMuseumError(
            "This does not look like a DigitaltMuseum link "
            "(expected digitaltmuseum.org, .no or .se)."
        )

    for segment in parsed.path.split("/"):
        if UNIQUE_ID_RE.match(segment):
            return "unique_id", segment
        if UUID_RE.match(segment):
            return "uuid", segment.lower()

    raise DigitaltMuseumError(
        "Could not find an object id in the URL. Open the object page on "
        "DigitaltMuseum and copy its address (it contains a long number, "
        "e.g. https://digitaltmuseum.se/021018179726/...)."
    )


class _TTLCache:
    """Tiny thread-safe TTL cache (lru_cache cannot expire or skip errors)."""

    def __init__(self, ttl=3600, maxsize=256):
        self.ttl, self.maxsize = ttl, maxsize
        self._data = {}
        self._lock = threading.Lock()

    def get(self, key):
        with self._lock:
            item = self._data.get(key)
            if item and item[0] > time.time():
                return item[1]
            self._data.pop(key, None)
            return None

    def set(self, key, value):
        with self._lock:
            if len(self._data) >= self.maxsize:
                self._data.pop(next(iter(self._data)))
            self._data[key] = (time.time() + self.ttl, value)


class DigitaltMuseumClient:
    def __init__(self, base_url="https://api.dimu.org/api", api_key="demo",
                 timeout=15, user_agent="Digitalt2Commons/1.0"):
        self.base_url = base_url.rstrip("/") + "/"
        self.api_key = api_key or "demo"
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({"Accept": "application/json",
                                     "User-Agent": user_agent})
        self._cache = _TTLCache()

    @classmethod
    def from_config(cls, config):
        return cls(
            base_url=config.get("DM_API_BASE", "https://api.dimu.org/api"),
            api_key=config.get("DM_API_KEY", "demo"),
            timeout=config.get("DM_API_TIMEOUT", 15),
            user_agent=config.get("USER_AGENT", "Digitalt2Commons/1.0"),
        )

    # -- low level -----------------------------------------------------
    def _get_json(self, url, params=None):
        params = dict(params or {})
        params["api.key"] = self.api_key
        try:
            response = self.session.get(url, params=params, timeout=self.timeout)
        except RequestException as exc:
            logger.error("DigitaltMuseum request to %s failed: %s", url, exc)
            raise DigitaltMuseumError(
                f"Could not reach DigitaltMuseum: {exc}") from exc
        if response.status_code == 404:
            raise DigitaltMuseumError("Object not found on DigitaltMuseum.")
        if not response.ok:
            raise DigitaltMuseumError(
                f"DigitaltMuseum API returned HTTP {response.status_code}.")
        try:
            return response.json()
        except ValueError as exc:
            raise DigitaltMuseumError(
                "DigitaltMuseum API returned invalid JSON.") from exc

    # -- artifacts -----------------------------------------------------
    def get_artifact(self, unique_id):
        """Fetch an artifact (``simple_json`` mapping) by its unique id."""
        key = ("artifact", unique_id)
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        data = self._get_json(self.base_url + "artifact",
                              {"unique_id": unique_id, "mapping": "simple_json"})
        if not isinstance(data, dict) or data.get("error"):
            raise DigitaltMuseumError("Object not found on DigitaltMuseum.")
        self._cache.set(key, data)
        return data

    def get_artifact_full(self, uuid):
        """Fetch the full (non-simplified) artifact record by UUID."""
        key = ("full", uuid)
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        url = self.base_url.replace("/api/", "/") + f"artifact/uuid/{uuid}"
        data = self._get_json(url)
        self._cache.set(key, data)
        return data

    def unique_id_for_uuid(self, uuid):
        result = self.search(f'artifact.uuid:"{uuid}"', rows=1, has_pictures=False)
        docs = result.get("response", {}).get("docs", [])
        if not docs:
            raise DigitaltMuseumError("Object not found on DigitaltMuseum.")
        return docs[0]["artifact.uniqueId"]

    def uuid_for_unique_id(self, unique_id):
        result = self.search(f"artifact.uniqueId:{unique_id}", rows=1, has_pictures=False)
        docs = result.get("response", {}).get("docs", [])
        return docs[0].get("artifact.uuid") if docs else None

    def get_details(self, unique_id):
        """The parts of the full record that ``simple_json`` leaves out
        (measures, materials, techniques, inscriptions, titles, license notes,
        events with dates and life years), or ``{}`` when it
        cannot be fetched: the upload works without it."""
        key = ("details", unique_id)
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        try:
            uuid = self.uuid_for_unique_id(unique_id)
            full = self.get_artifact_full(uuid) if uuid else {}
        except DigitaltMuseumError as exc:
            logger.warning("No full record for %s: %s", unique_id, exc)
            return {}
        fields = ("measures", "material", "technique", "inscriptions", "titles",
                  "licenses", "eventWrap", "uuid")
        details = {k: full.get(k) for k in fields if full.get(k)}
        self._cache.set(key, details)
        return details

    def get_artifact_by_reference(self, text):
        """Resolve a URL/id typed by the user and return the artifact."""
        kind, value = parse_artifact_reference(text)
        if kind == "uuid":
            value = self.unique_id_for_uuid(value)
        return self.get_artifact(value)

    def search(self, query, owners=None, has_pictures=True, artifact_type=None,
               rows=20, start=0):
        """Solr search. ``fq`` is sent as repeated query parameters."""
        fq = []
        if owners:
            fq.append("(" + " OR ".join(
                f'identifier.owner:"{o}"' for o in owners) + ")")
        if has_pictures:
            fq.append("artifact.hasPictures:true")
        if artifact_type:
            fq.append(f'artifact.type:"{artifact_type}"')
        params = {"q": query or "*", "wt": "json", "rows": rows, "start": start}
        if fq:
            params["fq"] = fq
        return self._get_json(self.base_url + "solr/select", params)

    def search_artifacts(self, text, page=1, rows=24, free_only=True, country=None,
                         artifact_type=None, owner=None):
        """Search for objects with pictures, for the search page.

        Returns ``{"total", "page", "rows", "items": [...], "facets": {...}}``;
        each item has unique_id, title, owner, type, license, media_id, ...
        """
        page = max(1, int(page or 1))
        rows = max(1, min(int(rows or 24), 100))
        fq = ["artifact.hasPictures:true"]
        if free_only:
            fq.append("artifact.ingress.license:(" + " OR ".join(
                f'"{v}"' for v in FREE_LICENSE_VALUES) + ")")
        if country == "se":
            fq.append("identifier.owner:S-*")
        elif country == "no":
            fq.append("-identifier.owner:S-*")
        if artifact_type:
            fq.append(f'artifact.type:"{solr_escape(artifact_type)}"')
        if owner:
            fq.append(f'identifier.owner:"{solr_escape(owner)}"')
        params = {"q": solr_query(text), "wt": "json", "rows": rows,
                  "start": (page - 1) * rows, "fq": fq, "facet": "true",
                  "facet.field": ["artifact.type", "identifier.owner"],
                  "facet.mincount": 1, "facet.limit": 40}
        data = self._get_json(self.base_url + "solr/select", params)
        response = data.get("response") or {}
        items = []
        for doc in response.get("docs") or []:
            licenses = doc.get("artifact.ingress.license") or []
            items.append({
                "unique_id": doc.get("artifact.uniqueId"),
                "title": doc.get("artifact.ingress.title") or doc.get("identifier.id"),
                "identifier": doc.get("identifier.id"),
                "owner": doc.get("identifier.owner"),
                "type": doc.get("artifact.type"),
                "producer": doc.get("artifact.ingress.producer"),
                "place": doc.get("artifact.ingress.production.place"),
                "year": doc.get("artifact.ingress.production.fromYear"),
                "license": licenses[0] if licenses else None,
                "free": any(v in FREE_LICENSE_VALUES for v in licenses),
                "media_id": doc.get("artifact.defaultMediaIdentifier"),
                "picture_count": doc.get("artifact.pictureCount") or 0,
                "dimension": doc.get("artifact.defaultPictureDimension"),
            })
        facets = {}
        for field, values in ((data.get("facet_counts") or {}).get("facet_fields") or {}).items():
            facets[field] = [(values[i], values[i + 1]) for i in range(0, len(values) - 1, 2)
                             if values[i + 1]]
        return {"total": response.get("numFound", 0), "page": page, "rows": rows,
                "items": [i for i in items if i["unique_id"]], "facets": facets}

    def get_owners(self):
        return self._get_json(self.base_url + "owners")

    # -- images --------------------------------------------------------
    @staticmethod
    def image_url(media_id, dimension="max", jpeg=True):
        url = f"{IMAGE_BASE}/{media_id}?dimension={dimension}"
        if jpeg:
            url += "&mediaType=image/jpeg"
        return url

    @classmethod
    def full_image_url(cls, media_id):
        """URL of the highest available resolution, as JPEG. Only for
        download_image(): not documented, so never shown to anyone."""
        return cls.image_url(media_id, "max")

    @staticmethod
    def shown_image_url(media_id, dimension="1200x1200"):
        """A documented image address, for images shown on our pages."""
        if dimension not in SHOWN_DIMENSIONS:
            raise ValueError(f"Not a documented image size: {dimension}")
        return f"{SHOWN_IMAGE_BASE}/{media_id}?dimension={dimension}"

    @classmethod
    def preview_image_url(cls, media_id):
        return cls.shown_image_url(media_id, "1200x1200")

    @classmethod
    def thumbnail_url(cls, media_id):
        return cls.shown_image_url(media_id, "250x250")

    def download_image(self, media_id, max_bytes=100 * 1024 * 1024):
        """Download the full-resolution JPEG. Returns ``(bytes, content_type)``."""
        url = self.full_image_url(media_id)
        try:
            response = requests.get(
                url, timeout=max(self.timeout, 60), stream=True,
                headers={"User-Agent": self.session.headers["User-Agent"]})
            response.raise_for_status()
        except RequestException as exc:
            raise DigitaltMuseumError(f"Could not download image: {exc}") from exc

        content_type = response.headers.get("Content-Type", "").split(";")[0]
        if not content_type.startswith("image/"):
            raise DigitaltMuseumError(
                f"Image server returned {content_type or 'no content type'}, "
                "not an image.")
        chunks, size = [], 0
        for chunk in response.iter_content(1024 * 256):
            size += len(chunk)
            if size > max_bytes:
                raise DigitaltMuseumError("Image is larger than the upload limit.")
            chunks.append(chunk)
        data = b"".join(chunks)
        if not data:
            raise DigitaltMuseumError("Image server returned an empty file.")
        return data, content_type
