"""
Missouri Botanical Garden (Tropicos) API Client

Fetches plant images from the Tropicos database maintained by
Missouri Botanical Garden.

Note: Requires TROPICOS_API_KEY environment variable.
API Documentation: http://services.tropicos.org/help
"""

import logging
import re
import time
from datetime import datetime, timezone
from typing import Dict, List, Optional, Any

import requests

from .base import BaseImageSource
from ..models import ImageCandidate
from ..config import (
    REQUEST_TIMEOUT,
    MAX_RETRIES,
    RETRY_DELAY,
    USER_AGENT,
    SOURCE_PRIORITY,
    LICENSE_URLS,
)

logger = logging.getLogger(__name__)

# Tropicos API base URL
TROPICOS_API_BASE = "http://services.tropicos.org"

# Allowed licenses for commercial use
# Note: Most Tropicos images are CC-BY-NC-SA which is NOT commercial-use
# We include them here but they may be filtered out by strict license checks
TROPICOS_ALLOWED_LICENSES = {
    "cc0": "CC0 1.0",
    "cc-by": "CC BY",
    "cc-by-sa": "CC BY-SA",
    # MBG may have some images with broader permissions
    "public domain": "Public Domain",
}

# License URL patterns to detect
LICENSE_PATTERNS = {
    "cc0": ["cc0", "publicdomain/zero"],
    "cc-by-sa": ["by-sa"],  # Must check before cc-by
    "cc-by-nc-sa": ["by-nc-sa"],
    "cc-by-nc": ["by-nc"],
    "cc-by": ["by/"],
}


