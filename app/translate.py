"""English machine translation through MinT, Wikimedia's translation service.

https://translate.wmcloud.org/docs (POST /api/translate). The result is only
a suggestion: the preview shows it next to the original so the user can
correct it before it goes to Commons.
"""
import logging
import re

import requests
from requests.exceptions import RequestException

from app.dm_api import _TTLCache

logger = logging.getLogger(__name__)

DEFAULT_URL = "https://translate.wmcloud.org/api/translate"
# Commons / DiMu language codes -> MinT codes.
MINT_LANGUAGES = {"nb": "no", "nob": "no", "nno": "nn", "swe": "sv"}
MAX_LINE = 2000  # characters per request; longer lines are cut at sentences
BREAK = re.compile(r"\s*<br\s*/?>\s*", re.I)


class MintTranslator:
    def __init__(self, url=DEFAULT_URL, user_agent="Digitalt2Commons/1.0", timeout=15):
        self.url = url
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": user_agent,
                                     "Accept": "application/json"})
        self._cache = _TTLCache(ttl=24 * 3600, maxsize=2048)

    @classmethod
    def from_config(cls, config):
        return cls(url=config.get("MINT_URL") or DEFAULT_URL,
                   user_agent=config.get("USER_AGENT", "Digitalt2Commons/1.0"),
                   timeout=config.get("MINT_TIMEOUT", 15))

    def _request(self, text, source, target):
        key = (source, target, text)
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        try:
            response = self.session.post(self.url, timeout=self.timeout, json={
                "content": text, "format": "text",
                "source_language": source, "target_language": target})
            response.raise_for_status()
            result = (response.json().get("translation") or "").strip()
        except (RequestException, ValueError, AttributeError) as exc:
            logger.warning("MinT translation %s->%s failed: %s", source, target, exc)
            return None
        if result:
            self._cache.set(key, result)
        return result or None

    def translate(self, text, source, target="en"):
        """Translate plain text or wikitext lines joined with <br />.

        Each line is translated on its own (MinT merges line breaks), and the
        breaks are put back. Returns None when the text is empty, already in
        the target language or the service fails."""
        source = MINT_LANGUAGES.get((source or "").lower(), (source or "").lower())
        if not text or not text.strip() or not source or source == target:
            return None
        out = []
        for line in BREAK.split(text.strip()):
            line = line.strip()
            if not line:
                continue
            if not re.search(r"[^\W\d_]", line):  # numbers, dates, signs only
                out.append(line)
                continue
            chunks = _chunks(line)
            translated = [self._request(chunk, source, target) for chunk in chunks]
            if any(t is None for t in translated):
                return None
            out.append(" ".join(translated))
        return "<br />\n".join(out) or None

    def translate_title(self, title, source, target="en"):
        """A title or object name. Single words lose their meaning on their
        own (MinT turns "Vas" into "I'm not going to"), so the title is sent
        with a label ("Titel: Vas" -> "Title: The Vase") and the label is
        taken off again."""
        source = MINT_LANGUAGES.get((source or "").lower(), (source or "").lower())
        title = " ".join((title or "").split())
        if not title or not source or source == target:
            return None
        label = TITLE_LABELS.get(source, "Title")
        result = self._request(f"{label}: {title}", source, target)
        match = re.match(r"\s*\W*\s*(?:title|titel|tittel|name)\s*:\s*(.+)", result or "",
                         re.I | re.S)
        if not match:
            return None
        result = match.group(1).strip()
        if len(title.split()) == 1:  # an object name: "Vase", not "The Vase"
            result = re.sub(r"^(the|an?)\s+(?=\S)", "", result, flags=re.I)
            result = result[:1].upper() + result[1:]
        return result


TITLE_LABELS = {"sv": "Titel", "da": "Titel", "no": "Tittel", "nn": "Tittel",
                "de": "Titel", "fi": "Nimeke"}


def _chunks(line):
    if len(line) <= MAX_LINE:
        return [line]
    chunks, current = [], ""
    for sentence in re.split(r"(?<=[.!?])\s+", line):
        if current and len(current) + len(sentence) + 1 > MAX_LINE:
            chunks.append(current)
            current = ""
        current = f"{current} {sentence}".strip()
    if current:
        chunks.append(current)
    return [c[i:i + MAX_LINE] for c in chunks for i in range(0, len(c), MAX_LINE)]
