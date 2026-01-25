"""
JSON Writer Module

Handles writing validated JSON files to disk with proper formatting.
Provides template loading, output validation, and backup functionality.
"""

import json
import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)


def ensure_output_directory(output_dir: str) -> Path:
    """
    Ensure the output directory exists, creating it if necessary.
    
    Args:
        output_dir: Path to the output directory.
        
    Returns:
        Path object for the output directory.
    """
    path = Path(output_dir)
    path.mkdir(parents=True, exist_ok=True)
    logger.debug(f"Output directory ensured: {path}")
    return path


def species_name_to_filename(species_name: str) -> str:
    """
    Convert a species name to a valid filename.
    
    Args:
        species_name: The scientific species name.
        
    Returns:
        Filename with .json extension.
    """
    # Keep name human-readable; only strip and remove filesystem-invalid characters.
    filename = species_name.strip()
    
    # Remove problematic characters
    invalid_chars = '<>:"/\\|?*'
    for char in invalid_chars:
        filename = filename.replace(char, "")
    
    # Add .json extension
    if not filename.endswith(".json"):
        filename += ".json"
    
    return filename


def write_species_json(
    species_json: Dict[str, Any],
    species_name: str,
    output_dir: str,
    indent: int = 2
) -> str:
    """
    Write a species JSON to file.
    
    Args:
        species_json: The validated species JSON data.
        species_name: The species name (used for filename).
        output_dir: Directory to write the file to.
        indent: JSON indentation level.
        
    Returns:
        Path to the written file.
        
    Raises:
        IOError: If file writing fails.
    """
    output_path = ensure_output_directory(output_dir)
    filename = species_name_to_filename(species_name)
    filepath = output_path / filename
    
    try:
        with open(filepath, 'w', encoding='utf-8') as f:
            json.dump(species_json, f, indent=indent, ensure_ascii=False)
        
        logger.info(f"Written species JSON: {filepath}")
        return str(filepath)
        
    except Exception as e:
        logger.error(f"Error writing JSON for {species_name}: {e}")
        raise IOError(f"Failed to write JSON file: {e}")


def write_validation_log(
    validation_report: Dict[str, Any],
    species_name: str,
    log_dir: str
) -> str:
    """
    Write a validation report to the log directory.
    
    Args:
        validation_report: The validation report data.
        species_name: The species name.
        log_dir: Directory for log files.
        
    Returns:
        Path to the written log file.
    """
    # Spec requirement: validation_report is logged, not saved to disk.
    # Keep this helper for backwards compatibility but do not write files.
    try:
        logger.info(
            "validation_report=" + json.dumps(validation_report, ensure_ascii=False)
        )
    except Exception as e:
        logger.warning(f"Error logging validation report for {species_name}: {e}")

    return ""


def write_processing_summary(
    summary: Dict[str, Any],
    output_dir: str,
    filename: str = "processing_summary.json"
) -> str:
    """
    Write an overall processing summary.
    
    Args:
        summary: Summary data including counts and metadata.
        output_dir: Directory to write to.
        filename: Name for the summary file.
        
    Returns:
        Path to the written file.
    """
    output_path = ensure_output_directory(output_dir)
    filepath = output_path / filename
    
    try:
        with open(filepath, 'w', encoding='utf-8') as f:
            json.dump(summary, f, indent=2, ensure_ascii=False)
        
        logger.info(f"Written processing summary: {filepath}")
        return str(filepath)
        
    except Exception as e:
        logger.error(f"Error writing processing summary: {e}")
        return ""


def load_template(template_path: str) -> Dict[str, Any]:
    """
    Load the JSON template file.
    
    Args:
        template_path: Path to the template JSON file.
        
    Returns:
        Parsed template as a dictionary.
        
    Raises:
        FileNotFoundError: If template file doesn't exist.
        json.JSONDecodeError: If template is invalid JSON.
    """
    path = Path(template_path)
    
    if not path.exists():
        raise FileNotFoundError(f"Template file not found: {template_path}")
    
    with open(path, 'r', encoding='utf-8') as f:
        template = json.load(f)
    
    logger.info(f"Loaded template from: {template_path}")
    return template


def extract_species_template(full_template: Dict[str, Any]) -> Dict[str, Any]:
    """
    Extract the species object template from the full template file.
    
    The template file has format: {"species": [{ ... species object ... }]}
    We need just the species object structure.
    
    Args:
        full_template: The complete template loaded from file.
        
    Returns:
        The species object template.
    """
    if "species" in full_template and isinstance(full_template["species"], list):
        if len(full_template["species"]) > 0:
            return full_template["species"][0]
    
    # If structure is different, return as-is
    return full_template


def validate_output_structure(
    species_json: Dict[str, Any],
    template: Dict[str, Any]
) -> bool:
    """
    Validate that the output JSON has all required template fields.
    
    Args:
        species_json: The generated species JSON.
        template: The template to validate against.
        
    Returns:
        True if structure matches, False otherwise.
    """
    def check_keys(data: Dict, ref: Dict, path: str = "") -> bool:
        for key in ref.keys():
            current_path = f"{path}.{key}" if path else key
            if key not in data:
                logger.warning(f"Missing field: {current_path}")
                return False
            if isinstance(ref[key], dict) and ref[key]:
                if not isinstance(data[key], dict):
                    logger.warning(f"Type mismatch at {current_path}: expected dict")
                    return False
                if not check_keys(data[key], ref[key], current_path):
                    return False
        return True
    
    return check_keys(species_json, template)


def create_backup(filepath: str) -> Optional[str]:
    """
    Create a backup of an existing file before overwriting.
    
    Args:
        filepath: Path to the file to backup.
        
    Returns:
        Path to backup file, or None if no backup needed.
    """
    path = Path(filepath)
    
    if not path.exists():
        return None
    
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_name = f"{path.stem}_backup_{timestamp}{path.suffix}"
    backup_path = path.parent / backup_name
    
    try:
        import shutil
        shutil.copy2(filepath, backup_path)
        logger.debug(f"Created backup: {backup_path}")
        return str(backup_path)
    except Exception as e:
        logger.warning(f"Failed to create backup: {e}")
        return None


if __name__ == "__main__":
    import sys
    
    logging.basicConfig(level=logging.INFO)
    
    # Use command line argument or default to local template
    if len(sys.argv) > 1:
        template_path = sys.argv[1]
    else:
        template_path = str(Path(__file__).resolve().parent / "template.json")
    
    try:
        template = load_template(template_path)
        species_template = extract_species_template(template)
        print("Template loaded successfully.")
        print(f"Top-level keys: {list(species_template.keys())}")
    except Exception as e:
        print(f"Error: {e}")