class TropicosClient(BaseImageSource):
    """
    Client for fetching images from Missouri Botanical Garden's Tropicos API.
    
    Uses the Tropicos API to:
    1. Search for species by name
    2. Get images associated with the species
    3. Filter by license and image type
    """
    
    def __init__(self, api_key: str):
        """
        Initialize the client.
        
        Args:
            api_key: Tropicos API key
        """
        self.api_key = api_key
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": USER_AGENT,
        })
        self._last_request_time = 0.0
    
    @property
    def source_name(self) -> str:
        return "Missouri Botanical Garden"
    
    @property
    def priority_rank(self) -> int:
        return SOURCE_PRIORITY.get("Missouri Botanical Garden", 4)
    
    @property
    def is_available(self) -> bool:
        """Check if API is available."""
        return bool(self.api_key)
    
    def _rate_limit(self) -> None:
        """Enforce rate limiting between requests."""
        elapsed = time.time() - self._last_request_time
        min_delay = 0.5  # 500ms between requests
        if elapsed < min_delay:
            time.sleep(min_delay - elapsed)
        self._last_request_time = time.time()
    
    def _make_request(
        self,
        endpoint: str,
        params: Optional[Dict[str, Any]] = None
    ) -> Optional[Any]:
        """
        Make a rate-limited request to the Tropicos API.
        
        Args:
            endpoint: API endpoint path
            params: Query parameters
            
        Returns:
            JSON response or None if failed
        """
        url = f"{TROPICOS_API_BASE}/{endpoint}"
        
        base_params = {
            "apikey": self.api_key,
            "format": "json",
        }
        if params:
            base_params.update(params)
        
        for attempt in range(MAX_RETRIES):
            try:
                self._rate_limit()
                
                response = self.session.get(
                    url,
                    params=base_params,
                    timeout=REQUEST_TIMEOUT
                )
                
                if response.status_code == 200:
                    return response.json()
                else:
                    logger.warning(
                        f"Tropicos API error: {response.status_code} - {response.text[:200]}"
                    )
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
    
    def get_name_id(self, species_name: str) -> Optional[int]:
        """
        Look up the Tropicos Name ID for a species.
        
        Args:
            species_name: Scientific name (e.g., "Aquilegia canadensis")
            
        Returns:
            Name ID or None if not found
        """
        logger.info(f"Looking up Tropicos Name ID for: {species_name}")
        
        data = self._make_request("Name/Search", params={
            "name": species_name,
            "type": "exact",
        })
        
        if not data or not isinstance(data, list) or len(data) == 0:
            # Try wildcard search
            data = self._make_request("Name/Search", params={
                "name": species_name,
                "type": "wildcard",
            })
        
        if not data or not isinstance(data, list) or len(data) == 0:
            logger.warning(f"No Tropicos results for: {species_name}")
            return None
        
        # Find the legitimate/accepted name
        for result in data:
            status = result.get("NomenclatureStatusName", "")
            if status == "Legitimate":
                name_id = result.get("NameId")
                logger.info(f"Found Tropicos Name ID: {name_id} ({result.get('ScientificNameWithAuthors')})")
                return name_id
        
        # Fallback to first result
        name_id = data[0].get("NameId")
        logger.info(f"Using first Tropicos result: {name_id}")
        return name_id
    
    def get_images(self, name_id: int) -> List[Dict]:
        """
        Get all images for a Tropicos Name ID.
        
        Args:
            name_id: Tropicos Name ID
            
        Returns:
            List of image dictionaries
        """
        logger.info(f"Fetching images for Tropicos Name ID: {name_id}")
        
        data = self._make_request(f"Name/{name_id}/Images")
        
        if not data or not isinstance(data, list):
            logger.warning(f"No images found for Name ID: {name_id}")
            return []
        
        logger.info(f"Found {len(data)} images from Tropicos")
        return data
    
    def _parse_license(self, license_url: str, license_name: str) -> Optional[str]:
        """
        Parse license URL/name to determine license code.
        
        Args:
            license_url: License URL from API
            license_name: License name from API
            
        Returns:
            Normalized license code or None
        """
        if not license_url and not license_name:
            return None
        
        check_str = (license_url or "").lower() + " " + (license_name or "").lower()
        
        # Check patterns in order (more specific first)
        for code, patterns in LICENSE_PATTERNS.items():
            for pattern in patterns:
                if pattern in check_str:
                    return code
        
        return None
    
    def is_license_allowed(self, license_code: str) -> bool:
        """
        Check if a license code is allowed for commercial use.
        
        Note: Most Tropicos images are CC-BY-NC-SA which is NOT allowed.
        This method returns True only for truly open licenses.
        
        Args:
            license_code: License code
            
        Returns:
            True if license allows commercial use
        """
        if not license_code:
            return False
        
        code_lower = license_code.lower()
        
        # Reject any NC (Non-Commercial) licenses
        if "nc" in code_lower:
            return False
        
        # Allow only truly open licenses
        allowed = ["cc0", "cc-by", "cc-by-sa", "public domain"]
        return any(a in code_lower for a in allowed)
    
    def _map_description_to_category_hint(self, description: str) -> Optional[str]:
        """
        Map Tropicos image descriptions to category hints for GPT-4o.
        
        Args:
            description: ShortDescription or LongDescription from API
            
        Returns:
            Suggested category or None
        """
        if not description:
            return None
        
        desc_lower = description.lower()
        
        # Flower-related
        if any(w in desc_lower for w in ["flower", "inflorescence", "corolla", "petal", "sepal", "anther"]):
            return "flower_closeup"
        
        # Whole plant
        if any(w in desc_lower for w in ["habit", "whole plant", "entire plant"]):
            return "entire_plant"
        
        # Habitat/landscape
        if any(w in desc_lower for w in ["habitat", "landscape", "environment"]):
            return "landscape"
        
        return None
    
    def fetch_candidates(
        self,
        species_name: str,
        max_candidates: int = 50
    ) -> List[ImageCandidate]:
        """
        Fetch candidate images for a species from Tropicos.
        
        Args:
            species_name: Scientific name of the species
            max_candidates: Maximum candidates to return
            
        Returns:
            List of ImageCandidate objects
        """
        if not self.is_available:
            logger.warning("Tropicos API key not set")
            return []
        
        logger.info(f"Fetching Tropicos candidates for: {species_name}")
        
        # Get Name ID
        name_id = self.get_name_id(species_name)
        if not name_id:
            return []
        
        # Get images
        images = self.get_images(name_id)
        if not images:
            return []
        
        candidates = []
        
        for img in images:
            # Skip herbarium specimens - we want photos
            image_kind = img.get("ImageKindText", "")
            if "herbarium" in image_kind.lower():
                logger.debug(f"Skipping herbarium specimen: {img.get('ImageId')}")
                continue
            
            # Get license info
            license_url = img.get("LicenseUrl", "")
            license_name = img.get("LicenseName", "")
            license_code = self._parse_license(license_url, license_name)
            
            # Check license
            if not self.is_license_allowed(license_code or ""):
                logger.debug(f"Skipping non-commercial license: {license_name}")
                continue
            
            # Get image URL
            image_url = img.get("DetailJpgUrl", "")
            if not image_url:
                continue
            
            # Get metadata
            image_id = str(img.get("ImageId", ""))
            photographer = img.get("Photographer", "")
            copyright_holder = img.get("Copyright", "")
            description = img.get("ShortDescription") or img.get("LongDescription") or ""
            detail_url = img.get("DetailUrl", "")
            
            # Use copyright holder as photographer if no photographer specified
            if not photographer and copyright_holder:
                photographer = copyright_holder
            
            candidate = ImageCandidate(
                source=self.source_name,
                source_priority_rank=self.priority_rank,
                photo_id=image_id,
                observation_id=None,
                original_image_url=image_url,
                thumbnail_url=img.get("ThumbnailUrl", ""),
                source_page_url=detail_url,
                photographer_name=photographer or "Missouri Botanical Garden",
                photographer_url="",
                license_code=license_code or "unknown",
                license_url=license_url,
                species_name=species_name,
            )
            
            candidates.append(candidate)
            
            if len(candidates) >= max_candidates:
                break
        
        logger.info(f"Found {len(candidates)} Tropicos candidates for: {species_name}")
        return candidates


if __name__ == "__main__":
    import os
    
    logging.basicConfig(level=logging.INFO)
    
    api_key = os.environ.get("TROPICOS_API_KEY")
    
    if not api_key:
        print("TROPICOS_API_KEY environment variable not set.")
        print("Set it with: export TROPICOS_API_KEY='your-api-key'")
    else:
        client = TropicosClient(api_key)
        
        test_species = "Aquilegia canadensis"
        candidates = client.fetch_candidates(test_species, max_candidates=10)
        
        print(f"\nFound {len(candidates)} candidates for {test_species}:")
        for i, c in enumerate(candidates[:5], 1):
            print(f"\n{i}. Photo ID: {c.photo_id}")
            print(f"   URL: {c.original_image_url[:80]}...")
            print(f"   Photographer: {c.photographer_name}")
            print(f"   License: {c.license_code}")
