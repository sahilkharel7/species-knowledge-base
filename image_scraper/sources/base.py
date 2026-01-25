"""
Base class for image source clients.

Defines the abstract interface that all image sources must implement.
"""

from abc import ABC, abstractmethod
from typing import List

from ..models import ImageCandidate


class BaseImageSource(ABC):
    """Abstract base class for image source clients."""
    
    @property
    @abstractmethod
    def source_name(self) -> str:
        """Return the name of this source."""
        pass
    
    @property
    @abstractmethod
    def priority_rank(self) -> int:
        """Return the priority rank of this source (lower = higher priority)."""
        pass
    
    @abstractmethod
    def fetch_candidates(
        self,
        species_name: str,
        max_candidates: int = 50
    ) -> List[ImageCandidate]:
        """
        Fetch candidate images for a species.
        
        Args:
            species_name: Scientific name of the species.
            max_candidates: Maximum number of candidates to fetch.
            
        Returns:
            List of ImageCandidate objects.
        """
        pass
    
    @abstractmethod
    def is_license_allowed(self, license_code: str) -> bool:
        """
        Check if a license code is allowed for commercial use.
        
        Args:
            license_code: The license code to check.
            
        Returns:
            True if the license allows commercial use.
        """
        pass
