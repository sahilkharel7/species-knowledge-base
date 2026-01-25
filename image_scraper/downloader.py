"""
Image Downloader Module

Downloads verified images and saves metadata to disk.
Organizes images by species and category with proper attribution.
"""

import json
import logging
import os
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import requests

from .models import (
    ImageCandidate,
    VerificationResult,
    VerifiedImage,
    SpeciesResult,
)
from .config import (
    DEFAULT_OUTPUT_DIR,
    IMAGE_CATEGORIES,
    LICENSE_URLS,
    LICENSE_DISPLAY_NAMES,
    REQUEST_TIMEOUT,
    MAX_RETRIES,
    RETRY_DELAY,
    USER_AGENT,
    IMAGES_PER_CATEGORY,
)
from .excel_reader import species_name_to_folder

logger = logging.getLogger(__name__)


class ImageDownloader:
    """
    Downloads verified images and manages local storage.
    
    Creates folder structure:
    - species/{species_name}/
      - flower_closeup/
      - entire_plant/
      - plant_context/
      - landscape/
      - multiple_plants/
      - metadata.json
    """
    
    def __init__(self, output_dir: str = DEFAULT_OUTPUT_DIR):
        """
        Initialize the downloader.
        
        Args:
            output_dir: Base directory for downloaded images
        """
        self.output_dir = Path(output_dir)
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": USER_AGENT,
        })
    
    def _ensure_species_folders(self, species_name: str) -> Path:
        """
        Create folder structure for a species.
        
        Args:
            species_name: Scientific name of the species
            
        Returns:
            Path to the species folder
        """
        folder_name = species_name_to_folder(species_name)
        species_dir = self.output_dir / folder_name
        
        # Create main folder and category subfolders
        species_dir.mkdir(parents=True, exist_ok=True)
        
        for category in IMAGE_CATEGORIES:
            category_dir = species_dir / category
            category_dir.mkdir(exist_ok=True)
        
        return species_dir
    
    def _get_next_index(self, category_dir: Path) -> int:
        """
        Get the next available index for a category folder.
        
        Args:
            category_dir: Path to the category folder
            
        Returns:
            Next available index (1-based)
        """
        existing = list(category_dir.glob("*.jpg")) + list(category_dir.glob("*.jpeg"))
        if not existing:
            return 1
        
        # Extract indices from filenames
        indices = []
        for f in existing:
            try:
                idx = int(f.stem)
                indices.append(idx)
            except ValueError:
                pass
        
        return max(indices, default=0) + 1
    
    def download_image(
        self,
        url: str,
        save_path: Path
    ) -> bool:
        """
        Download a single image to disk.
        
        Args:
            url: Image URL
            save_path: Local path to save the image
            
        Returns:
            True if download successful
        """
        for attempt in range(MAX_RETRIES):
            try:
                response = self.session.get(
                    url,
                    timeout=REQUEST_TIMEOUT,
                    stream=True
                )
                
                if response.status_code == 200:
                    # Verify it's an image
                    content_type = response.headers.get("content-type", "")
                    if "image" not in content_type.lower():
                        logger.warning(f"Not an image: {content_type}")
                        return False
                    
                    # Write to disk
                    with open(save_path, "wb") as f:
                        for chunk in response.iter_content(chunk_size=8192):
                            f.write(chunk)
                    
                    # Verify file was written
                    if save_path.exists() and save_path.stat().st_size > 0:
                        logger.info(f"Downloaded: {save_path}")
                        return True
                    else:
                        logger.warning(f"File empty or not created: {save_path}")
                        return False
                        
                elif response.status_code == 404:
                    logger.warning(f"Image not found: {url}")
                    return False
                else:
                    logger.warning(f"HTTP {response.status_code} for {url}")
                    
            except requests.exceptions.Timeout:
                logger.warning(f"Download timeout (attempt {attempt + 1})")
            except requests.exceptions.RequestException as e:
                logger.error(f"Download error: {e}")
            
            if attempt < MAX_RETRIES - 1:
                time.sleep(RETRY_DELAY * (2 ** attempt))
        
        return False
    
    def process_verified_image(
        self,
        candidate: ImageCandidate,
        verification: VerificationResult,
        species_dir: Path
    ) -> Optional[VerifiedImage]:
        """
        Download a verified image and create VerifiedImage object.
        
        Args:
            candidate: Original candidate
            verification: Verification result
            species_dir: Species folder path
            
        Returns:
            VerifiedImage if successful, None otherwise
        """
        if not verification.is_verified or not verification.category:
            logger.warning("Cannot process unverified image")
            return None
        
        category = verification.category
        category_dir = species_dir / category
        
        # Get next index
        index = self._get_next_index(category_dir)
        
        # Build local path
        filename = f"{index}.jpg"
        local_path = category_dir / filename
        relative_path = f"{category}/{filename}"
        
        # Download the image
        if not self.download_image(candidate.original_image_url, local_path):
            logger.error(f"Failed to download: {candidate.original_image_url}")
            return None
        
        # Get license display name
        license_code = candidate.license_code.lower()
        license_display = LICENSE_DISPLAY_NAMES.get(license_code, candidate.license_code.upper())
        license_url = LICENSE_URLS.get(license_code, candidate.license_url)
        
        # Create VerifiedImage
        verified_image = VerifiedImage.from_candidate(
            candidate=candidate,
            verification=verification,
            license_display=license_display,
            license_url=license_url
        )
        verified_image.local_path = relative_path
        
        return verified_image
    
    def process_species(
        self,
        species_name: str,
        verified_pairs: List[Tuple[ImageCandidate, VerificationResult]]
    ) -> SpeciesResult:
        """
        Process all verified images for a species.
        
        Args:
            species_name: Scientific name
            verified_pairs: List of (candidate, verification) tuples
            
        Returns:
            SpeciesResult with all processed images
        """
        logger.info(f"Processing {len(verified_pairs)} images for {species_name}")
        
        # Create result object
        result = SpeciesResult(scientific_name=species_name)
        
        # Ensure folders exist
        species_dir = self._ensure_species_folders(species_name)
        
        # Process each verified image
        for candidate, verification in verified_pairs:
            verified_image = self.process_verified_image(
                candidate, verification, species_dir
            )
            
            if verified_image:
                result.add_image(verified_image)
            else:
                result.errors.append(f"Failed to download: {candidate.photo_id}")
        
        # Identify missing categories
        for category in IMAGE_CATEGORIES:
            count = result.category_count(category)
            if count < IMAGES_PER_CATEGORY:
                if count == 0:
                    result.missing_categories[category] = "No verified images found"
                else:
                    result.missing_categories[category] = (
                        f"Only {count}/{IMAGES_PER_CATEGORY} images found"
                    )
        
        # Save metadata
        self.save_metadata(result, species_dir)
        
        logger.info(
            f"Completed {species_name}: "
            f"{len(result.images)} images, "
            f"{len(result.missing_categories)} incomplete categories"
        )
        
        return result
    
    def save_metadata(self, result: SpeciesResult, species_dir: Path) -> None:
        """
        Save species metadata to JSON file.
        
        Args:
            result: SpeciesResult to save
            species_dir: Species folder path
        """
        metadata_path = species_dir / "metadata.json"
        
        try:
            with open(metadata_path, "w", encoding="utf-8") as f:
                json.dump(result.to_dict(), f, indent=2, ensure_ascii=False)
            
            logger.info(f"Saved metadata: {metadata_path}")
            
        except Exception as e:
            logger.error(f"Failed to save metadata: {e}")
            result.errors.append(f"Failed to save metadata: {e}")
    
    def save_summary(self, all_results: List[SpeciesResult]) -> None:
        """
        Save a summary of all processed species.
        
        Args:
            all_results: List of all SpeciesResult objects
        """
        summary = {
            "total_species": len(all_results),
            "total_images": sum(len(r.images) for r in all_results),
            "species": []
        }
        
        for result in all_results:
            summary["species"].append({
                "scientific_name": result.scientific_name,
                "image_count": len(result.images),
                "missing_categories": list(result.missing_categories.keys()),
                "has_errors": bool(result.errors),
            })
        
        summary_path = self.output_dir / "summary.json"
        
        try:
            with open(summary_path, "w", encoding="utf-8") as f:
                json.dump(summary, f, indent=2, ensure_ascii=False)
            
            logger.info(f"Saved summary: {summary_path}")
            
        except Exception as e:
            logger.error(f"Failed to save summary: {e}")


if __name__ == "__main__":
    # Test the module
    logging.basicConfig(level=logging.INFO)
    
    downloader = ImageDownloader()
    
    # Create test species folder
    test_species = "Aquilegia canadensis"
    species_dir = downloader._ensure_species_folders(test_species)
    print(f"Created folders at: {species_dir}")
    
    # List created folders
    for item in species_dir.iterdir():
        print(f"  - {item.name}")
