"""Small file-based store for upload drafts.

Wikitext and file names can be larger than Flask's 4 KB cookie session, and a
draft must survive the round trip through Commons OAuth, so drafts are kept
on disk and only their random id goes in the session.
"""
import json
import os
import secrets
import time

MAX_AGE = 24 * 3600


class DraftStore:
    def __init__(self, directory):
        self.directory = directory
        os.makedirs(directory, exist_ok=True)

    def _path(self, draft_id):
        if not draft_id or not draft_id.isalnum():
            return None
        return os.path.join(self.directory, f"{draft_id}.json")

    def save(self, data, draft_id=None):
        self.cleanup()
        draft_id = draft_id if self._path(draft_id) else secrets.token_hex(16)
        with open(self._path(draft_id), "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False)
        return draft_id

    def load(self, draft_id):
        path = self._path(draft_id)
        if not path or not os.path.exists(path):
            return None
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)

    def delete(self, draft_id):
        path = self._path(draft_id)
        if path and os.path.exists(path):
            os.remove(path)

    def cleanup(self):
        now = time.time()
        for name in os.listdir(self.directory):
            path = os.path.join(self.directory, name)
            try:
                if now - os.path.getmtime(path) > MAX_AGE:
                    os.remove(path)
            except OSError:
                pass
