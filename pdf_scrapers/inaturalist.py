#!/usr/bin/env python3
"""
iNaturalist Species PDF Downloader
Downloads species description pages from iNaturalist as PDFs.

Collects data from all applicable iNaturalist pages including:
- Taxon Page
- Guide Taxa Pages (species-specific guides)

Reads species list from species.csv file in the same directory.

Installation:
    pip install requests playwright
    playwright install chromium

Usage:
    python iNat.py
"""

import re
import sys
import time
import requests
from pathlib import Path

# Playwright imports
try:
    from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeout
except ImportError:
    print("ERROR: Playwright is not installed.")
    print("Please run:")
    print("  pip install playwright")
    print("  playwright install chromium")
    sys.exit(1)


# Configuration
INATURALIST_API_BASE = "https://api.inaturalist.org/v1"

# Path configuration (relative to project root)
SCRIPT_DIR = Path(__file__).parent.resolve()
PROJECT_ROOT = SCRIPT_DIR.parent
OUTPUT_DIR = PROJECT_ROOT / "output" / "pdfs" / "inaturalist"
SPECIES_CSV = SCRIPT_DIR / "species.csv"

# Browser modes
HEADLESS_FOR_TAXON = True   # Taxon pages download in background (no browser window)
HEADLESS_FOR_GUIDES = False  # Guides search shows browser so you can see it working


def sanitize_filename(name: str) -> str:
    """Sanitize a string for safe filesystem usage."""
    # Replace spaces with underscores
    sanitized = name.replace(" ", "_")
    # Remove any characters that aren't alphanumeric, underscore, or hyphen
    sanitized = re.sub(r'[^\w\-]', '', sanitized)
    return sanitized


def resolve_species_from_api(scientific_name: str) -> dict | None:
    """
    Query the iNaturalist API to resolve a species by scientific name.
    
    Args:
        scientific_name: The scientific name to search for (e.g., "Aquilegia canadensis")
    
    Returns:
        Dictionary with taxon_id and canonical name, or None if not found.
    """
    print(f"\n🔍 Searching iNaturalist API for: '{scientific_name}'...")
    
    # Query the taxa endpoint
    url = f"{INATURALIST_API_BASE}/taxa"
    params = {
        "q": scientific_name,
        "rank": "species",
        "per_page": 30,
        "locale": "en"
    }
    
    try:
        response = requests.get(url, params=params, timeout=30)
        response.raise_for_status()
    except requests.RequestException as e:
        print(f"❌ API request failed: {e}")
        return None
    
    data = response.json()
    results = data.get("results", [])
    
    if not results:
        print(f"❌ No species found matching '{scientific_name}'")
        return None
    
    # Look for exact match on scientific name (case-insensitive)
    search_name_lower = scientific_name.lower().strip()
    exact_match = None
    
    for taxon in results:
        taxon_name = taxon.get("name", "").lower().strip()
        if taxon_name == search_name_lower:
            exact_match = taxon
            break
    
    if not exact_match:
        # If no exact match, show what was found
        print(f"❌ No exact match found for '{scientific_name}'")
        print("\n📋 Similar species found:")
        for i, taxon in enumerate(results[:5], 1):
            name = taxon.get("name", "Unknown")
            common = taxon.get("preferred_common_name", "No common name")
            tid = taxon.get("id", "N/A")
            print(f"   {i}. {name} ({common}) - ID: {tid}")
        return None
    
    # Extract required information
    taxon_id = exact_match.get("id")
    canonical_name = exact_match.get("name")
    common_name = exact_match.get("preferred_common_name", "No common name")
    
    print(f"✅ Found exact match!")
    print(f"   Scientific name: {canonical_name}")
    print(f"   Common name: {common_name}")
    print(f"   Taxon ID: {taxon_id}")
    
    return {
        "taxon_id": taxon_id,
        "scientific_name": canonical_name,
        "common_name": common_name
    }


