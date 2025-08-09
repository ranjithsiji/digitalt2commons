import requests
from requests.exceptions import RequestException
from config import Config
from functools import lru_cache
import logging
from urllib.parse import urlencode

class DigitaltMuseumClient:
    def __init__(self):
        self.base_url = Config.DM_API_BASE.rstrip('/') + '/'
        self.api_key = Config.DM_API_KEY or 'demo'  # Fallback to demo key
        self.session = requests.Session()
        self.session.headers.update({
            'Accept': 'application/json',
            'User-Agent': 'Digitalt2Commons/1.0'
        })
        self.logger = logging.getLogger(__name__)

    def _make_request(self, endpoint, params=None):
        """Generic request handler with API key injection"""
        params = params or {}
        params['api.key'] = self.api_key
        
        url = f"{self.base_url}{endpoint}"
        try:
            response = self.session.get(url, params=params, timeout=10)
            response.raise_for_status()
            return response.json()
        except RequestException as e:
            self.logger.error(f"API request failed to {url}: {str(e)}")
            raise ValueError(f"Could not fetch data from Digitalt Museum: {str(e)}")

    def get_owners(self, country='no'):
        """Get list of museums/collections for a country"""
        return self._make_request('owners', {'country': country})

    @lru_cache(maxsize=128)
    def search_artifacts(self, query, owners=None, has_pictures=True, artifact_type=None):
        """Search artifacts with Solr query"""
        params = {
            'q': query,
            'wt': 'json',
            'fq': []
        }

        if owners:
            owners_filter = " OR ".join([f"identifier.owner:{owner}" for owner in owners])
            params['fq'].append(f"({owners_filter})")

        if has_pictures:
            params['fq'].append("artifact.hasPictures:true")

        if artifact_type:
            params['fq'].append(f"artifact.type:{artifact_type}")

        # Convert fq list to string
        params['fq'] = "&fq=".join(params['fq'])

        return self._make_request('solr/select', params)

    @lru_cache(maxsize=128)
    def get_artifact(self, owner=None, identifier=None, unique_id=None, mapping='simple_json'):
        """Get detailed artifact information"""
        params = {'mapping': mapping}
        if unique_id:
            params['unique_id'] = unique_id
        elif owner and identifier:
            params['owner'] = owner
            params['identifier'] = identifier
        else:
            raise ValueError("Must provide either owner+identifier or unique_id")

        return self._make_request('artifact', params)

    def get_media_url(self, media_id, dimension='1200x1200'):
        """Get URL for media with specified dimensions"""
        valid_dimensions = {
            'thumbnail': '145x105',
            'small': '250x250',
            'medium': '600x600', 
            'large': '1200x1200',
            'cropped': '174x156-crop'
        }
        
        dimension = valid_dimensions.get(dimension, dimension)
        return f"https://mm.dimu.org/image/{media_id}?dimension={dimension}"

    def get_best_image_url(self, media_id):
        """Get the highest available resolution image URL"""
        # Try large first, fall back to smaller sizes
        for dimension in ['1200x1200', '800x800', '600x600', '250x250']:
            url = self.get_media_url(media_id, dimension)
            if self._check_image_exists(url):
                return url
        return self.get_media_url(media_id, '250x250')  # Fallback to smallest

    def _check_image_exists(self, url):
        """Check if image exists without downloading the whole file"""
        try:
            response = requests.head(url, timeout=5, allow_redirects=True)
            return response.status_code == 200
        except RequestException:
            return False

    def get_artifact_by_url(self, url):
        """Extract and fetch artifact from Digitalt Museum URL"""
        # Extract owner and identifier from URL
        match = re.search(r'digitaltmuseum\.se/(\d+)/([^/]+)', url)
        if not match:
            raise ValueError("Invalid Digitalt Museum URL format")
        
        identifier = match.group(1)
        # Some URLs have owner prefix like NF-12345
        if '-' in identifier:
            owner, identifier = identifier.split('-', 1)
        else:
            # Try to determine owner from common patterns
            owner = self._guess_owner(identifier)
        
        return self.get_artifact(owner=owner, identifier=identifier)

    def _guess_owner(self, identifier):
        """Attempt to determine owner from identifier patterns"""
        # Common Norwegian museum prefixes
        norwegian_prefixes = {
            'NF': 'Norsk Folkemuseum',
            'UM': 'Universitetsmuseet Bergen',
            'TM': 'Teknisk Museum',
            'KHM': 'Kulturhistorisk museum'
        }
        
        # Check if identifier starts with known prefixes
        for prefix in norwegian_prefixes:
            if identifier.startswith(prefix):
                return prefix
                
        # Default fallback
        return 'UNKNOWN'