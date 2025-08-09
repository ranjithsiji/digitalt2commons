import requests
from requests.exceptions import RequestException
from config import Config
from functools import lru_cache
import logging

class DigitaltMuseumClient:
    def __init__(self):
        self.base_url = Config.DM_API_BASE.rstrip('/') + '/'  # Ensure trailing slash
        self.session = requests.Session()
        self.session.headers.update({
            'Accept': 'application/json',
            'User-Agent': 'Digitalt2Commons/1.0 (+https://github.com/your/repo)'
        })
        self.logger = logging.getLogger(__name__)

    def _make_request(self, endpoint, params=None):
        """Generic request handler with error management"""
        url = f"{self.base_url}{endpoint}"
        try:
            response = self.session.get(url, params=params, timeout=10)
            response.raise_for_status()
            return response.json()
        except RequestException as e:
            self.logger.error(f"API request failed to {url}: {str(e)}")
            raise ValueError(f"Could not fetch data from Digitalt Museum: {str(e)}")

    @lru_cache(maxsize=128)  # Cache responses to avoid duplicate requests
    def get_artifact(self, artifact_id):
        """Get artifact data with caching"""
        if not artifact_id.isdigit():
            raise ValueError("Artifact ID must be numeric")
        return self._make_request(f"object/{artifact_id}")

    def get_media(self, media_id):
        """Get media data with validation"""
        media_data = self._make_request(f"media/{media_id}")
        if not media_data.get('variants'):
            raise ValueError("No media variants available")
        return media_data

    def get_best_image_url(self, media_id):
        """Get the highest quality image URL from media data"""
        media = self.get_media(media_id)
        variants = sorted(
            [v for v in media['variants'] if v['contentType'].startswith('image/')],
            key=lambda x: x.get('width', 0),
            reverse=True
        )
        if not variants:
            raise ValueError("No image variants found")
        return variants[0]['url']