"""
Flickr API Client (Fallback Source)

Fetches plant images from Flickr as a secondary image source.
Filters for images with commercial-use-compatible licenses (CC0, CC-BY, CC-BY-SA).

Note: Requires FLICKR_API_KEY environment variable.
"""

import logging
import os
import re
import time
from datetime import datetime, timezone
from typing import Dict, List, Optional, Any

import requests

from .base import BaseImageSource
from ..models import ImageCandidate
from ..config import (
    FLICKR_API_BASE,
    REQUEST_TIMEOUT,
    MAX_RETRIES,
    RETRY_DELAY,
    USER_AGENT,
    SOURCE_PRIORITY,
    LICENSE_URLS,
)

logger = logging.getLogger(__name__)

# Flickr license IDs that allow commercial use
# https://www.flickr.com/services/api/flickr.photos.licenses.getInfo.html
FLICKR_ALLOWED_LICENSES = {
    "4": ("cc-by", "CC BY 2.0"),           # Attribution License
    "5": ("cc-by-sa", "CC BY-SA 2.0"),     # Attribution-ShareAlike License
    "9": ("cc0", "CC0 1.0"),               # Public Domain Dedication (CC0)
    "10": ("cc0", "Public Domain Mark"),   # Public Domain Mark
}

# License IDs to reject (NC = Non-Commercial)
FLICKR_REJECTED_LICENSES = {
    "0": "All Rights Reserved",
    "1": "CC BY-NC-SA 2.0",
    "2": "CC BY-NC 2.0",
    "3": "CC BY-NC-ND 2.0",
    "6": "CC BY-ND 2.0",
}