def sign_in_to_inaturalist(page) -> bool:
    """
    Sign in to iNaturalist with credentials from environment variables.
    
    Requires:
        INATURALIST_USERNAME: iNaturalist username or email
        INATURALIST_PASSWORD: iNaturalist password
    
    Returns:
        True if sign-in successful, False otherwise
    """
    import os
    
    # Get credentials from environment variables
    username = os.environ.get("INATURALIST_USERNAME")
    password = os.environ.get("INATURALIST_PASSWORD")
    
    if not username or not password:
        print("   ❌ INATURALIST_USERNAME and INATURALIST_PASSWORD must be set in environment")
        return False
    
    print("   🔐 Signing in to iNaturalist...")
    
    try:
        # Navigate to sign-in page if not already there
        if "sign_in" not in page.url:
            page.goto("https://www.inaturalist.org/users/sign_in", wait_until="domcontentloaded", timeout=30000)
            time.sleep(2)
        
        # Wait for the form to load
        page.wait_for_selector('#user_email', timeout=10000)
        
        # Fill in username/email
        email_input = page.locator('#user_email')
        if email_input.is_visible():
            email_input.fill(username)
            print("   ✅ Entered username")
        else:
            print("   ❌ Could not find email input")
            return False
        
        # Fill in password
        password_input = page.locator('#user_password')
        if password_input.is_visible():
            password_input.fill(password)
            print("   ✅ Entered password")
        else:
            print("   ❌ Could not find password input")
            return False
        
        # Click the "Log In" button
        submit_btn = page.locator('input[type="submit"][value="Log In"]')
        if submit_btn.is_visible():
            submit_btn.click()
            print("   ⏳ Clicked Log In button, waiting...")
        else:
            print("   ❌ Could not find Log In button")
            return False
        
        # Wait for redirect after sign-in
        time.sleep(5)
        
        # Check if we're still on sign-in page (means sign-in failed)
        current_url = page.url
        if "sign_in" in current_url:
            # Check for error message
            error = page.locator('.alert-danger, .alert-error').text_content()
            if error:
                print(f"   ❌ Sign-in error: {error}")
            else:
                print("   ❌ Sign-in failed - still on sign-in page")
            return False
        
        print("   ✅ Sign-in successful!")
        return True
        
    except Exception as e:
        print(f"   ❌ Sign-in error: {e}")
        return False


def download_taxon_pdf_headless(taxon_id: int, scientific_name: str, pdf_path: Path) -> bool:
    """
    Download taxon page as PDF in headless mode (no browser window).
    Uses API-derived taxon_id to construct URL.
    """
    taxon_url = f"https://www.inaturalist.org/taxa/{taxon_id}"
    
    print(f"\n📥 Downloading Taxon Page (background)...")
    print(f"   🌐 URL: {taxon_url}")
    print(f"   📁 Saving to: {pdf_path.name}")
    
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=HEADLESS_FOR_TAXON)
            context = browser.new_context(
                viewport={"width": 1920, "height": 1080},
                user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
            )
            
            page = context.new_page()
            
            try:
                page.goto(taxon_url, wait_until="networkidle", timeout=60000)
            except PlaywrightTimeout:
                print("   ⚠️  Load timed out, continuing...")
            
            time.sleep(3)
            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            time.sleep(1)
            page.evaluate("window.scrollTo(0, 0)")
            time.sleep(2)
            
            page.pdf(
                path=str(pdf_path),
                format="Letter",
                print_background=True,
                margin={"top": "0.5in", "bottom": "0.5in", "left": "0.5in", "right": "0.5in"},
                scale=0.9
            )
            
            page.close()
            context.close()
            browser.close()
        
        if pdf_path.exists() and pdf_path.stat().st_size > 0:
            file_size = pdf_path.stat().st_size / 1024
            print(f"   ✅ Saved: {pdf_path.name} ({file_size:.1f} KB)")
            return True
        return False
        
    except Exception as e:
        print(f"   ❌ Failed: {e}")
        return False


