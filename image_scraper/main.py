#!/usr/bin/env python3
"""
Image Scraper - Main Orchestrator

Automated image collection and verification pipeline for plant species.
Fetches images from iNaturalist, Flickr, and other sources, then verifies
them using GPT-4o vision for species accuracy and image quality.

Usage:
    python -m image_scraper.main                           # Process all species
    python -m image_scraper.main --species "Aquilegia canadensis"
    python -m image_scraper.main --limit 5                 # First 5 species
    python -m image_scraper.main --dry-run                 # Preview only
"""

import argparse
import json
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional, Tuple

from dotenv import load_dotenv

# Load .env file from the image_scraper directory
_env_path = Path(__file__).parent / ".env"
load_dotenv(_env_path)

from .config import (
    DEFAULT_EXCEL_PATH,
    DEFAULT_OUTPUT_DIR,
    IMAGE_CATEGORIES,
    IMAGES_PER_CATEGORY,
    MAX_CANDIDATES_PER_SOURCE,
    MAX_VERIFICATION_CANDIDATES,
)
from .models import (
    ImageCandidate,
    VerificationResult,
    VerifiedImage,
    SpeciesResult,
    PipelineStats,
)
from .excel_reader import extract_species_from_excel, species_name_to_folder
from .sources.inaturalist import INaturalistClient
from .sources.flickr import FlickrClient
from .sources.tropicos import TropicosClient
from .verification.vision_verifier import VisionVerifier
from .downloader import ImageDownloader


def setup_logging(log_dir: Optional[str] = None, verbose: bool = False) -> None:
    """
    Configure logging for the pipeline.
    
    Args:
        log_dir: Optional directory for log files
        verbose: Enable verbose (DEBUG) logging
    """
    level = logging.DEBUG if verbose else logging.INFO
    
    # Configure root logger
    root_logger = logging.getLogger()
    root_logger.setLevel(level)
    root_logger.handlers.clear()
    
    # Console handler
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(level)
    console_format = logging.Formatter(
        '%(asctime)s | %(levelname)-8s | %(message)s',
        datefmt='%H:%M:%S'
    )
    console_handler.setFormatter(console_format)
    root_logger.addHandler(console_handler)
    
    # File handler (if log_dir provided)
    if log_dir:
        log_path = Path(log_dir)
        log_path.mkdir(parents=True, exist_ok=True)
        
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        log_file = log_path / f"image_scraper_{timestamp}.log"
        
        file_handler = logging.FileHandler(log_file, encoding='utf-8')
        file_handler.setLevel(logging.DEBUG)
        file_format = logging.Formatter(
            '%(asctime)s | %(levelname)-8s | %(name)s | %(message)s',
            datefmt='%Y-%m-%d %H:%M:%S'
        )
        file_handler.setFormatter(file_format)
        root_logger.addHandler(file_handler)
        
        logging.info(f"Logging to: {log_file}")


logger = logging.getLogger(__name__)


