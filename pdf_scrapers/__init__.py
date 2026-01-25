"""
PDF Scrapers Module

Collects species information as PDFs from various sources:
- USDA Plant Database
- iNaturalist
- Web sources (.edu, .gov, botanical gardens)
"""

from .usda import main as download_usda_pdfs
from .inaturalist import main as download_inaturalist_pdfs

__all__ = ["download_usda_pdfs", "download_inaturalist_pdfs"]
