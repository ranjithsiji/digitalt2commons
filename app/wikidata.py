"""Find the Wikidata item of a DigitaltMuseum object.

Many museum objects already have an item with DigitaltMuseum ID (P7847)
= the object's unique id. {{Artwork |wikidata=}} then shows the item's
artist, title, date and collection, and structured data can say the
file depicts it.
"""
import logging
import re

import requests
from requests.exceptions import RequestException

from app.dm_api import _TTLCache

logger = logging.getLogger(__name__)

API = "https://www.wikidata.org/w/api.php"
_cache = _TTLCache(ttl=6 * 3600, maxsize=1024)
_MISSING = ""


def item_for_dimu_id(unique_id, user_agent, timeout=10):
    """The Q-id of the item with P7847 = unique_id, or None."""
    if not re.fullmatch(r"\d{6,16}", str(unique_id or "")):
        return None
    cached = _cache.get(unique_id)
    if cached is not None:
        return cached or None
    try:
        response = requests.get(API, timeout=timeout, headers={"User-Agent": user_agent}, params={
            "action": "query", "list": "search", "srsearch": f"haswbstatement:P7847={unique_id}",
            "srnamespace": 0, "srlimit": 2, "format": "json", "formatversion": 2})
        response.raise_for_status()
        hits = [h["title"] for h in response.json()["query"]["search"]]
    except (RequestException, ValueError, KeyError, TypeError) as exc:
        logger.warning("Wikidata lookup for %s failed: %s", unique_id, exc)
        return None  # not cached: try again next time
    # Two items for one object would be a Wikidata problem; use neither.
    qid = hits[0] if len(hits) == 1 and re.fullmatch(r"Q\d+", hits[0]) else _MISSING
    _cache.set(unique_id, qid)
    return qid or None
