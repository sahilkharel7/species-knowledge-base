"""
JSON Generator - Main Orchestrator

Main entry point for the species JSON generation pipeline.
Uses multi-LLM validation (GPT + Claude) to extract and validate
structured plant data from PDF sources.

Usage:
    python -m json_generator.main                    # Process all species
    python -m json_generator.main --species "Aquilegia canadensis"
    python -m json_generator.main --skip-existing    # Skip already processed
    python -m json_generator.main --dry-run          # Preview only
"""

import argparse
import json
import logging
import os
import sys
import faulthandler
import signal
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, TYPE_CHECKING

from dotenv import load_dotenv

if TYPE_CHECKING:
    from validator import ValidationResult


# Configure logging
def setup_logging(log_dir: str, verbose: bool = False) -> None:
    """
    Configure logging with both file and console handlers.
    
    Args:
        log_dir: Directory for log files.
        verbose: Enable verbose (DEBUG) logging.
    """
    Path(log_dir).mkdir(parents=True, exist_ok=True)
    
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_file = Path(log_dir) / f"species_generation_{timestamp}.log"
    
    level = logging.DEBUG if verbose else logging.INFO
    
    # Clear existing handlers
    root_logger = logging.getLogger()
    root_logger.handlers.clear()
    
    # File handler - detailed logging
    file_handler = logging.FileHandler(log_file, encoding='utf-8')
    file_handler.setLevel(logging.DEBUG)
    file_format = logging.Formatter(
        '%(asctime)s | %(levelname)-8s | %(name)s | %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    file_handler.setFormatter(file_format)
    
    # Console handler - summary logging
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(level)
    console_format = logging.Formatter(
        '%(asctime)s | %(levelname)-8s | %(message)s',
        datefmt='%H:%M:%S'
    )
    console_handler.setFormatter(console_format)
    
    root_logger.addHandler(file_handler)
    root_logger.addHandler(console_handler)
    root_logger.setLevel(logging.DEBUG)
    
    logging.info(f"Logging initialized. Log file: {log_file}")
    print(f"[live] logging -> {log_file}", flush=True)


logger = logging.getLogger(__name__)


def load_environment() -> List[str]:
    """Load environment variables from standard project locations.

    Preference order:
    1) JSON/.env (next to this file)
    2) repo-root .env (one level above JSON/)

    Returns:
        List of .env file paths that were found and loaded.
    """
    loaded: List[str] = []

    json_env = Path(__file__).resolve().with_name(".env")
    repo_root_env = Path(__file__).resolve().parents[1] / ".env"

    # Use JSON/.env as the authoritative source if present.
    # override=True ensures values in JSON/.env win over any existing environment variables.
    if json_env.exists():
        load_dotenv(dotenv_path=json_env, override=True)
        loaded.append(str(json_env))
        return loaded

    # Fallback: allow running from repo root if JSON/.env is not present.
    if repo_root_env.exists():
        load_dotenv(dotenv_path=repo_root_env, override=True)
        loaded.append(str(repo_root_env))

    return loaded


class SpeciesJSONGenerator:
    """
    Main orchestrator for the species JSON generation pipeline.
    """
    
    def __init__(
        self,
        template_path: str,
        excel_path: str,
        pdf_base_dir: str,
        output_dir: str,
        log_dir: str,
        openai_api_key: Optional[str] = None,
        anthropic_api_key: Optional[str] = None,
        openai_model: str = "gpt-5.2",
        anthropic_model: str = "claude-sonnet-4.5",
        validator_model: str = "claude-opus-4.5",
        max_iterations: int = 3,
        confidence_threshold: float = 0.90
    ):
        """
        Initialize the generator.
        
        Args:
            template_path: Path to the JSON template.
            excel_path: Path to the Excel file with species names.
            pdf_base_dir: Base directory to search for PDFs.
            output_dir: Directory for output JSON files.
            log_dir: Directory for log files.
            openai_api_key: OpenAI API key.
            anthropic_api_key: Anthropic API key.
            openai_model: Model for LLM 1.
            anthropic_model: Model for LLM 2.
            validator_model: Model for validator.
            max_iterations: Maximum validation iterations.
            confidence_threshold: Minimum confidence threshold.
        """
        self.template_path = template_path
        self.excel_path = excel_path
        self.pdf_base_dir = pdf_base_dir
        self.output_dir = output_dir
        self.log_dir = log_dir
        
        # Import here to avoid slow imports before logging is configured.
        from json_writer import extract_species_template, load_template
        from validator import SpeciesValidator

        # Load template
        logger.info("Loading template...")
        full_template = load_template(template_path)
        self.template = extract_species_template(full_template)
        
        # Initialize validator
        logger.info("Initializing LLM clients...")
        self.validator = SpeciesValidator(
            log_dir=log_dir,
            openai_api_key=openai_api_key,
            anthropic_api_key=anthropic_api_key,
            openai_model=openai_model,
            anthropic_model=anthropic_model,
            validator_model=validator_model,
            max_iterations=max_iterations,
            confidence_threshold=confidence_threshold
        )
        
        # Statistics tracking
        self.stats = {
            "total_species": 0,
            "successful": 0,
            "failed": 0,
            "low_confidence": 0,
            "no_pdfs": 0,
            "errors": [],
            "processing_times": []
        }
    
    def run(
        self,
        species_filter: Optional[List[str]] = None,
        skip_existing: bool = False,
        dry_run: bool = False,
        limit: Optional[int] = None,
        start_from: Optional[str] = None,
        retry_from: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Run the complete generation pipeline.
        
        Args:
            species_filter: Optional list of species to process (None = all).
            skip_existing: Skip species that already have JSON files.
            dry_run: Only show what would be processed, don't actually generate.
            
        Returns:
            Processing summary dictionary.
        """
        start_time = datetime.now()
        logger.info("=" * 60)
        logger.info("AUTOMATED SPECIES JSON GENERATION SYSTEM")
        logger.info("=" * 60)
        
        # Step 1: Extract species list from Excel
        # Import here to avoid slow imports before logging is configured.
        from excel_parser import extract_species_from_excel
        from json_writer import write_processing_summary

        logger.info("Step 1: Extracting species from Excel...")
        try:
            all_species = extract_species_from_excel(self.excel_path)
            logger.info(f"Found {len(all_species)} unique species in Excel")
        except Exception as e:
            fallback_excel = str(Path(self.excel_path).with_name("Species initial list.xlsx"))
            logger.warning(f"Failed to read Excel file '{self.excel_path}': {e}")
            logger.warning(f"Falling back to '{fallback_excel}'")
            try:
                self.excel_path = fallback_excel
                all_species = extract_species_from_excel(self.excel_path)
                logger.info(f"Found {len(all_species)} unique species in Excel")
            except Exception as e2:
                logger.error(f"Failed to read fallback Excel file: {e2}")
                return {"error": str(e2)}
        
        # Apply filter if provided
        # NOTE: When --species is provided, we process EXACTLY those names.
        # We still try to map each requested name onto the Excel-extracted canonical
        # spelling (case/spacing differences), but we do not drop a requested species
        # just because it isn't present in the Excel.
        if species_filter:
            def _key(s: str) -> str:
                return " ".join(s.strip().split()).casefold()

            excel_by_key = {_key(s): s for s in all_species}
            resolved: List[str] = []
            for raw in species_filter:
                k = _key(raw)
                if k in excel_by_key:
                    resolved.append(excel_by_key[k])
                else:
                    logger.warning(
                        f"Requested species not found in Excel list; processing as-provided: '{raw}'"
                    )
                    resolved.append(raw)

            # De-dupe while preserving order
            seen = set()
            species_list = []
            for s in resolved:
                k = _key(s)
                if k in seen:
                    continue
                seen.add(k)
                species_list.append(s)

            logger.info(f"Filtered to {len(species_list)} requested species")
        else:
            species_list = all_species

        # Optionally start from a specific species name (alphabetical order).
        # Note: extract_species_from_excel returns a sorted list.
        if start_from and retry_from:
            raise ValueError("Only one of start_from or retry_from may be provided")

        effective_start = retry_from or start_from
        if effective_start:
            target_key = effective_start.strip().casefold()
            idx = None
            for i, sp in enumerate(species_list):
                if sp.strip().casefold() == target_key:
                    idx = i
                    break
            if idx is None:
                raise ValueError(
                    f"start_from species not found in extracted list: '{effective_start}'"
                )
            species_list = species_list[idx:]
            logger.info(
                f"Starting from species [{idx+1}/{len(all_species)}]: {species_list[0]}"
            )

            # If retry_from is specified, ensure we re-generate that first species even
            # when --skip-existing is enabled by deleting its existing output file.
            if retry_from:
                try:
                    from json_writer import species_name_to_filename

                    output_path = Path(self.output_dir)
                    filename = species_name_to_filename(species_list[0])
                    filepath = output_path / filename
                    if filepath.exists():
                        filepath.unlink()
                        logger.info(f"Deleted existing JSON to retry: {filepath}")
                except Exception as e:
                    logger.warning(
                        f"Failed to delete existing JSON for retry_from '{species_list[0]}': {e}"
                    )
        
        # Check for existing files if skip_existing
        if skip_existing:
            species_list = self._filter_existing(species_list)
            logger.info(f"After filtering existing: {len(species_list)} species to process")

        # Apply limit (useful for small batch runs)
        if limit is not None:
            if limit < 0:
                limit = 0
            species_list = species_list[:limit]
            logger.info(f"After applying limit: {len(species_list)} species to process")
        
        self.stats["total_species"] = len(species_list)
        
        if dry_run:
            logger.info("DRY RUN - Showing species to process:")
            for sp in species_list:
                logger.info(f"  - {sp}")
            return {"dry_run": True, "species": species_list}
        
        # Step 2-6: Process each species
        for idx, species_name in enumerate(species_list, start=1):
            logger.info(f"\n{'='*60}")
            logger.info(f"Processing [{idx}/{len(species_list)}]: {species_name}")
            logger.info("=" * 60)
            
            species_start = datetime.now()
            
            try:
                result = self._process_species(species_name)
                
                if result.status in ["APPROVED", "APPROVED_WITH_RESOLUTION"]:
                    self.stats["successful"] += 1
                elif result.status == "LOW_CONFIDENCE":
                    self.stats["low_confidence"] += 1
                    self.stats["successful"] += 1  # Still save it
                else:
                    self.stats["failed"] += 1
                    self.stats["errors"].append({
                        "species": species_name,
                        "status": result.status,
                        "errors": result.errors
                    })
                
            except Exception as e:
                logger.error(f"Unexpected error processing {species_name}: {e}")
                self.stats["failed"] += 1
                self.stats["errors"].append({
                    "species": species_name,
                    "error": str(e)
                })
            
            species_duration = (datetime.now() - species_start).total_seconds()
            self.stats["processing_times"].append({
                "species": species_name,
                "duration_seconds": species_duration
            })
            
            logger.info(f"Completed {species_name} in {species_duration:.1f}s")
        
        # Generate summary
        total_duration = (datetime.now() - start_time).total_seconds()
        
        summary = {
            "run_timestamp": start_time.isoformat(),
            "total_duration_seconds": total_duration,
            "total_species": self.stats["total_species"],
            "successful": self.stats["successful"],
            "failed": self.stats["failed"],
            "low_confidence": self.stats["low_confidence"],
            "no_pdfs": self.stats["no_pdfs"],
            "success_rate": (self.stats["successful"] / self.stats["total_species"] * 100) if self.stats["total_species"] > 0 else 0,
            "errors": self.stats["errors"],
            "processing_times": self.stats["processing_times"]
        }
        
        # Write summary
        summary_path = write_processing_summary(summary, self.output_dir)
        
        logger.info("\n" + "=" * 60)
        logger.info("PROCESSING COMPLETE")
        logger.info("=" * 60)
        logger.info(f"Total species: {summary['total_species']}")
        logger.info(f"Successful: {summary['successful']}")
        logger.info(f"Failed: {summary['failed']}")
        logger.info(f"Low confidence: {summary['low_confidence']}")
        logger.info(f"Success rate: {summary['success_rate']:.1f}%")
        logger.info(f"Total duration: {total_duration:.1f}s")
        logger.info(f"Summary saved to: {summary_path}")
        
        return summary
    
    def _process_species(self, species_name: str) -> "ValidationResult":
        """
        Process a single species through the full pipeline.
        
        Args:
            species_name: The species to process.
            
        Returns:
            ValidationResult from the validation process.
        """
        # Step 2: Discover and extract PDFs
        # Import here to avoid slow imports before logging is configured.
        from json_writer import write_species_json
        from pdf_extractor import extract_evidence_for_species, summarize_evidence

        logger.info(f"Extracting PDF evidence for {species_name}...")
        evidence = extract_evidence_for_species(self.pdf_base_dir, species_name)
        
        if not evidence.combined_text:
            from validator import ValidationResult

            logger.warning(f"No PDF evidence found for {species_name}")
            self.stats["no_pdfs"] += 1
            # Return a minimal result
            return ValidationResult(
                species_name=species_name,
                final_json={},
                status="NO_EVIDENCE",
                confidence_score=0.0,
                iterations_used=0,
                resolved_conflicts=[],
                errors=["No PDF evidence found"]
            )
        
        logger.info(summarize_evidence(evidence))
        
        # Steps 3-5: Validate with multi-LLM
        logger.info(f"Running multi-LLM validation for {species_name}...")
        result = self.validator.validate_species(
            species_name=species_name,
            template=self.template,
            evidence_text=evidence.combined_text
        )
        
        # Log validation summary
        from validator import format_validation_summary

        logger.info(format_validation_summary(result))
        
        # Step 6: Write output
        if result.final_json:
            # Deterministic post-processing for computed fields
            try:
                from flower_size import apply_flower_size_class

                apply_flower_size_class(result.final_json)
            except Exception as e:
                logger.warning(f"Flower size post-processing failed for {species_name}: {e}")

            output_path = write_species_json(
                species_json=result.final_json,
                species_name=species_name,
                output_dir=self.output_dir
            )
            logger.info(f"Written JSON to: {output_path}")

            # Log validation_report (spec: logged, not saved)
            logger.info(
                "validation_report="
                + json.dumps(
                    {
                        "status": result.status,
                        "resolved_conflicts": result.resolved_conflicts,
                        "confidence_score": result.confidence_score,
                        "iterations_used": result.iterations_used,
                    },
                    ensure_ascii=False,
                )
            )
        
        return result
    
    def _filter_existing(self, species_list: List[str]) -> List[str]:
        """
        Filter out species that already have JSON files.
        
        Args:
            species_list: List of species names.
            
        Returns:
            Filtered list without existing species.
        """
        filtered = []
        output_path = Path(self.output_dir)

        from json_writer import species_name_to_filename

        for species in species_list:
            filename = species_name_to_filename(species)
            filepath = output_path / filename
            
            if not filepath.exists():
                filtered.append(species)
            else:
                logger.debug(f"Skipping existing: {species}")
        
        return filtered


def main():
    """Main entry point."""
    # Load environment variables
    loaded_env_files = load_environment()
    
    parser = argparse.ArgumentParser(
        description="Automated Species JSON Generation System",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python main.py                           # Process all species
  python main.py --species "Aquilegia canadensis"  # Process specific species
  python main.py --skip-existing           # Skip species with existing JSONs
  python main.py --dry-run                 # Show what would be processed
  python main.py --verbose                 # Enable debug logging
        """
    )
    
    # Compute default paths relative to project root
    _project_root = Path(__file__).resolve().parent.parent
    _default_template = str(Path(__file__).resolve().parent / "template.json")
    _default_excel = str(_project_root / "Species initial list.xlsx")
    _default_pdf_dir = str(_project_root / "data" / "pdfs")
    _default_output_dir = str(_project_root / "output" / "json")
    _default_log_dir = str(_project_root / "logs")
    
    parser.add_argument(
        "--template",
        default=_default_template,
        help="Path to the JSON template file"
    )
    parser.add_argument(
        "--excel",
        default=_default_excel,
        help="Path to the Excel file with species names"
    )
    parser.add_argument(
        "--pdf-dir",
        default=_default_pdf_dir,
        help="Base directory to search for PDFs"
    )
    parser.add_argument(
        "--output-dir",
        default=_default_output_dir,
        help="Directory for output JSON files"
    )
    parser.add_argument(
        "--log-dir",
        default=_default_log_dir,
        help="Directory for log files"
    )
    parser.add_argument(
        "--species",
        nargs="+",
        help="Specific species to process (space-separated)"
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Process only the first N species from Excel (after filters)."
    )
    parser.add_argument(
        "--start-from",
        default=None,
        help="Start processing from this species name in the extracted alphabetical list (inclusive).",
    )
    parser.add_argument(
        "--retry-from",
        default=None,
        help="Like --start-from, but also re-generates that first species even if its JSON already exists.",
    )
    parser.add_argument(
        "--skip-existing",
        action="store_true",
        help="Skip species that already have JSON files"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show what would be processed without generating"
    )
    parser.add_argument(
        "--verbose", "-v",
        action="store_true",
        help="Enable verbose (DEBUG) logging"
    )
    parser.add_argument(
        "--max-iterations",
        type=int,
        default=3,
        help="Maximum validation iterations (default: 3)"
    )
    parser.add_argument(
        "--confidence-threshold",
        type=float,
        default=0.90,
        help="Minimum confidence threshold (default: 0.90)"
    )
    parser.add_argument(
        "--openai-model",
        default="gpt-5.2",
        help="OpenAI model to use (default: gpt-5.2)"
    )
    parser.add_argument(
        "--anthropic-model",
        default="claude-sonnet-4.5",
        help="Anthropic model for generator (default: claude-sonnet-4.5)"
    )
    parser.add_argument(
        "--validator-model",
        default="gpt-5.2",
        help="Model for validator/arbitrator (default: gpt-5.2)"
    )
    
    args = parser.parse_args()
    
    # Setup logging
    setup_logging(args.log_dir, args.verbose)

    # Enable stack dumps for diagnosing hangs: `kill -USR1 <pid>`
    try:
        faulthandler.enable(all_threads=True)
        faulthandler.register(signal.SIGUSR1, all_threads=True)
        logger.info("Faulthandler enabled (send SIGUSR1 to dump stacks)")
    except Exception as e:
        logger.debug(f"Faulthandler not enabled: {e}")

    if loaded_env_files:
        logger.info(f"Loaded environment from: {', '.join(loaded_env_files)}")
    else:
        logger.warning(
            "No .env file found in JSON/.env or repo root; relying on existing environment variables."
        )
    
    # Validate API keys
    openai_key = os.getenv("OPENAI_API_KEY")
    anthropic_key = os.getenv("ANTHROPIC_API_KEY")
    
    if not openai_key:
        logger.error("OPENAI_API_KEY not set in environment")
        sys.exit(1)
    if not anthropic_key:
        logger.error("ANTHROPIC_API_KEY not set in environment")
        sys.exit(1)
    
    # Initialize and run generator
    try:
        generator = SpeciesJSONGenerator(
            template_path=args.template,
            excel_path=args.excel,
            pdf_base_dir=args.pdf_dir,
            output_dir=args.output_dir,
            log_dir=args.log_dir,
            openai_api_key=openai_key,
            anthropic_api_key=anthropic_key,
            openai_model=args.openai_model,
            anthropic_model=args.anthropic_model,
            validator_model=args.validator_model,
            max_iterations=args.max_iterations,
            confidence_threshold=args.confidence_threshold
        )
        
        summary = generator.run(
            species_filter=args.species,
            skip_existing=args.skip_existing,
            dry_run=args.dry_run,
            limit=args.limit,
            start_from=args.start_from,
            retry_from=args.retry_from,
        )
        
        # Exit with appropriate code
        if summary.get("error"):
            sys.exit(1)
        elif summary.get("failed", 0) > 0:
            sys.exit(2)
        else:
            sys.exit(0)
            
    except Exception as e:
        logger.exception(f"Fatal error: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