class ImageScraperPipeline:
    """
    Main orchestrator for the image scraping pipeline.
    
    Coordinates:
    1. Species extraction from Excel
    2. Image fetching from sources (iNaturalist, Flickr)
    3. GPT-4o verification
    4. Image downloading and metadata storage
    """
    
    def __init__(
        self,
        openai_api_key: str,
        tropicos_api_key: Optional[str] = None,
        flickr_api_key: Optional[str] = None,
        output_dir: str = DEFAULT_OUTPUT_DIR,
    ):
        """
        Initialize the pipeline.
        
        Args:
            openai_api_key: OpenAI API key for GPT-4o vision
            tropicos_api_key: Tropicos API key for Missouri Botanical Garden
            flickr_api_key: Optional Flickr API key (fallback)
            output_dir: Directory for downloaded images
        """
        self.output_dir = output_dir
        
        # Initialize components
        logger.info("Initializing pipeline components...")
        
        self.inaturalist = INaturalistClient()
        self.tropicos = TropicosClient(api_key=tropicos_api_key) if tropicos_api_key else None
        self.flickr = FlickrClient(api_key=flickr_api_key)
        self.verifier = VisionVerifier(api_key=openai_api_key)
        self.downloader = ImageDownloader(output_dir=output_dir)
        
        # Statistics
        self.stats = PipelineStats()
        
        logger.info("Pipeline initialized")
    
    def fetch_candidates_from_source(
        self,
        species_name: str,
        source_name: str,
        max_candidates: int = MAX_CANDIDATES_PER_SOURCE
    ) -> List[ImageCandidate]:
        """
        Fetch candidate images from a specific source.
        
        Args:
            species_name: Scientific name
            source_name: Source to fetch from
            max_candidates: Maximum candidates to fetch
            
        Returns:
            List of candidates from that source
        """
        if source_name == "iNaturalist":
            logger.info(f"Fetching from iNaturalist for: {species_name}")
            return self.inaturalist.fetch_candidates(species_name, max_candidates)
        elif source_name == "Missouri Botanical Garden":
            if self.tropicos and self.tropicos.is_available:
                logger.info(f"Fetching from Missouri Botanical Garden for: {species_name}")
                return self.tropicos.fetch_candidates(species_name, max_candidates)
            else:
                logger.warning("Tropicos API not available (no API key set)")
                return []
        elif source_name == "Flickr":
            if self.flickr.is_available:
                logger.info(f"Fetching from Flickr for: {species_name}")
                return self.flickr.fetch_candidates(species_name, max_candidates)
            else:
                logger.warning("Flickr API not available (no API key set)")
                return []
        else:
            logger.warning(f"Unknown source: {source_name}")
            return []
    
    def process_species(self, species_name: str) -> SpeciesResult:
        """
        Process a single species through the full pipeline.
        
        Tries each source in priority order until all categories are filled
        or all sources are exhausted.
        
        Args:
            species_name: Scientific name
            
        Returns:
            SpeciesResult with all collected images
        """
        logger.info(f"\n{'='*60}")
        logger.info(f"Processing: {species_name}")
        logger.info("="*60)
        
        result = SpeciesResult(scientific_name=species_name)
        
        # Sources to fetch from
        sources = ["iNaturalist", "Flickr"]
        
        try:
            # Step 1: Fetch candidates from ALL sources first
            all_candidates = []
            for source_name in sources:
                candidates = self.fetch_candidates_from_source(
                    species_name, source_name, MAX_CANDIDATES_PER_SOURCE
                )
                if candidates:
                    logger.info(f"Got {len(candidates)} candidates from {source_name}")
                    all_candidates.extend(candidates)
                else:
                    logger.info(f"No candidates from {source_name}")
            
            result.candidates_fetched = len(all_candidates)
            self.stats.total_candidates_fetched += len(all_candidates)
            
            if not all_candidates:
                logger.warning(f"No candidates found from any source for: {species_name}")
                for cat in IMAGE_CATEGORIES:
                    result.missing_categories[cat] = "No candidates found from any source"
                return result
            
            logger.info(f"Total candidates from all sources: {len(all_candidates)}")
            
            # Step 2: Send combined pool to GPT-4o to select the BEST images
            # Interleave candidates from different sources for balanced selection
            from itertools import zip_longest
            candidates_by_source = {}
            for c in all_candidates:
                candidates_by_source.setdefault(c.source, []).append(c)
            
            # Interleave: take one from each source in turn
            interleaved = []
            source_lists = list(candidates_by_source.values())
            for items in zip_longest(*source_lists, fillvalue=None):
                for item in items:
                    if item is not None:
                        interleaved.append(item)
            
            candidates_to_verify = interleaved[:MAX_VERIFICATION_CANDIDATES * 2]  # More candidates for better selection
            
            logger.info(f"Verifying {len(candidates_to_verify)} candidates with GPT-4o (selecting best from combined pool)...")
            
            verified_pairs, category_counts = self.verifier.verify_batch_with_existing(
                candidates_to_verify,
                target_per_category=IMAGES_PER_CATEGORY,
                existing_counts={cat: 0 for cat in IMAGE_CATEGORIES}
            )
            
            result.candidates_verified = len(verified_pairs)
            result.candidates_rejected = len(candidates_to_verify) - len(verified_pairs)
            self.stats.total_candidates_verified += len(verified_pairs)
            
            # Log source breakdown
            source_counts = {}
            for candidate, _ in verified_pairs:
                src = candidate.source
                source_counts[src] = source_counts.get(src, 0) + 1
            for src, count in source_counts.items():
                logger.info(f"  Selected {count} images from {src}")
            
            all_verified_pairs = verified_pairs
            
            if not all_verified_pairs:
                logger.warning(f"No images verified for: {species_name}")
                for cat in IMAGE_CATEGORIES:
                    result.missing_categories[cat] = "No images passed verification"
                return result
            
            # Download and save all verified images
            logger.info(f"Downloading {len(all_verified_pairs)} verified images...")
            result = self.downloader.process_species(species_name, all_verified_pairs)
            
            # Update stats
            for img in result.images:
                self.stats.total_images_collected += 1
                
                # By category
                cat = img.category
                self.stats.images_by_category[cat] = \
                    self.stats.images_by_category.get(cat, 0) + 1
                
                # By source
                src = img.source
                self.stats.images_by_source[src] = \
                    self.stats.images_by_source.get(src, 0) + 1
            
            self.stats.species_processed += 1
            
        except Exception as e:
            logger.error(f"Error processing {species_name}: {e}")
            result.errors.append(str(e))
            self.stats.species_failed += 1
        
        # Summary
        logger.info(
            f"Completed {species_name}: "
            f"{len(result.images)} images collected"
        )
        
        return result
    
    def run(
        self,
        species_list: Optional[List[str]] = None,
        excel_path: str = DEFAULT_EXCEL_PATH,
        limit: Optional[int] = None,
        skip_existing: bool = False,
        dry_run: bool = False,
    ) -> List[SpeciesResult]:
        """
        Run the full pipeline.
        
        Args:
            species_list: Optional list of species to process (overrides Excel)
            excel_path: Path to Excel file with species list
            limit: Optional limit on number of species to process
            skip_existing: Skip species that already have images
            dry_run: Only show what would be processed
            
        Returns:
            List of SpeciesResult for all processed species
        """
        self.stats.start_time = datetime.now(timezone.utc)
        
        logger.info("="*60)
        logger.info("POLLINATOR YARD - IMAGE SCRAPER")
        logger.info("="*60)
        
        # Get species list
        if species_list:
            all_species = species_list
            logger.info(f"Using provided species list: {len(all_species)} species")
        else:
            logger.info(f"Reading species from: {excel_path}")
            all_species = extract_species_from_excel(excel_path)
            logger.info(f"Extracted {len(all_species)} species from Excel")
        
        # Apply limit
        if limit:
            all_species = all_species[:limit]
            logger.info(f"Limited to {len(all_species)} species")
        
        # Filter existing if requested
        if skip_existing:
            filtered = []
            for species in all_species:
                folder = species_name_to_folder(species)
                species_dir = Path(self.output_dir) / folder
                metadata_file = species_dir / "metadata.json"
                
                if not metadata_file.exists():
                    filtered.append(species)
                else:
                    logger.debug(f"Skipping existing: {species}")
            
            logger.info(
                f"After skip_existing: {len(filtered)} species "
                f"(skipped {len(all_species) - len(filtered)})"
            )
            all_species = filtered
        
        self.stats.total_species = len(all_species)
        
        # Dry run - just show what would be processed
        if dry_run:
            logger.info("\nDRY RUN - Would process these species:")
            for i, species in enumerate(all_species, 1):
                logger.info(f"  {i}. {species}")
            return []
        
        # Process each species
        all_results = []
        
        for idx, species in enumerate(all_species, 1):
            logger.info(f"\n[{idx}/{len(all_species)}] Processing: {species}")
            
            result = self.process_species(species)
            all_results.append(result)
        
        # Save summary
        self.stats.end_time = datetime.now(timezone.utc)
        self.downloader.save_summary(all_results)
        
        # Print final stats
        self._print_stats()
        
        return all_results
    
    def _print_stats(self) -> None:
        """Print final pipeline statistics."""
        logger.info("\n" + "="*60)
        logger.info("PIPELINE COMPLETE")
        logger.info("="*60)
        
        stats = self.stats.to_dict()
        
        logger.info(f"Total species: {stats['total_species']}")
        logger.info(f"Species processed: {stats['species_processed']}")
        logger.info(f"Species failed: {stats['species_failed']}")
        logger.info(f"Total images collected: {stats['total_images_collected']}")
        logger.info(f"Candidates fetched: {stats['total_candidates_fetched']}")
        logger.info(f"Candidates verified: {stats['total_candidates_verified']}")
        
        if stats['duration_seconds']:
            logger.info(f"Duration: {stats['duration_seconds']:.1f} seconds")
        
        if stats['images_by_category']:
            logger.info("\nImages by category:")
            for cat, count in sorted(stats['images_by_category'].items()):
                logger.info(f"  {cat}: {count}")
        
        if stats['images_by_source']:
            logger.info("\nImages by source:")
            for src, count in sorted(stats['images_by_source'].items()):
                logger.info(f"  {src}: {count}")


