#!/usr/bin/env python3
"""
Web Scraper for Species Information

Searches trusted sources (.edu, .gov) for species information and saves
relevant webpages as PDFs for downstream processing.

Author: Pollinator Yard
"""

import os
import json
from pathlib import Path
from urllib.parse import unquote
import time

from playwright.sync_api import sync_playwright
from dotenv import load_dotenv

# Load environment variables from project root or local .env
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_env_paths = [
    Path(__file__).parent / ".env",
    _PROJECT_ROOT / ".env",
]
for env_path in _env_paths:
    if env_path.exists():
        load_dotenv(env_path)
        break

# Output directory (relative to project root)
OUTPUT_DIR = _PROJECT_ROOT / "output" / "pdfs" / "web_sources"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

# Trusted domains
TRUSTED_DOMAINS = [
    '.edu', '.gov', 'usda.gov', 'extension',
    'missouribotanicalgarden.org', 'plants.usda.gov',
    'wildflower.org', 'audubon.org', 'nwf.org'
]

def is_trusted_url(url):
    """Check if URL is from a trusted source"""
    return any(domain in url.lower() for domain in TRUSTED_DOMAINS)

def search_and_save_pdfs(species_name, scientific_name, playwright):
    """Search for species and save relevant pages as PDFs"""
    
    browser = playwright.chromium.launch(headless=True)
    context = browser.new_context(user_agent='Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36')
    page = context.new_page()
    
    # Search queries - Using DuckDuckGo instead of Google
    queries = [
        f"{scientific_name} plant care USDA zones deer resistant site:edu OR site:gov",
        f"{scientific_name} native plant growing guide maintenance site:extension.edu"
    ]
    
    saved_pdfs = []
    
    for query_idx, query in enumerate(queries, 1):
        try:
            # DuckDuckGo search (more automation-friendly)
            search_url = f"https://html.duckduckgo.com/html/?q={query.replace(' ', '+')}"
            page.goto(search_url, timeout=15000)
            time.sleep(2)
            
            # Get search result links from DuckDuckGo
            urls = []
            
            # DuckDuckGo result links are in <a class="result__url">
            result_links = page.query_selector_all('a.result__url')
            for link in result_links:
                try:
                    href = link.get_attribute('href')
                    if href and href.startswith('http'):
                        urls.append(href)
                except:
                    pass
            
            # Filter to trusted URLs
            trusted_urls = [url for url in urls if is_trusted_url(url)]
            
            print(f"      Query {query_idx}: Found {len(urls)} total URLs, {len(trusted_urls)} trusted")
            
            # Debug: show sample URLs if none are trusted
            if len(urls) > 0 and len(trusted_urls) == 0:
                print(f"        Sample URLs found: {urls[:3]}")
            
            # Save up to 2 PDFs per query
            for url_idx, url in enumerate(trusted_urls[:2], 1):
                try:
                    print(f"        [{url_idx}] {url[:70]}...")
                    
                    # Load page
                    page.goto(url, timeout=15000, wait_until='networkidle')
                    time.sleep(1)
                    
                    # Check if page mentions the species
                    page_text = page.inner_text('body')
                    if scientific_name.lower() not in page_text.lower() and species_name.lower() not in page_text.lower():
                        print(f"            ✗ Species not mentioned")
                        continue
                    
                    # Save as PDF
                    safe_name = species_name.replace(' ', '_')
                    pdf_filename = f"{safe_name}_source{query_idx}_{url_idx}.pdf"
                    pdf_path = OUTPUT_DIR / pdf_filename
                    
                    page.pdf(path=str(pdf_path), format='A4')
                    print(f"            ✓ Saved: {pdf_filename}")
                    
                    saved_pdfs.append({
                        'filename': pdf_filename,
                        'url': url,
                        'query': query
                    })
                    
                except Exception as e:
                    print(f"            ✗ Failed: {str(e)[:50]}")
                
                time.sleep(1)
        
        except Exception as e:
            print(f"      ✗ Query {query_idx} failed: {str(e)[:50]}")
    
    browser.close()
    return saved_pdfs

def process_species(species_data, playwright):
    """Process one species"""
    species = species_data['species']
    scientific = species_data.get('scientific_name', species)
    missing = species_data.get('missing_fields', [])
    
    # Check if has priority missing fields
    priority_fields = ['deer_resistant', 'maintenance', 'usda_zones', 'care_summary', 'what_else_matters']
    has_priority = any(f in priority_fields for f in missing)
    
    if not has_priority:
        return None
    
    print(f"🌿 {species} ({scientific})")
    print(f"   Missing: {', '.join(missing[:5])}{'...' if len(missing) > 5 else ''}")
    
    # Search and save PDFs
    saved_pdfs = search_and_save_pdfs(species, scientific, playwright)
    
    if not saved_pdfs:
        print(f"   ✗ No PDFs saved\n")
        return None
    
    print(f"   ✅ Saved {len(saved_pdfs)} PDFs\n")
    
    # Save metadata
    metadata = {
        'species': species,
        'scientific_name': scientific,
        'missing_fields': missing,
        'pdfs': saved_pdfs,
        'timestamp': time.strftime('%Y-%m-%d %H:%M:%S')
    }
    
    metadata_file = OUTPUT_DIR / f"{species.replace(' ', '_')}_metadata.json"
    with open(metadata_file, 'w') as f:
        json.dump(metadata, f, indent=2)
    
    return metadata

def main():
    """Main entry point for the web scraper."""
    print("=" * 80)
    print("SPECIES WEB SCRAPER - Save Relevant Pages as PDFs")
    print("=" * 80)
    
    # Load species data from command line argument or default location
    import sys
    
    if len(sys.argv) > 1:
        species_file = sys.argv[1]
    else:
        species_file = str(_PROJECT_ROOT / "data" / "species_validation.json")
        print(f"\nUsage: python web_scraper.py <species_json_file>")
        print(f"Using default: {species_file}\n")
    
    if not Path(species_file).exists():
        print(f"\nERROR: Species file not found: {species_file}")
        print("Please provide a JSON file with species data.")
        sys.exit(1)
    
    with open(species_file) as f:
        data = json.load(f)
    
    # Support different JSON structures
    if 'detailed_results' in data:
        species_list = data['detailed_results']
    elif 'species' in data:
        species_list = data['species']
    elif isinstance(data, list):
        species_list = data
    else:
        print("ERROR: Unrecognized JSON structure")
        sys.exit(1)
    
    # Limit processing for testing (set to None to process all)
    LIMIT = os.environ.get("SCRAPER_LIMIT")
    if LIMIT:
        species_list = species_list[:int(LIMIT)]
        print(f"\nLIMIT MODE: Processing only {len(species_list)} species\n")
    
    print(f"📊 Total species: {len(species_list)}")
    print(f"📁 Output directory: {OUTPUT_DIR}\n")
    
    # Process species
    with sync_playwright() as playwright:
        results = []
        
        for i, species in enumerate(species_list, 1):
            print(f"[{i}/{len(species_list)}]", end=' ')
            
            try:
                result = process_species(species, playwright)
                if result:
                    results.append(result)
            except Exception as e:
                print(f"   ❌ Error: {str(e)[:60]}\n")
            
            # Rate limiting
            time.sleep(3)
        
        # Summary
        print("\n" + "="*80)
        print("COMPLETE!")
        print("="*80)
        print(f"✅ Processed: {len(results)} species")
        print(f"📄 Total PDFs: {sum(len(r['pdfs']) for r in results)}")
        print(f"📁 Location: {OUTPUT_DIR}")

if __name__ == "__main__":
    main()
