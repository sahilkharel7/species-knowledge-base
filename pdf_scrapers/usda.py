#!/usr/bin/env python3
"""
USDA Plant Species Fact Sheet PDF Downloader

Downloads USDA plant species fact sheet PDFs directly from the official
USDA PLANTS database.

Installation:
    pip install requests

Usage:
    python USDA.py
"""

# Required installations (run these first if not installed):
# pip install requests

import re
import sys
from pathlib import Path
from urllib.parse import quote

import requests


# Constants
USDA_SEARCH_API_URL = "https://plantsservices.sc.egov.usda.gov/api/PlantSearch"
USDA_FACTSHEET_BASE_URL = "https://plants.usda.gov/DocumentLibrary/factsheet/pdf"
USDA_PLANTGUIDE_BASE_URL = "https://plants.usda.gov/DocumentLibrary/plantguide/pdf"

# Path configuration (relative to project root)
SCRIPT_DIR = Path(__file__).parent.resolve()
PROJECT_ROOT = SCRIPT_DIR.parent
OUTPUT_DIR = PROJECT_ROOT / "output" / "pdfs" / "usda"
SPECIES_CSV = SCRIPT_DIR / "species.csv"


def search_usda_plant(search_name: str) -> dict | None:
    """
    Search for a plant in the USDA database using the official API.
    
    Args:
        search_name: Scientific name to search for (e.g., "Aquilegia canadensis")
    
    Returns:
        dict with 'symbol' and 'scientific_name' if found, None otherwise.
    
    Raises:
        SystemExit: If API request fails.
    """
    print(f"Searching USDA database for '{search_name}'...")
    print(f"  API: {USDA_SEARCH_API_URL}")
    
    # URL encode the search term
    encoded_search = quote(search_name)
    url = f"{USDA_SEARCH_API_URL}?searchText={encoded_search}&pageSize=50&offset=0"
    
    try:
        response = requests.get(url, timeout=30)
        response.raise_for_status()
    except requests.RequestException as e:
        print(f"\nERROR: Failed to query USDA API.")
        print(f"  Reason: {e}")
        sys.exit(1)
    
    try:
        results = response.json()
    except ValueError as e:
        print(f"\nERROR: Invalid response from USDA API.")
        print(f"  Reason: {e}")
        sys.exit(1)
    
    if not results:
        return None
    
    # Normalize search term for matching
    search_normalized = normalize_scientific_name(search_name).lower()
    
    # Look for best match - prefer exact species-level matches
    best_match = None
    
    for result in results:
        plant = result.get('Plant', {})
        if not plant:
            continue
        
        symbol = plant.get('Symbol', '')
        raw_name = plant.get('ScientificName', '')
        rank = plant.get('Rank', '')
        
        # Strip HTML tags from scientific name
        clean_name = re.sub(r'<[^>]+>', '', raw_name)
        normalized = normalize_scientific_name(clean_name).lower()
        
        # Exact match at species level is best
        if normalized == search_normalized and rank == 'Species':
            return {
                'symbol': symbol,
                'scientific_name': clean_name
            }
        
        # Otherwise take first species-level match that starts with search term
        if best_match is None and normalized.startswith(search_normalized):
            if rank == 'Species':
                best_match = {
                    'symbol': symbol,
                    'scientific_name': clean_name
                }
    
    # If no species match, take first result
    if best_match is None and results:
        plant = results[0].get('Plant', {})
        if plant:
            raw_name = plant.get('ScientificName', '')
            clean_name = re.sub(r'<[^>]+>', '', raw_name)
            best_match = {
                'symbol': plant.get('Symbol', ''),
                'scientific_name': clean_name
            }
    
    return best_match


def normalize_scientific_name(name: str) -> str:
    """
    Normalize a scientific name to 'Genus species' format.
    
    Strips author names, subspecies designations, and other qualifiers.
    
    Args:
        name: Raw scientific name from USDA (e.g., "Aquilegia canadensis L.")
    
    Returns:
        Normalized name (e.g., "Aquilegia canadensis")
    """
    if not name or name == 'nan':
        return ''
    
    # Remove content in parentheses
    name = re.sub(r'\([^)]*\)', '', name)
    
    # Split and take first two words (Genus species)
    parts = name.strip().split()
    
    if len(parts) >= 2:
        # Handle special cases like "×" for hybrids
        genus = parts[0]
        species_idx = 1
        
        # Skip hybrid marker if present
        if parts[0] == '×' or parts[0].startswith('×'):
            if len(parts) >= 3:
                genus = parts[0] + parts[1] if parts[0] == '×' else parts[0]
                species_idx = 2 if parts[0] == '×' else 1
        
        if species_idx < len(parts):
            species = parts[species_idx]
            # Only include species epithet (lowercase, no author initials)
            if species.islower() or (len(species) > 1 and species[0].isupper() and species[1:].islower()):
                # Check if it looks like an author name (starts with capital, short)
                if not (len(species) <= 3 and species[0].isupper()):
                    return f"{genus} {species}".strip()
        
        return genus
    elif len(parts) == 1:
        return parts[0]
    
    return ''


