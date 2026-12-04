"""Wikimedia Commons login (MediaWiki OAuth 2.0) and upload.

OAuth 2 on Wikimedia: https://api.wikimedia.org/wiki/Authentication#OAuth_2.0
Register a consumer at
https://meta.wikimedia.org/wiki/Special:OAuthConsumerRegistration/propose/oauth2
with grants "Basic rights", "Upload new files" and "Edit existing pages"
(the last one is needed for structured data), and the callback URL
``http://localhost:5000/wikicallback`` (or your deployed URL).
"""
import base64
import hashlib
import json
import logging
import secrets
import time
from urllib.parse import urlencode

import requests

logger = logging.getLogger(__name__)


class CommonsError(Exception):
    """An error reported by the Commons API or the OAuth handshake."""


class AuthExpired(CommonsError):
    """The access token is no longer valid and could not be refreshed."""


def _pkce_pair():
    verifier = secrets.token_urlsafe(64)[:96]
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


class WikimediaUploader:
    def __init__(self, config, token=None):
        """``token`` is the dict stored in the session (see ``token_from_response``)."""
        oauth = config["WIKIMEDIA_OAUTH"]
        self.client_id = oauth.get("client_id")
        self.client_secret = oauth.get("client_secret")
        self.callback = oauth.get("callback_url")
        self.oauth_base = oauth.get("oauth_url",
                                    "https://commons.wikimedia.org/w/rest.php/oauth2").rstrip("/")
        self.api_url = oauth.get("api_url", "https://commons.wikimedia.org/w/api.php")
        self.scopes = oauth.get("scopes")
        self.user_agent = config.get("USER_AGENT", "Digitalt2Commons/1.0")
        self.timeout = 120
        self.token = token
        self.token_changed = False  # set when a refresh happened; caller saves it

    def _require_client(self):
        if not self.client_id or not self.client_secret:
            raise CommonsError(
                "Wikimedia OAuth is not configured: set WIKIMEDIA_CLIENT_ID and "
                "WIKIMEDIA_CLIENT_SECRET in .env (an OAuth 2.0 consumer).")

    # -- OAuth 2 authorization-code flow ---------------------------------
    def authorization_url(self):
        """Returns (url, state, code_verifier); keep state and verifier in the session."""
        self._require_client()
        state = secrets.token_urlsafe(24)
        verifier, challenge = _pkce_pair()
        params = {"response_type": "code", "client_id": self.client_id,
                  "state": state, "code_challenge": challenge,
                  "code_challenge_method": "S256"}
        if self.callback:
            params["redirect_uri"] = self.callback
        if self.scopes:
            params["scope"] = self.scopes
        return f"{self.oauth_base}/authorize?{urlencode(params)}", state, verifier

    def _token_request(self, data):
        self._require_client()
        data = {**data, "client_id": self.client_id, "client_secret": self.client_secret}
        try:
            r = requests.post(f"{self.oauth_base}/access_token", data=data, timeout=30,
                              headers={"User-Agent": self.user_agent})
            body = r.json()
        except (requests.RequestException, ValueError) as exc:
            raise CommonsError(f"OAuth token request failed: {exc}") from exc
        if not r.ok or "access_token" not in body:
            msg = body.get("message") or body.get("error_description") or body.get("error")
            raise CommonsError(f"OAuth token request failed: {msg or r.status_code}")
        return {"access_token": body["access_token"],
                "refresh_token": body.get("refresh_token"),
                "expires_at": time.time() + int(body.get("expires_in", 14400)) - 60}

    def fetch_token(self, code, code_verifier):
        data = {"grant_type": "authorization_code", "code": code,
                "code_verifier": code_verifier}
        if self.callback:
            data["redirect_uri"] = self.callback
        self.token = self._token_request(data)
        return self.token

    def refresh(self):
        if not self.token or not self.token.get("refresh_token"):
            raise AuthExpired("Your Commons login has expired. Please log in again.")
        try:
            self.token = self._token_request({"grant_type": "refresh_token",
                                              "refresh_token": self.token["refresh_token"]})
        except CommonsError as exc:
            raise AuthExpired("Your Commons login has expired. Please log in again.") from exc
        self.token_changed = True
        return self.token

    def get_profile(self):
        """The Wikimedia OAuth profile: ``sub`` (global user id), ``username``,
        ``blocked``, ``groups`` and so on."""
        try:
            r = requests.get(f"{self.oauth_base}/resource/profile", timeout=30,
                             headers=self._headers())
            r.raise_for_status()
            return r.json()
        except (requests.RequestException, ValueError) as exc:
            raise CommonsError(f"Could not read your Wikimedia profile: {exc}") from exc

    def get_username(self):
        return self.get_profile().get("username")

    # -- Action API --------------------------------------------------------
    def _headers(self):
        if not self.token:
            raise AuthExpired("Not logged in to Commons.")
        if self.token.get("expires_at", 0) < time.time():
            self.refresh()
        return {"User-Agent": self.user_agent,
                "Authorization": f"Bearer {self.token['access_token']}"}

    def _api(self, method, params, files=None, _retry=True):
        params = {**params, "format": "json", "formatversion": "2"}
        try:
            if method == "GET":
                r = requests.get(self.api_url, params=params, headers=self._headers(),
                                 timeout=self.timeout)
            else:
                r = requests.post(self.api_url, data=params, files=files,
                                  headers=self._headers(), timeout=self.timeout)
            if r.status_code == 401 and _retry:
                self.refresh()
                return self._api(method, params, files, _retry=False)
            r.raise_for_status()
            result = r.json()
        except (requests.RequestException, ValueError) as exc:
            raise CommonsError(f"Commons API request failed: {exc}") from exc
        if "error" in result:
            err = result["error"]
            code = err.get("code", "")
            if code.startswith("mwoauth") and _retry:
                self.refresh()
                return self._api(method, params, files, _retry=False)
            if code.startswith("mwoauth") or code in ("notloggedin", "badtoken"):
                raise AuthExpired(f"{code}: {err.get('info')}")
            raise CommonsError(f"{code}: {err.get('info')}")
        return result

    def get_csrf_token(self):
        result = self._api("GET", {"action": "query", "meta": "tokens", "type": "csrf"})
        token = result.get("query", {}).get("tokens", {}).get("csrftoken")
        if not token or token == "+\\":
            raise AuthExpired("Could not get an edit token (are you logged in?).")
        return token

    @staticmethod
    def _anon_query(params, user_agent):
        r = requests.get("https://commons.wikimedia.org/w/api.php",
                         params={**params, "action": "query", "format": "json",
                                 "formatversion": "2"},
                         timeout=15, headers={"User-Agent": user_agent})
        return r.json().get("query", {})

    @classmethod
    def file_exists(cls, filename, user_agent="Digitalt2Commons/1.0"):
        """Whether File:<filename> already exists on Commons."""
        try:
            pages = cls._anon_query({"titles": f"File:{filename}"}, user_agent).get("pages", [])
            return bool(pages) and not pages[0].get("missing", False) \
                and not pages[0].get("invalid", False)
        except (requests.RequestException, ValueError):
            return False

    @classmethod
    def find_duplicates(cls, sha1, user_agent="Digitalt2Commons/1.0"):
        """Files on Commons with exactly the same content."""
        try:
            images = cls._anon_query({"list": "allimages", "aisha1": sha1},
                                     user_agent).get("allimages", [])
            return [i["name"] for i in images]
        except (requests.RequestException, ValueError):
            return []

    def upload(self, filename, file_bytes, text, comment, ignore_warnings=False,
               content_type="image/jpeg"):
        """Upload a new file. Returns the API ``upload`` dict, whose ``result``
        is ``Success`` or ``Warning`` (then ``warnings`` says why)."""
        params = {"action": "upload", "filename": filename, "text": text,
                  "comment": comment, "token": self.get_csrf_token()}
        if ignore_warnings:
            params["ignorewarnings"] = "1"
        result = self._api("POST", params,
                           files={"file": (filename, file_bytes, content_type)})
        upload = result.get("upload") or {}
        if upload.get("result") not in ("Success", "Warning"):
            raise CommonsError(f"Unexpected upload response: {json.dumps(result)[:500]}")
        return upload

    def add_structured_data(self, filename, structured_data):
        """Add the caption and statements to an uploaded file.

        Returns None when it worked, else a message for the user: the file
        is already uploaded, so this never raises. When Commons refuses the
        statements, the caption is tried on its own.
        """
        if not structured_data or not (structured_data.get("claims")
                                       or structured_data.get("labels")):
            return None

        def edit(data):
            try:
                self._api("POST", {
                    "action": "wbeditentity", "site": "commonswiki",
                    "title": f"File:{filename}",
                    "data": json.dumps(data, ensure_ascii=False),
                    "summary": "Caption and structured data from DigitaltMuseum",
                    "token": self.get_csrf_token()})
            except CommonsError as exc:
                logger.warning("Structured data for %s failed: %s", filename, exc)
                text = str(exc)
                if text.startswith(("permissiondenied", "badaccess", "mwoauth")) \
                        or isinstance(exc, AuthExpired):
                    return ("Commons did not allow adding the caption and structured "
                            "data. Log out and log in again so the app gets the "
                            "\"edit existing pages\" grant.")
                return text
            return None

        problem = edit(structured_data)
        if problem and structured_data.get("labels") and structured_data.get("claims"):
            if edit({"labels": structured_data["labels"]}) is None:
                return f"The caption was added, but not the other structured data: {problem}"
        return problem
