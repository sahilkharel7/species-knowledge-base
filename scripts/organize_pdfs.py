#!/usr/bin/env python3
"""
Organize PDFs by Species Category

Utility script to organize downloaded PDFs into category subdirectories
based on species classification data.

Usage:
    python organize_pdfs.py [pdf_dir] [validation_json]
"""

import os
import sys
import json
import shutil
from pathlib import Path

# Default paths (relative to project root)
PROJECT_ROOT = Path(__file__).resolve().parent.parent
ADDITIONAL_INFO_DIR = PROJECT_ROOT / "output" / "pdfs" / "additional_information"
VALIDATION_FILE = PROJECT_ROOT / "data" / "species_validation.json"

# Category mapping from folder names to clean names
CATEGORY_FOLDERS = {
    "wildflower": "wildflower",
    "Shrubs": "shrubs",
    "Grasses_Sedges": "grasses_sedges",
    "Small Trees": "small_trees"
}

def main():
    """Main entry point."""
    global ADDITIONAL_INFO_DIR, VALIDATION_FILE
    
    # Allow command line arguments to override defaults
    if len(sys.argv) > 1:
        ADDITIONAL_INFO_DIR = Path(sys.argv[1])
    if len(sys.argv) > 2:
        VALIDATION_FILE = Path(sys.argv[2])
    
    print("=" * 80)
    print("ORGANIZE PDFs BY CATEGORY")
    print("=" * 80)
    print(f"\nPDF Directory: {ADDITIONAL_INFO_DIR}")
    print(f"Validation File: {VALIDATION_FILE}\n")
    
    if not VALIDATION_FILE.exists():
        print(f"ERROR: Validation file not found: {VALIDATION_FILE}")
        print("Usage: python organize_pdfs.py [pdf_dir] [validation_json]")
        sys.exit(1)
    
    # Load species data to get categories
    with open(VALIDATION_FILE) as f:
        data = json.load(f)
    
    # Create a mapping of species name to category
    species_to_category = {}
    for species_data in data['detailed_results']:
        species = species_data['species']
        category = species_data.get('category', 'unknown')
        species_to_category[species] = category
    
    print(f"\n📊 Found {len(species_to_category)} species in validation data")
    
    # Create category subdirectories
    for category in CATEGORY_FOLDERS.values():
        category_dir = ADDITIONAL_INFO_DIR / category
        category_dir.mkdir(exist_ok=True)
        print(f"✓ Created directory: {category}")
    
    # Get all PDF files
    pdf_files = list(ADDITIONAL_INFO_DIR.glob("*.pdf"))
    print(f"\n📄 Found {len(pdf_files)} PDF files to organize\n")
    
    # Move PDFs to appropriate category folders
    moved_count = {cat: 0 for cat in CATEGORY_FOLDERS.values()}
    unmapped = []
    
    for pdf_file in pdf_files:
        # Extract species name from filename (remove _NCSU.pdf suffix)
        filename = pdf_file.name
        species_name = filename.replace('_NCSU.pdf', '').replace('_', ' ')
        
        # Find category
        category = species_to_category.get(species_name)
        
        if category and category in CATEGORY_FOLDERS:
            # Map to clean category name
            clean_category = CATEGORY_FOLDERS[category]
            dest_dir = ADDITIONAL_INFO_DIR / clean_category
            dest_file = dest_dir / filename
            
            # Move file
            shutil.move(str(pdf_file), str(dest_file))
            moved_count[clean_category] += 1
            print(f"   {species_name:<40} → {clean_category}")
        else:
            unmapped.append(species_name)
            print(f"   ⚠️  {species_name:<40} → UNKNOWN CATEGORY")
    
    # Summary
    print("\n" + "="*80)
    print("SUMMARY")
    print("="*80)
    for category, count in moved_count.items():
        print(f"  {category:<20}: {count} PDFs")
    
    if unmapped:
        print(f"\n⚠️  {len(unmapped)} files could not be categorized")
    
    print(f"\n✅ Organization complete!")
    print(f"📁 Location: {ADDITIONAL_INFO_DIR}")

if __name__ == "__main__":
    main()
