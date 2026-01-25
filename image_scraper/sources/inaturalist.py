"""
iNaturalist API Client

Fetches plant observations and extracts open-license photos from iNaturalist.
Filters for research-grade observations with CC0, CC-BY, or CC-BY-SA licenses.

API Documentation: https://api.inaturalist.org/v1/
"""

import logging
import re
import time
from datetime import datetime, timezone
from typing import Dict, List, Optional, Any
from urllib.parse import quote

import requests

from .base import BaseImageSource
from ..models import ImageCandidate
from ..config import (
    INATURALIST_API_BASE,
    INATURALIST_DELAY,
    INATURALIST_ALLOWED_LICENSE_CODES,
    INATURALIST_OPEN_DATA_HOST,
    LICENSE_URLS,
    LICENSE_DISPLAY_NAMES,
    REQUEST_TIMEOUT,
    MAX_RETRIES,
    RETRY_DELAY,
    USER_AGENT,
    SOURCE_PRIORITY,
)

logger = logging.getLogger(__name__)


class INaturalistClient(BaseImageSource):
    """
    Client for fetching images from iNaturalist API.
    
    Uses the iNaturalist API v1 to:
    1. Look up taxon ID for a species name
    2. Fetch research-grade observations with photos
    3. Filter to open-license images from the S3 bucket
    """
    
    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
        })
        self._last_request_time = 0.0
    
    @property
    def source_name(self) -> str:
        return "iNaturalist"
    
    @property
    def priority_rank(self) -> int:
        return SOURCE_PRIORITY.get("iNaturalist", 1)
    
    def _rate_limit(self) -> None:
        """Enforce rate limiting between requests."""
        elapsed = time.time() - self._last_request_time
        if elapsed < INATURALIST_DELAY:
            time.sleep(INATURALIST_DELAY - elapsed)
        self._last_request_time = time.time()
    
    def _make_request(
        self,
        endpoint: str,
        params: Optional[Dict[str, Any]] = None
    ) -> Optional[Dict]:
        """
        Make a rate-limited request to the iNaturalist API.
        
        Args:
            endpoint: API endpoint (without base URL)
            params: Query parameters
            
        Returns:
            JSON response or None if failed
        """
        url = f"{INATURALIST_API_BASE}/{endpoint}"
        
        for attempt in range(MAX_RETRIES):
            try:
                self._rate_limit()
                
                response = self.session.get(
                    url,
                    params=params,
                    timeout=REQUEST_TIMEOUT
                )
                
                if response.status_code == 200:
                    return response.json()
                elif response.status_code == 429:
                    # Rate limited - wait and retry
                    wait_time = RETRY_DELAY * (2 ** attempt)
                    logger.warning(f"Rate limited, waiting {wait_time}s...")
                    time.sleep(wait_time)
                    continue
                else:
                    logger.error(
                        f"iNaturalist API error: {response.status_code} - {response.text[:200]}"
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
    
    def get_taxon_id(self, species_name: str) -> Optional[int]:
        """
        Look up the iNaturalist taxon ID for a species name.
        
        Args:
            species_name: Scientific name (e.g., "Aquilegia canadensis")
            
        Returns:
            Taxon ID or None if not found
        """
        logger.info(f"Looking up taxon ID for: {species_name}")
        
        # URL encode the species name
        encoded_name = quote(species_name)
        
        data = self._make_request("taxa", params={
            "q": species_name,
            "rank": "species",
            "is_active": "true",
            "per_page": 10,
        })
        
        if not data or "results" not in data:
            logger.warning(f"No taxa results for: {species_name}")
            return None
        
        results = data["results"]
        if not results:
            logger.warning(f"No taxa found for: {species_name}")
            return None
        
        # Find exact match or best match
        for taxon in results:
            taxon_name = taxon.get("name", "").lower()
            if taxon_name == species_name.lower():
                taxon_id = taxon.get("id")
                logger.info(f"Found exact taxon match: {taxon_name} (ID: {taxon_id})")
                return taxon_id
        
        # Use first result if no exact match
        taxon = results[0]
        taxon_id = taxon.get("id")
        taxon_name = taxon.get("name", "unknown")
        logger.info(f"Using best taxon match: {taxon_name} (ID: {taxon_id})")
        return taxon_id
    
    def fetch_observations(
        self,
        taxon_id: int,
        max_results: int = 50
    ) -> List[Dict]:
        """
        Fetch research-grade observations with photos for a taxon.
        
        Args:
            taxon_id: iNaturalist taxon ID
            max_results: Maximum observations to fetch
            
        Returns:
            List of observation dictionaries
        """
        logger.info(f"Fetching observations for taxon ID: {taxon_id}")
        return self.fetch_observations_page(taxon_id, page=1, per_page=max_results)
    
    def is_license_allowed(self, license_code: str) -> bool:
        """
        Check if a license code is allowed for commercial use.
        
        Args:
            license_code: iNaturalist license code (e.g., "cc-by", "cc0")
            
        Returns:
            True if license allows commercial use
        """
        if not license_code:
            return False
        
        license_lower = license_code.lower().strip()
        
        # Check against allowed licenses
        return license_lower in INATURALIST_ALLOWED_LICENSE_CODES
    
    def _convert_to_original_url(self, url: str) -> str:
        """
        Convert an iNaturalist photo URL to request the original size.
        
        Args:
            url: Original photo URL (may have size like /medium.jpg)
            
        Returns:
            URL with /original.jpg instead
        """
        # Pattern: /photos/{id}/{size}.{ext}
        # Replace size keywords with "original"
        sizes = ["square", "small", "medium", "large", "thumb"]
        for size in sizes:
            if f"/{size}." in url:
                return url.replace(f"/{size}.", "/original.")
        return url
    
    def _is_open_data_url(self, url: str) -> bool:
        """
        Check if a URL is from the iNaturalist open data S3 bucket.
        
        Args:
            url: Photo URL
            
        Returns:
            True if from open data bucket
        """
        return INATURALIST_OPEN_DATA_HOST in url
    
    def _extract_photo_candidates(
        self,
        observation: Dict,
        species_name: str
    ) -> List[ImageCandidate]:
        """
        Extract candidate images from an observation.
        
        Args:
            observation: iNaturalist observation dictionary
            species_name: Scientific name being searched
            
        Returns:
            List of ImageCandidate objects
        """
        candidates = []
        
        observation_id = str(observation.get("id", ""))
        observation_url = f"https://www.inaturalist.org/observations/{observation_id}"
        
        photos = observation.get("photos", [])
        
        for photo in photos:
            # Get license
            license_code = photo.get("license_code", "")
            
            # Skip non-commercial licenses
            if not self.is_license_allowed(license_code):
                logger.debug(f"Skipping photo with license: {license_code}")
                continue
            
            # Get photo URL
            photo_url = photo.get("url", "")
            if not photo_url:
                continue
            
            # Only accept open-data URLs
            if not self._is_open_data_url(photo_url):
                logger.debug(f"Skipping non-open-data URL: {photo_url[:50]}...")
                continue
            
            # Convert to original size
            original_url = self._convert_to_original_url(photo_url)
            
            # Get photo ID from URL
            photo_id_match = re.search(r"/photos/(\d+)/", photo_url)
            photo_id = photo_id_match.group(1) if photo_id_match else str(photo.get("id", ""))
            
            # Get attribution info
            attribution = photo.get("attribution", "")
            
            # Parse photographer from attribution
            # Format: "(c) Name, some rights reserved (CC BY)"
            photographer_name = "Unknown"
            if attribution:
                match = re.match(r"\(c\)\s*([^,]+)", attribution, re.IGNORECASE)
                if match:
                    photographer_name = match.group(1).strip()
            
            # Get user info if available
            user = observation.get("user", {})
            photographer_url = ""
            if user:
                login = user.get("login", "")
                if login:
                    photographer_url = f"https://www.inaturalist.org/people/{login}"
                # Use user name if no attribution name
                if photographer_name == "Unknown":
                    photographer_name = user.get("name") or user.get("login") or "Unknown"
            
            # Get license URL
            license_url = LICENSE_URLS.get(license_code.lower(), "")
            
            candidate = ImageCandidate(
                source=self.source_name,
                source_priority_rank=self.priority_rank,
                photo_id=photo_id,
                observation_id=observation_id,
                original_image_url=original_url,
                thumbnail_url=photo_url,
                source_page_url=observation_url,
                photographer_name=photographer_name,
                photographer_url=photographer_url,
                license_code=license_code,
                license_url=license_url,
                species_name=species_name,
            )
            
            candidates.append(candidate)
        
        return candidates
    
    def fetch_candidates(
        self,
        species_name: str,
        max_candidates: int = 50
    ) -> List[ImageCandidate]:
        """
        Fetch candidate images for a species from iNaturalist.
        
        Will fetch multiple pages of observations if needed to find enough
        open-license images (many iNaturalist photos use NC licenses).
        
        Args:
            species_name: Scientific name of the species
            max_candidates: Maximum candidates to return
            
        Returns:
            List of ImageCandidate objects with open licenses
        """
        logger.info(f"Fetching iNaturalist candidates for: {species_name}")
        
        # Step 1: Get taxon ID
        taxon_id = self.get_taxon_id(species_name)
        if not taxon_id:
            logger.warning(f"Could not find taxon ID for: {species_name}")
            return []
        
        all_candidates = []
        page = 1
        max_pages = 5  # Limit to prevent excessive API calls
        observations_per_page = 100
        
        # Step 2: Fetch observations in pages until we have enough candidates
        while len(all_candidates) < max_candidates and page <= max_pages:
            logger.info(f"Fetching observations page {page} for taxon ID: {taxon_id}")
            
            observations = self.fetch_observations_page(
                taxon_id, 
                page=page, 
                per_page=observations_per_page
            )
            
            if not observations:
                logger.info(f"No more observations on page {page}")
                break
            
            # Extract candidates from observations
            for observation in observations:
                candidates = self._extract_photo_candidates(observation, species_name)
                all_candidates.extend(candidates)
                
                # Stop if we have enough
                if len(all_candidates) >= max_candidates:
                    break
            
            logger.info(
                f"Page {page}: found {len(all_candidates)} open-license candidates so far"
            )
            
            page += 1
        
        # Limit to max_candidates
        all_candidates = all_candidates[:max_candidates]
        
        logger.info(
            f"Found {len(all_candidates)} open-license candidates for: {species_name}"
        )
        
        return all_candidates
    
    def fetch_observations_page(
        self,
        taxon_id: int,
        page: int = 1,
        per_page: int = 100
    ) -> List[Dict]:
        """
        Fetch a specific page of research-grade observations with photos.
        
        Args:
            taxon_id: iNaturalist taxon ID
            page: Page number (1-based)
            per_page: Results per page
            
        Returns:
            List of observation dictionaries
        """
        data = self._make_request("observations", params={
            "taxon_id": taxon_id,
            "quality_grade": "research",
            "photos": "true",
            "per_page": min(per_page, 200),
            "page": page,
            "order_by": "votes",
            "order": "desc",
        })
        
        if not data or "results" not in data:
            return []
        
        observations = data["results"]
        logger.debug(f"Page {page}: fetched {len(observations)} observations")
        return observations


if __name__ == "__main__":
    # Test the client
    logging.basicConfig(level=logging.INFO)
    
    client = INaturalistClient()
    
    test_species = "Aquilegia canadensis"
    candidates = client.fetch_candidates(test_species, max_candidates=10)
    
    print(f"\nFound {len(candidates)} candidates for {test_species}:")
    for i, c in enumerate(candidates[:5], 1):
        print(f"\n{i}. Photo ID: {c.photo_id}")
        print(f"   URL: {c.original_image_url[:80]}...")
        print(f"   Photographer: {c.photographer_name}")
        print(f"   License: {c.license_code}")
