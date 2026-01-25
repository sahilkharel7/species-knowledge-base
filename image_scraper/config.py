"""
Configuration constants for the Image Scraper Pipeline.

Contains API endpoints, rate limits, license configurations,
image categories, and file path settings.
"""

from typing import Dict, List

# =============================================================================
# API CONFIGURATION
# =============================================================================

# iNaturalist API
INATURALIST_API_BASE = "https://api.inaturalist.org/v1"
INATURALIST_RATE_LIMIT = 60  # requests per minute
INATURALIST_DELAY = 1.0  # seconds between requests

# Flickr API (fallback)
FLICKR_API_BASE = "https://api.flickr.com/services/rest"
FLICKR_RATE_LIMIT = 3600  # requests per hour

# OpenAI
OPENAI_VISION_MODEL = "gpt-4o"

# =============================================================================
# LICENSE CONFIGURATION
# =============================================================================

# Licenses that permit commercial use (ALLOWED)
ALLOWED_LICENSES: List[str] = [
    "cc0",
    "cc-by",
    "cc-by-sa",
]

# License codes from iNaturalist API that map to allowed licenses
INATURALIST_ALLOWED_LICENSE_CODES: List[str] = [
    "cc0",
    "cc-by",
    "cc-by-sa",
]

# Licenses to explicitly reject (any containing these are rejected)
REJECTED_LICENSE_PATTERNS: List[str] = [
    "nc",  # Non-Commercial
    "nd",  # No Derivatives (often restrictive)
]

# License URL mappings
LICENSE_URLS: Dict[str, str] = {
    "cc0": "https://creativecommons.org/publicdomain/zero/1.0/",
    "cc-by": "https://creativecommons.org/licenses/by/4.0/",
    "cc-by-sa": "https://creativecommons.org/licenses/by-sa/4.0/",
}

# Human-readable license names
LICENSE_DISPLAY_NAMES: Dict[str, str] = {
    "cc0": "CC0 1.0",
    "cc-by": "CC BY 4.0",
    "cc-by-sa": "CC BY-SA 4.0",
}

# =============================================================================
# IMAGE CATEGORIES
# =============================================================================

IMAGE_CATEGORIES: List[str] = [
    "flower_closeup",
    "entire_plant",
    "plant_context",
    "landscape",
    "multiple_plants",
]

# Category descriptions for GPT-4o verification
CATEGORY_DESCRIPTIONS: Dict[str, str] = {
    "flower_closeup": (
        "Flower close-up: The flower is clearly visible, zoomed in, "
        "with the background blurred or visually separated from the subject."
    ),
    "entire_plant": (
        "Entire plant: The whole plant is visible from root/base to top, "
        "with an uncluttered or blurred background."
    ),
    "plant_context": (
        "Plant in context: The plant is clearly visible along with "
        "surrounding vegetation and geography/environment."
    ),
    "landscape": (
        "Landscape view: A wide/broad view showing the habitat or ecosystem. "
        "The plant can be visible but the emphasis is on the wider environment, "
        "not a close-up of the plant itself."
    ),
    "multiple_plants": (
        "Multiple plants: Multiple individuals of the same species "
        "are visible in the image."
    ),
}

# =============================================================================
# SCRAPING CONFIGURATION
# =============================================================================

# Target images per category
IMAGES_PER_CATEGORY = 2

# Maximum total images per species
MAX_IMAGES_PER_SPECIES = 10

# Maximum candidate images to fetch before verification
MAX_CANDIDATES_PER_SOURCE = 50

# Maximum candidates to send to GPT-4o verification (per source)
MAX_VERIFICATION_CANDIDATES = 25

# =============================================================================
# SOURCE PRIORITY
# =============================================================================

SOURCE_PRIORITY: Dict[str, int] = {
    "iNaturalist": 1,
    "Flickr": 2,
    "USDA": 3,
    "Missouri Botanical Garden": 4,
}

# =============================================================================
# NETWORK CONFIGURATION
# =============================================================================

# Request timeout in seconds
REQUEST_TIMEOUT = 30

# Retry configuration
MAX_RETRIES = 3
RETRY_DELAY = 2.0  # Base delay in seconds (exponential backoff)

# User agent for requests
USER_AGENT = (
    "PollinatorYardBot/1.0 "
    "(educational/research use)"
)

# =============================================================================
# FILE PATHS
# =============================================================================

# Resolve paths relative to the project root
from pathlib import Path as _Path
_PROJECT_ROOT = _Path(__file__).resolve().parent.parent

# Default Excel file path (relative to project root)
DEFAULT_EXCEL_PATH = str(_PROJECT_ROOT / "Species initial list.xlsx")

# Output directory for species images (relative to project root)
DEFAULT_OUTPUT_DIR = str(_PROJECT_ROOT / "output" / "images")

# =============================================================================
# INATURALIST OPEN DATA S3 CONFIGURATION
# =============================================================================

# Only accept images from the open-data S3 bucket
INATURALIST_OPEN_DATA_HOST = "inaturalist-open-data.s3.amazonaws.com"

# Image size keywords in URL (we want original)
IMAGE_SIZE_KEYWORDS = ["square", "small", "medium", "large", "original"]
TARGET_IMAGE_SIZE = "original"