def main():
    """Main entry point."""
    parser = argparse.ArgumentParser(
        description="Pollinator Yard Image Scraper - Collect and verify plant images",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python -m image_scraper.main                    # Process all species
  python -m image_scraper.main --species "Aquilegia canadensis"
  python -m image_scraper.main --limit 5          # Process first 5 species
  python -m image_scraper.main --skip-existing    # Skip already processed
  python -m image_scraper.main --dry-run          # Preview only
        """
    )
    
    parser.add_argument(
        "--excel",
        default=DEFAULT_EXCEL_PATH,
        help="Path to Excel file with species list"
    )
    parser.add_argument(
        "--output-dir",
        default=DEFAULT_OUTPUT_DIR,
        help="Output directory for images"
    )
    parser.add_argument(
        "--species",
        nargs="+",
        help="Specific species to process (overrides Excel)"
    )
    parser.add_argument(
        "--limit",
        type=int,
        help="Limit number of species to process"
    )
    parser.add_argument(
        "--skip-existing",
        action="store_true",
        help="Skip species that already have images"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show what would be processed without downloading"
    )
    parser.add_argument(
        "--verbose", "-v",
        action="store_true",
        help="Enable verbose logging"
    )
    parser.add_argument(
        "--log-dir",
        help="Directory for log files"
    )
    parser.add_argument(
        "--openai-api-key",
        help="OpenAI API key (or set OPENAI_API_KEY env var)"
    )
    parser.add_argument(
        "--tropicos-api-key",
        help="Tropicos/MBG API key (or set TROPICOS_API_KEY env var)"
    )
    parser.add_argument(
        "--flickr-api-key",
        help="Flickr API key (optional, or set FLICKR_API_KEY env var)"
    )
    
    args = parser.parse_args()
    
    # Setup logging
    setup_logging(args.log_dir, args.verbose)
    
    # Get API keys
    openai_key = args.openai_api_key or os.environ.get("OPENAI_API_KEY")
    tropicos_key = args.tropicos_api_key or os.environ.get("TROPICOS_API_KEY")
    flickr_key = args.flickr_api_key or os.environ.get("FLICKR_API_KEY")
    
    if not openai_key:
        logger.error("OpenAI API key required. Set OPENAI_API_KEY or use --openai-api-key")
        sys.exit(1)
    
    # Initialize pipeline
    try:
        pipeline = ImageScraperPipeline(
            openai_api_key=openai_key,
            tropicos_api_key=tropicos_key,
            flickr_api_key=flickr_key,
            output_dir=args.output_dir,
        )
        
        # Run pipeline
        results = pipeline.run(
            species_list=args.species,
            excel_path=args.excel,
            limit=args.limit,
            skip_existing=args.skip_existing,
            dry_run=args.dry_run,
        )
        
        # Exit with appropriate code
        failed = sum(1 for r in results if r.errors)
        if failed > 0:
            sys.exit(2)
        sys.exit(0)
        
    except Exception as e:
        logger.exception(f"Fatal error: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