class FlickrClient(BaseImageSource):
    """
    Client for fetching images from Flickr API.
    
    This is a fallback source used when iNaturalist doesn't have
    enough images for a species.
    
    Requires FLICKR_API_KEY environment variable.
    """
    
    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or os.environ.get("FLICKR_API_KEY")
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": USER_AGENT,
        })
        self._last_request_time = 0.0
    
    @property
    def source_name(self) -> str:
        return "Flickr"
    
    @property
    def priority_rank(self) -> int:
        return SOURCE_PRIORITY.get("Flickr", 2)
    
    @property
    def is_available(self) -> bool:
        """Check if Flickr API is available (has API key)."""
        return bool(self.api_key)
    
    def _rate_limit(self) -> None:
        """Enforce rate limiting between requests."""
        elapsed = time.time() - self._last_request_time
        min_delay = 1.0  # 1 second between requests
        if elapsed < min_delay:
            time.sleep(min_delay - elapsed)
        self._last_request_time = time.time()
    
    def _make_request(
        self,
        method: str,
        params: Optional[Dict[str, Any]] = None
    ) -> Optional[Dict]:
        """
        Make a rate-limited request to the Flickr API.
        
        Args:
            method: Flickr API method name
            params: Additional query parameters
            
        Returns:
            JSON response or None if failed
        """
        if not self.api_key:
            logger.warning("Flickr API key not set, skipping Flickr source")
            return None
        
        base_params = {
            "method": method,
            "api_key": self.api_key,
            "format": "json",
            "nojsoncallback": "1",
        }
        
        if params:
            base_params.update(params)
        
        for attempt in range(MAX_RETRIES):
            try:
                self._rate_limit()
                
                response = self.session.get(
                    FLICKR_API_BASE,
                    params=base_params,
                    timeout=REQUEST_TIMEOUT
                )
                
                if response.status_code == 200:
                    data = response.json()
                    if data.get("stat") == "ok":
                        return data
                    else:
                        logger.error(f"Flickr API error: {data.get('message', 'Unknown error')}")
                        return None
                else:
                    logger.error(f"Flickr HTTP error: {response.status_code}")
                    return None
                    
            except requests.exceptions.Timeout:
                logger.warning(f"Request timeout (attempt {attempt + 1}/{MAX_RETRIES})")
                if attempt < MAX_RETRIES - 1:
                    time.sleep(RETRY_DELAY * (2 ** attempt))
            except requests.exceptions.RequestException as e:
                logger.error(f"Request error: {e}")
                if attempt < MAX_RETRIES - 1:
                    time.sleep(RETRY_DELAY * (2 ** attempt))
        
        return None
    
    def is_license_allowed(self, license_id: str) -> bool:
        """
        Check if a Flickr license ID is allowed for commercial use.
        
        Args:
            license_id: Flickr license ID
            
        Returns:
            True if license allows commercial use
        """
        return str(license_id) in FLICKR_ALLOWED_LICENSES
    
    def _build_photo_url(
        self,
        photo: Dict,
        size: str = "b"  # "b" = large 1024
    ) -> str:
        """
        Build a Flickr photo URL.
        
        Size suffixes:
        - s: small square 75x75
        - q: large square 150x150
        - t: thumbnail 100px
        - m: small 240px
        - n: small 320px
        - z: medium 640px
        - c: medium 800px
        - b: large 1024px
        - o: original (requires extra permissions)
        
        Args:
            photo: Flickr photo object
            size: Size suffix
            
        Returns:
            Photo URL
        """
        server = photo.get("server")
        photo_id = photo.get("id")
        secret = photo.get("secret")
        
        if not all([server, photo_id, secret]):
            return ""
        
        return f"https://live.staticflickr.com/{server}/{photo_id}_{secret}_{size}.jpg"
    
    def fetch_candidates(
        self,
        species_name: str,
        max_candidates: int = 50
    ) -> List[ImageCandidate]:
        """
        Fetch candidate images for a species from Flickr.
        
        Args:
            species_name: Scientific name of the species
            max_candidates: Maximum candidates to return
            
        Returns:
            List of ImageCandidate objects with open licenses
        """
        if not self.is_available:
            logger.info("Flickr API not available (no API key)")
            return []
        
        logger.info(f"Fetching Flickr candidates for: {species_name}")
        
        # Build license string for allowed licenses only
        allowed_license_ids = ",".join(FLICKR_ALLOWED_LICENSES.keys())
        
        # Search for photos
        data = self._make_request("flickr.photos.search", params={
            "text": species_name,
            "tags": species_name.replace(" ", ","),
            "tag_mode": "any",
            "license": allowed_license_ids,
            "content_type": "1",  # Photos only
            "media": "photos",
            "per_page": min(max_candidates, 100),
            "sort": "relevance",
            "extras": "license,owner_name,url_b,url_o",
        })
        
        if not data or "photos" not in data:
            logger.warning(f"No Flickr results for: {species_name}")
            return []
        
        photos = data["photos"].get("photo", [])
        if not photos:
            logger.warning(f"No Flickr photos found for: {species_name}")
            return []
        
        candidates = []
        
        for photo in photos:
            license_id = str(photo.get("license", "0"))
            
            # Verify license is allowed
            if not self.is_license_allowed(license_id):
                continue
            
            license_info = FLICKR_ALLOWED_LICENSES.get(license_id, ("unknown", "Unknown"))
            license_code, license_display = license_info
            
            # Get photo URLs
            photo_url = photo.get("url_b") or self._build_photo_url(photo, "b")
            original_url = photo.get("url_o") or photo_url  # Fallback to large if no original
            
            if not photo_url:
                continue
            
            photo_id = str(photo.get("id", ""))
            owner = photo.get("owner", "")
            owner_name = photo.get("ownername", "Unknown")
            
            # Build source page URL
            source_page_url = f"https://www.flickr.com/photos/{owner}/{photo_id}/"
            photographer_url = f"https://www.flickr.com/people/{owner}/"
            
            # Get license URL
            license_url = LICENSE_URLS.get(license_code, "")
            
            candidate = ImageCandidate(
                source=self.source_name,
                source_priority_rank=self.priority_rank,
                photo_id=photo_id,
                observation_id=None,
                original_image_url=original_url,
                thumbnail_url=photo_url,
                source_page_url=source_page_url,
                photographer_name=owner_name,
                photographer_url=photographer_url,
                license_code=license_code,
                license_url=license_url,
                species_name=species_name,
            )
            
            candidates.append(candidate)
        
        logger.info(f"Found {len(candidates)} Flickr candidates for: {species_name}")
        
        return candidates[:max_candidates]


if __name__ == "__main__":
    # Test the client
    logging.basicConfig(level=logging.INFO)
    
    client = FlickrClient()
    
    if not client.is_available:
        print("Flickr API key not set. Set FLICKR_API_KEY environment variable.")
        print("Example: export FLICKR_API_KEY='your-api-key'")
    else:
        test_species = "Aquilegia canadensis"
        candidates = client.fetch_candidates(test_species, max_candidates=10)
        
        print(f"\nFound {len(candidates)} candidates for {test_species}:")
        for i, c in enumerate(candidates[:5], 1):
            print(f"\n{i}. Photo ID: {c.photo_id}")
            print(f"   URL: {c.original_image_url[:80]}...")
            print(f"   Photographer: {c.photographer_name}")
            print(f"   License: {c.license_code}")