def sanitize_filename(name: str) -> str:
    """
    Sanitize a string for use as a cross-platform filename.
    
    Args:
        name: Raw filename string.
    
    Returns:
        Sanitized filename safe for Windows, macOS, and Linux.
    """
    # Replace problematic characters
    sanitized = re.sub(r'[<>:"/\\|?*]', '_', name)
    # Replace multiple spaces/underscores with single underscore
    sanitized = re.sub(r'[\s_]+', '_', sanitized)
    # Remove leading/trailing whitespace and dots
    sanitized = sanitized.strip(' .')
    # Limit length
    if len(sanitized) > 200:
        sanitized = sanitized[:200]
    
    return sanitized


def download_factsheet(symbol: str, output_path: Path, species_name: str) -> tuple[bool, list[str]]:
    """
    Download the USDA fact sheet and/or plant guide PDF for a species.
    
    Downloads both if available.
    
    Args:
        symbol: USDA plant symbol (e.g., "ASIN").
        output_path: Path to save the PDF.
        species_name: Species name for logging.
    
    Returns:
        Tuple of (success: bool, doc_types: list[str])
    """
    symbol_lower = symbol.lower()
    
    # Try both fact sheet and plant guide
    urls_to_try = [
        (f"{USDA_FACTSHEET_BASE_URL}/fs_{symbol_lower}.pdf", "factsheet"),
        (f"{USDA_PLANTGUIDE_BASE_URL}/pg_{symbol_lower}.pdf", "plantguide"),
    ]
    
    print(f"\nDownloading PDFs for {species_name}...")
    
    downloaded = []
    
    for url, doc_type in urls_to_try:
        print(f"  Trying {doc_type}: {url}")
        
        try:
            response = requests.get(url, timeout=30)
            
            if response.status_code == 404:
                print(f"    Not available")
                continue
            
            response.raise_for_status()
            
            # Verify it's a PDF
            content_type = response.headers.get('Content-Type', '')
            if 'pdf' not in content_type.lower() and not response.content[:4] == b'%PDF':
                print(f"    Not a valid PDF")
                continue
            
            # Update output path with correct doc type
            new_filename = output_path.name.replace('_factsheet.pdf', f'_{doc_type}.pdf')
            actual_output = output_path.parent / new_filename
            
            # Save the PDF
            with open(actual_output, 'wb') as f:
                f.write(response.content)
            
            if actual_output.exists() and actual_output.stat().st_size > 0:
                print(f"    SUCCESS: {doc_type} saved ({actual_output.stat().st_size:,} bytes)")
                downloaded.append(doc_type)
                
        except requests.RequestException as e:
            print(f"    Failed: {e}")
            continue
    
    if not downloaded:
        print(f"  ERROR: No fact sheet or plant guide available for this species.")
    
    return len(downloaded) > 0, downloaded


def main():
    """Main entry point for the USDA PDF downloader."""
    print("=" * 60)
    print("USDA Plant Species Fact Sheet PDF Downloader")
    print("=" * 60)
    
    # Check if species.csv exists
    if not SPECIES_CSV.exists():
        print(f"\nERROR: Species file not found: {SPECIES_CSV}")
        sys.exit(1)
    
    # Read species from CSV file
    print(f"\nReading species from: {SPECIES_CSV}")
    with open(SPECIES_CSV, 'r') as f:
        species_list = [line.strip() for line in f if line.strip()]
    
    if not species_list:
        print("\nERROR: No species found in CSV file.")
        sys.exit(1)
    
    print(f"  Found {len(species_list)} species to process.")
    
    # Create output directory
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    
    # Track results
    successful = []
    failed = []
    
    # Process each species
    for i, species_input in enumerate(species_list, 1):
        print("\n" + "-" * 60)
        print(f"Processing {i}/{len(species_list)}: {species_input}")
        print("-" * 60)
        
        # Search USDA API for the plant
        result = search_usda_plant(species_input)
        
        if not result:
            print(f"\nERROR: Species '{species_input}' not found in USDA database.")
            failed.append((species_input, "Not found in USDA database"))
            continue
        
        symbol = result['symbol']
        scientific_name = result['scientific_name']
        
        print(f"  Found: {scientific_name}")
        print(f"  USDA symbol: {symbol}")
        
        # Generate filename
        normalized_name = normalize_scientific_name(species_input)
        safe_name = sanitize_filename(normalized_name)
        output_filename = f"{safe_name}_{symbol}_factsheet.pdf"
        output_path = OUTPUT_DIR / output_filename
        
        # Download the fact sheet PDF
        success, doc_types = download_factsheet(symbol, output_path, normalized_name)
        
        if success:
            successful.append((species_input, symbol, doc_types))
        else:
            failed.append((species_input, "No fact sheet or plant guide available"))
    
    # Print summary
    print("\n" + "=" * 60)
    print("DOWNLOAD SUMMARY")
    print("=" * 60)
    print(f"\n  Total species: {len(species_list)}")
    print(f"  Successful: {len(successful)}")
    print(f"  Failed: {len(failed)}")
    
    if successful:
        print(f"\n  Downloaded to: {OUTPUT_DIR}")
        print("\n  Successful downloads:")
        for species, symbol, doc_types in successful:
            print(f"    ✓ {species} ({symbol}) - {', '.join(doc_types)}")
    
    if failed:
        print("\n  Failed downloads:")
        for species, reason in failed:
            print(f"    ✗ {species} - {reason}")
    
    print()


if __name__ == "__main__":
    main()
