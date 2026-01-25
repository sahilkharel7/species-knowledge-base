#!/usr/bin/env python3
"""
Shared Utilities

Common functions for CSV handling, file operations, logging,
validation, and metadata management shared across all modules.
"""

import re
import csv
import json
import logging
from pathlib import Path
from datetime import datetime, timezone
from typing import Optional, List, Any


# =============================================================================
# LOGGING CONFIGURATION
# =============================================================================

def setup_logging(
    name: str,
    log_file: Optional[str] = None,
    level: int = logging.INFO
) -> logging.Logger:
    """
    Configure and return a logger with consistent formatting.
    
    Args:
        name: Logger name (typically __name__ or script name)
        log_file: Optional path to log file
        level: Logging level (default: INFO)
    
    Returns:
        Configured Logger instance
    """
    logger = logging.getLogger(name)
    logger.setLevel(level)
    
    # Clear existing handlers to avoid duplicates
    logger.handlers.clear()
    
    # Console handler
    console_handler = logging.StreamHandler()
    console_handler.setLevel(level)
    console_format = logging.Formatter(
        '%(asctime)s - %(levelname)s - %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    console_handler.setFormatter(console_format)
    logger.addHandler(console_handler)
    
    # File handler (if specified)
    if log_file:
        file_handler = logging.FileHandler(log_file, encoding='utf-8')
        file_handler.setLevel(level)
        file_format = logging.Formatter(
            '%(asctime)s - %(name)s - %(levelname)s - %(message)s'
        )
        file_handler.setFormatter(file_format)
        logger.addHandler(file_handler)
    
    return logger


# =============================================================================
# CSV HANDLING
# =============================================================================

def read_species_csv(
    csv_path: str,
    species_column: int = 0,
    skip_header: bool = True
) -> List[str]:
    """
    Read species names from a CSV file with header detection.
    
    Automatically detects and skips header rows that contain common
    header terms like 'species', 'name', 'scientific', etc.
    
    Args:
        csv_path: Path to the CSV file
        species_column: Column index containing species names (default: 0)
        skip_header: Whether to auto-detect and skip headers (default: True)
    
    Returns:
        List of species names (cleaned, non-empty)
    
    Raises:
        FileNotFoundError: If CSV file does not exist
        ValueError: If CSV file is empty or malformed
    """
    path = Path(csv_path)
    if not path.exists():
        raise FileNotFoundError(f"CSV file not found: {csv_path}")
    
    species_list = []
    header_patterns = [
        r'^species',
        r'^scientific[\s_-]*name',
        r'^name$',
        r'^taxon',
        r'^genus[\s_-]*species',
        r'^latin[\s_-]*name',
    ]
    header_regex = re.compile('|'.join(header_patterns), re.IGNORECASE)
    
    with open(path, 'r', encoding='utf-8') as file:
        reader = csv.reader(file)
        
        for row_num, row in enumerate(reader, 1):
            if not row:
                continue
            
            # Get the value from the species column
            if species_column >= len(row):
                continue
            
            value = row[species_column].strip()
            
            if not value:
                continue
            
            # Skip header rows (first few rows only)
            if skip_header and row_num <= 2:
                if header_regex.search(value):
                    continue
            
            # Basic validation: species names have at least genus (one word)
            # and typically genus + species (two words)
            if value and not value.isdigit():
                species_list.append(value)
    
    if not species_list:
        raise ValueError(f"No valid species names found in: {csv_path}")
    
    return species_list


# =============================================================================
# FILENAME SANITIZATION
# =============================================================================

def sanitize_filename(name: str, max_length: int = 200) -> str:
    """
    Convert a string to a safe cross-platform filename.
    
    Args:
        name: The string to sanitize
        max_length: Maximum filename length (default: 200)
    
    Returns:
        Sanitized filename safe for Windows, macOS, and Linux
    """
    if not name or name == 'nan':
        return 'unknown'
    
    # Replace spaces with underscores
    sanitized = name.strip().replace(' ', '_')
    
    # Remove characters problematic for filesystems
    # Windows: < > : " / \ | ? *
    # macOS/Linux: / and null
    invalid_chars = r'[<>:"/\\|?*\x00-\x1f]'
    sanitized = re.sub(invalid_chars, '_', sanitized)
    
    # Replace multiple underscores with single
    sanitized = re.sub(r'_+', '_', sanitized)
    
    # Remove leading/trailing underscores, dots, spaces
    sanitized = sanitized.strip(' ._')
    
    # Truncate if too long
    if len(sanitized) > max_length:
        sanitized = sanitized[:max_length].rstrip('_')
    
    return sanitized if sanitized else 'unknown'


def normalize_scientific_name(name: str) -> str:
    """
    Normalize a scientific name to 'Genus species' format.
    
    Strips author names, subspecies designations, HTML tags,
    and other qualifiers.
    
    Args:
        name: Raw scientific name (e.g., "Aquilegia canadensis L.")
    
    Returns:
        Normalized name (e.g., "Aquilegia canadensis")
    """
    if not name or name == 'nan':
        return ''
    
    # Remove HTML tags
    name = re.sub(r'<[^>]+>', '', name)
    
    # Remove content in parentheses
    name = re.sub(r'\([^)]*\)', '', name)
    
    # Split and analyze parts
    parts = name.strip().split()
    
    if len(parts) >= 2:
        genus = parts[0]
        species_idx = 1
        
        # Handle hybrid markers (×)
        if parts[0] in ('×', 'x', 'X') and len(parts) >= 3:
            genus = f"×{parts[1]}"
            species_idx = 2
        elif parts[0].startswith('×'):
            genus = parts[0]
        
        if species_idx < len(parts):
            species = parts[species_idx]
            # Only include species epithet if it's lowercase (not an author name)
            if species and species[0].islower():
                return f"{genus} {species}"
        
        return genus
    
    return parts[0] if parts else ''


# =============================================================================
# METADATA MANAGEMENT
# =============================================================================

# Standard metadata schema for all sources
METADATA_SCHEMA = {
    "species": "",
    "source": "",
    "method": "",
    "status": "failed",  # success | partial | failed
    "timestamp": "",
    "file_paths": [],
    "notes": ""
}


def create_metadata(
    species: str,
    source: str,
    method: str = "unknown",
    status: str = "failed",
    file_paths: Optional[List[str]] = None,
    notes: str = "",
    **extra_fields
) -> dict:
    """
    Create a standardized metadata record for a species download.
    
    Args:
        species: Scientific name of the species
        source: Data source (Wikipedia, iNaturalist, USDA)
        method: Download method used (API, browser, etc.)
        status: Download status (success, partial, failed)
        file_paths: List of downloaded file paths
        notes: Additional notes or error messages
        **extra_fields: Additional fields to include
    
    Returns:
        Dictionary with standardized metadata
    """
    metadata = {
        "species": species,
        "source": source,
        "method": method,
        "status": status,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "file_paths": file_paths or [],
        "notes": notes
    }
    
    # Add any extra fields
    metadata.update(extra_fields)
    
    return metadata


def save_metadata(metadata: dict, output_path: str) -> bool:
    """
    Save metadata to a JSON file.
    
    Args:
        metadata: Metadata dictionary to save
        output_path: Path for the JSON file
    
    Returns:
        True if successful, False otherwise
    """
    try:
        path = Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(metadata, f, indent=2, ensure_ascii=False)
        
        return True
    except (IOError, OSError, TypeError) as e:
        logging.getLogger(__name__).error(f"Failed to save metadata: {e}")
        return False


def load_metadata(path: str) -> Optional[dict]:
    """
    Load metadata from a JSON file.
    
    Args:
        path: Path to the JSON file
    
    Returns:
        Metadata dictionary or None if failed
    """
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except (IOError, json.JSONDecodeError) as e:
        logging.getLogger(__name__).error(f"Failed to load metadata from {path}: {e}")
        return None


# =============================================================================
# VALIDATION HELPERS
# =============================================================================

def validate_species_in_content(
    species_name: str,
    content: str,
    strict: bool = False
) -> bool:
    """
    Validate that a species name appears in content.
    
    Args:
        species_name: Scientific name to look for
        content: Text content to search
        strict: If True, require exact match; if False, allow partial
    
    Returns:
        True if species name found in content
    """
    if not species_name or not content:
        return False
    
    content_lower = content.lower()
    name_lower = species_name.lower().strip()
    
    # Try exact match first
    if name_lower in content_lower:
        return True
    
    # Try with normalized spacing
    normalized_name = ' '.join(name_lower.split())
    if normalized_name in content_lower:
        return True
    
    if not strict:
        # Try genus + species separately
        parts = name_lower.split()
        if len(parts) >= 2:
            genus = parts[0]
            species = parts[1]
            # Both genus and species should appear
            if genus in content_lower and species in content_lower:
                return True
    
    return False


def is_disambiguation_page(content: str) -> bool:
    """
    Detect if content is from a disambiguation page.
    
    Args:
        content: Text or HTML content to check
    
    Returns:
        True if this appears to be a disambiguation page
    """
    if not content:
        return False
    
    content_lower = content.lower()
    
    disambiguation_markers = [
        'may refer to:',
        'can refer to:',
        'might refer to:',
        'disambiguation',
        'this is a disambiguation page',
        'topics referred to by the same term',
        'index of articles associated with the same name',
    ]
    
    for marker in disambiguation_markers:
        if marker in content_lower:
            return True
    
    return False


# =============================================================================
# FILE UTILITIES
# =============================================================================

def ensure_directory(path: str) -> Path:
    """
    Ensure a directory exists, creating it if necessary.
    
    Args:
        path: Directory path to create
    
    Returns:
        Path object for the directory
    """
    dir_path = Path(path)
    dir_path.mkdir(parents=True, exist_ok=True)
    return dir_path


def save_text_file(content: str, path: str, encoding: str = 'utf-8') -> bool:
    """
    Save text content to a file.
    
    Args:
        content: Text content to save
        path: Output file path
        encoding: File encoding (default: utf-8)
    
    Returns:
        True if successful, False otherwise
    """
    try:
        file_path = Path(path)
        file_path.parent.mkdir(parents=True, exist_ok=True)
        
        with open(file_path, 'w', encoding=encoding) as f:
            f.write(content)
        
        return file_path.exists() and file_path.stat().st_size > 0
    except (IOError, OSError) as e:
        logging.getLogger(__name__).error(f"Failed to save file {path}: {e}")
        return False


def save_json_file(data: Any, path: str) -> bool:
    """
    Save data to a JSON file.
    
    Args:
        data: Data to serialize as JSON
        path: Output file path
    
    Returns:
        True if successful, False otherwise
    """
    try:
        file_path = Path(path)
        file_path.parent.mkdir(parents=True, exist_ok=True)
        
        with open(file_path, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        
        return True
    except (IOError, TypeError, ValueError) as e:
        logging.getLogger(__name__).error(f"Failed to save JSON {path}: {e}")
        return False


# =============================================================================
# HTTP REQUEST HELPERS
# =============================================================================

DEFAULT_USER_AGENT = (
    'PollinatorYardBot/1.0 '
    '(educational/research use) '
    'Python/3.x requests'
)

DEFAULT_HEADERS = {
    'User-Agent': DEFAULT_USER_AGENT,
    'Accept': 'application/json',
}


def get_request_headers(accept_type: str = 'application/json') -> dict:
    """
    Get standard HTTP headers for API requests.
    
    Args:
        accept_type: Accept header value
    
    Returns:
        Dictionary of headers
    """
    return {
        'User-Agent': DEFAULT_USER_AGENT,
        'Accept': accept_type,
    }
