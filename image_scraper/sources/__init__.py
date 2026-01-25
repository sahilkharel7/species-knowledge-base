"""
Image source clients for fetching candidate images.
"""

from .inaturalist import INaturalistClient
from .flickr import FlickrClient
from .tropicos import TropicosClient

__all__ = ["INaturalistClient", "FlickrClient", "TropicosClient"]