def search_and_download_guides(scientific_name: str, species_dir: Path, start_index: int) -> int:
    """
    Search for guides containing this species and download them.
    Uses VISIBLE browser so user can see the search happening.
    
    Returns:
        Number of guides downloaded
    """
    print(f"\n🔍 Searching for guides containing '{scientific_name}'...")
    print(f"   🌐 Opening browser to search guides...")
    
    guides_downloaded = 0
    
    try:
        with sync_playwright() as p:
            # Launch VISIBLE browser for guide search
            browser = p.chromium.launch(headless=HEADLESS_FOR_GUIDES)
            context = browser.new_context(
                viewport={"width": 1920, "height": 1080},
                user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
            )
            
            page = context.new_page()
            
            # Go to guides page
            page.goto("https://www.inaturalist.org/guides", wait_until="domcontentloaded", timeout=30000)
            time.sleep(2)
            
            # Check if sign-in required
            if "sign_in" in page.url:
                print("   🔐 Signing in...")
                if not sign_in_to_inaturalist(page):
                    print("   ❌ Sign-in failed, skipping guide search")
                    browser.close()
                    return 0
                page.goto("https://www.inaturalist.org/guides", wait_until="domcontentloaded", timeout=30000)
                time.sleep(2)
            
            # Find search input and enter species name
            search_input = page.locator('input[name="q"]').first
            if search_input.is_visible():
                print(f"   🔎 Typing: '{scientific_name}'")
                search_input.fill(scientific_name)
                time.sleep(1)
                
                # Click Search button
                search_btn = page.locator('input[type="submit"][value="Search"]').first
                if search_btn.is_visible():
                    print("   🔎 Clicking Search...")
                    search_btn.click()
                    time.sleep(5)
                    
                    try:
                        page.wait_for_load_state("networkidle", timeout=10000)
                    except:
                        pass
            
            print(f"   📄 Search URL: {page.url}")
            
            # Check if redirected to taxon page (autocomplete issue)
            if "/taxa/" in page.url:
                print("   ⚠️  Redirected to taxon page - no guide results")
                browser.close()
                return 0
            
            # Find guide results
            guide_links = page.locator('h2.media-heading a[href*="/guides/"]').all()
            print(f"   📋 Found {len(guide_links)} guide results")
            
            if not guide_links:
                print(f"   📋 No guides found for '{scientific_name}'")
                browser.close()
                return 0
            
            # Collect guide URLs and titles
            guides_to_check = []
            found_ids = set()
            
            for link in guide_links:
                try:
                    href = link.get_attribute("href")
                    title = link.text_content().strip() if link.text_content() else ""
                    
                    if href and "/guides/" in href:
                        match = re.search(r'/guides/(\d+)', href)
                        if match:
                            guide_id = int(match.group(1))
                            if guide_id not in found_ids and title and len(title) >= 3:
                                found_ids.add(guide_id)
                                guides_to_check.append({
                                    "id": guide_id,
                                    "url": f"https://www.inaturalist.org/guides/{guide_id}",
                                    "title": title
                                })
                                print(f"   📖 Found: {title}")
                except:
                    continue
            
            # Now check each guide and download if it contains the species
            for guide in guides_to_check:
                print(f"\n   🔎 Checking guide: {guide['title']}")
                print(f"      Opening: {guide['url']}")
                
                # Navigate to the guide
                page.goto(guide['url'], wait_until="domcontentloaded", timeout=30000)
                time.sleep(3)
                
                # Check if species name appears on the page
                page_content = page.content().lower()
                species_lower = scientific_name.lower()
                
                if species_lower in page_content:
                    print(f"      ✅ Guide contains '{scientific_name}' - Downloading...")
                    
                    # Download this guide as PDF
                    pdf_index = start_index + guides_downloaded + 1
                    safe_name = sanitize_filename(scientific_name)
                    pdf_path = species_dir / f"{safe_name}_{pdf_index}.pdf"
                    
                    # Wait for page to fully load
                    time.sleep(2)
                    page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                    time.sleep(1)
                    page.evaluate("window.scrollTo(0, 0)")
                    time.sleep(1)
                    
                    # Save as PDF
                    page.pdf(
                        path=str(pdf_path),
                        format="Letter",
                        print_background=True,
                        margin={"top": "0.5in", "bottom": "0.5in", "left": "0.5in", "right": "0.5in"},
                        scale=0.9
                    )
                    
                    if pdf_path.exists() and pdf_path.stat().st_size > 0:
                        file_size = pdf_path.stat().st_size / 1024
                        print(f"      ✅ Saved: {pdf_path.name} ({file_size:.1f} KB)")
                        guides_downloaded += 1
                    else:
                        print(f"      ❌ Failed to save PDF")
                else:
                    print(f"      ❌ Guide does NOT contain '{scientific_name}' - Skipping")
            
            browser.close()
            
    except Exception as e:
        print(f"   ⚠️  Error: {e}")
    
    if guides_downloaded == 0:
        print(f"\n   📋 No matching guides downloaded for '{scientific_name}'")
    else:
        print(f"\n   📋 Downloaded {guides_downloaded} guide(s) for '{scientific_name}'")
    
    return guides_downloaded


def download_species_pdf(taxon_info: dict) -> tuple[bool, int]:
    """
    Download all iNaturalist pages for a species as PDFs.
    
    - Taxon page: Downloaded in BACKGROUND (headless)
    - Guide pages: Downloaded with VISIBLE browser (so you can see the search)
    
    Args:
        taxon_info: Dictionary containing taxon_id and scientific_name
    
    Returns:
        Tuple of (success: bool, pdf_count: int)
    """
    taxon_id = taxon_info["taxon_id"]
    scientific_name = taxon_info["scientific_name"]
    safe_name = sanitize_filename(scientific_name)
    
    # Create species-specific directory structure
    species_dir = OUTPUT_DIR / safe_name / "iNat"
    species_dir.mkdir(parents=True, exist_ok=True)
    
    print(f"\n📁 Output directory: {species_dir}")
    
    downloaded_count = 0
    
    # 1. Download taxon page in BACKGROUND (headless)
    taxon_pdf_path = species_dir / f"{safe_name}_1.pdf"
    
    if taxon_pdf_path.exists():
        print(f"\n   ⏭️  Taxon PDF already exists: {taxon_pdf_path.name}")
        downloaded_count = 1
    else:
        if download_taxon_pdf_headless(taxon_id, scientific_name, taxon_pdf_path):
            downloaded_count = 1
    
    # 2. Search and download guides with VISIBLE browser
    guides_downloaded = search_and_download_guides(scientific_name, species_dir, downloaded_count)
    downloaded_count += guides_downloaded
    
    print(f"\n✅ Total downloaded for {scientific_name}: {downloaded_count} PDF(s)")
    
    return downloaded_count > 0, downloaded_count


def main():
    """Main entry point for the script."""
    print("=" * 60)
    print("🌿 iNaturalist Species PDF Downloader")
    print("=" * 60)
    print("• Taxon pages: Downloaded in background (no browser window)")
    print("• Guide search: Opens browser so you can see it working")
    
    # Check if species.csv exists
    if not SPECIES_CSV.exists():
        print(f"\n❌ ERROR: Species file not found: {SPECIES_CSV}")
        sys.exit(1)
    
    # Read species from CSV file
    print(f"\n📄 Reading species from: {SPECIES_CSV}")
    with open(SPECIES_CSV, 'r') as f:
        species_list = [line.strip() for line in f if line.strip()]
    
    if not species_list:
        print("\n❌ ERROR: No species found in CSV file.")
        sys.exit(1)
    
    print(f"   Found {len(species_list)} species to process.")
    
    # Create output directory
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    
    # Track results
    successful = []
    failed = []
    total_pdfs = 0
    
    # Process each species
    for i, species_input in enumerate(species_list, 1):
        print("\n" + "=" * 60)
        print(f"📌 Processing {i}/{len(species_list)}: {species_input}")
        print("=" * 60)
        
        # Step 1: Resolve species via iNaturalist API
        taxon_info = resolve_species_from_api(species_input)
        
        if not taxon_info:
            print(f"\n❌ Could not resolve species '{species_input}'")
            failed.append((species_input, "Not found in iNaturalist database"))
            continue
        
        # Step 2: Download taxon (background) + search guides (visible browser)
        success, pdf_count = download_species_pdf(taxon_info)
        
        if success:
            successful.append((species_input, taxon_info["taxon_id"], taxon_info["scientific_name"], pdf_count))
            total_pdfs += pdf_count
        else:
            failed.append((species_input, "PDF generation failed"))
    
    # Print summary
    print("\n" + "=" * 60)
    print("📊 DOWNLOAD SUMMARY")
    print("=" * 60)
    print(f"\n   Total species: {len(species_list)}")
    print(f"   Successful: {len(successful)}")
    print(f"   Failed: {len(failed)}")
    print(f"   Total PDFs downloaded: {total_pdfs}")
    
    if successful:
        print(f"\n   📁 Downloaded to: {OUTPUT_DIR}")
        print("\n   ✅ Successful downloads:")
        for species, taxon_id, sci_name, pdf_count in successful:
            print(f"      ✓ {species} (ID: {taxon_id}) - {pdf_count} PDF(s)")
    
    if failed:
        print("\n   ❌ Failed downloads:")
        for species, reason in failed:
            print(f"      ✗ {species} - {reason}")
    
    print("\n" + "=" * 60)
    if len(successful) == len(species_list):
        print("🎉 All downloads complete!")
    elif successful:
        print(f"⚠️  Completed with {len(failed)} failures.")
    else:
        print("❌ All downloads failed.")
    print("=" * 60)


if __name__ == "__main__":
    main()
