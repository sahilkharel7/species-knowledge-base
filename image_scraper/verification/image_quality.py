"""
Image Quality Assessment Module

Provides quantifiable metrics for image quality assessment using computer vision.
Measures sharpness, noise, contrast, brightness, warmth, saturation, and
background clutter to generate an overall quality score.
"""

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional, Tuple, Union

import cv2
import numpy as np
from PIL import Image

logger = logging.getLogger(__name__)


@dataclass
class ImageQualityMetrics:
    """
    Quantifiable image quality metrics (all scores 0-100).
    
    Higher scores indicate better quality for all metrics except noise_level,
    where lower values indicate less noise (but we invert it so higher = better).
    """
    # Core metrics (0-100, higher is better)
    sharpness_score: float  # Based on Laplacian variance - higher = sharper
    noise_score: float  # Inverted noise level - higher = less noise
    contrast_score: float  # Histogram spread analysis - higher = better contrast
    brightness_score: float  # Optimal brightness around 50% - penalty for over/under
    
    # Aesthetic metrics (0-100, higher is better)
    warmth_score: float  # Color temperature - 50 is neutral, higher = warmer
    clutter_score: float  # Background simplicity - higher = cleaner background
    saturation_score: float  # Color vibrancy - optimal around 50-70%
    
    # Overall computed score
    overall_score: float  # Weighted combination of all metrics
    
    # Raw values for debugging/analysis
    raw_metrics: Dict[str, float] = None
    
    def to_dict(self) -> Dict:
        """Convert to dictionary."""
        return {
            "sharpness_score": round(self.sharpness_score, 2),
            "noise_score": round(self.noise_score, 2),
            "contrast_score": round(self.contrast_score, 2),
            "brightness_score": round(self.brightness_score, 2),
            "warmth_score": round(self.warmth_score, 2),
            "clutter_score": round(self.clutter_score, 2),
            "saturation_score": round(self.saturation_score, 2),
            "overall_score": round(self.overall_score, 2),
            "raw_metrics": self.raw_metrics,
        }
    
    @property
    def quality_grade(self) -> str:
        """Return letter grade based on overall score."""
        if self.overall_score >= 90:
            return "A+"
        elif self.overall_score >= 80:
            return "A"
        elif self.overall_score >= 70:
            return "B"
        elif self.overall_score >= 60:
            return "C"
        elif self.overall_score >= 50:
            return "D"
        else:
            return "F"
    
    @property
    def passes_threshold(self) -> bool:
        """Check if image passes minimum quality threshold."""
        return self.overall_score >= 50.0


class ImageQualityAnalyzer:
    """
    Analyzes image quality using computer vision techniques.
    
    Provides quantifiable metrics for:
    - Sharpness (Laplacian variance)
    - Noise level (high-frequency component analysis)
    - Contrast (histogram spread)
    - Brightness (mean luminance)
    - Warmth (color temperature from RGB channels)
    - Clutter (edge density in periphery)
    - Saturation (color vibrancy)
    """
    
    # Weights for overall score calculation
    METRIC_WEIGHTS = {
        "sharpness": 0.25,     # Very important - sharp images look professional
        "noise": 0.20,         # Important - noise degrades quality
        "contrast": 0.15,      # Moderate - affects visual appeal
        "brightness": 0.10,    # Lower weight - can be artistic choice
        "warmth": 0.05,        # Subjective - just penalize extremes
        "clutter": 0.15,       # Important for botanical images
        "saturation": 0.10,    # Moderate - affects vibrancy
    }
    
    def __init__(self, target_size: int = 1024):
        """
        Initialize the analyzer.
        
        Args:
            target_size: Size to resize images for consistent analysis
        """
        self.target_size = target_size
    
    def _load_image(self, image_path: Union[str, Path]) -> Tuple[np.ndarray, np.ndarray]:
        """
        Load image as both BGR (OpenCV) and RGB (PIL).
        
        Args:
            image_path: Path to image file
            
        Returns:
            Tuple of (BGR array, RGB array)
        """
        image_path = Path(image_path)
        
        if not image_path.exists():
            raise FileNotFoundError(f"Image not found: {image_path}")
        
        # Load with OpenCV
        bgr_image = cv2.imread(str(image_path))
        if bgr_image is None:
            raise ValueError(f"Could not read image: {image_path}")
        
        # Convert to RGB
        rgb_image = cv2.cvtColor(bgr_image, cv2.COLOR_BGR2RGB)
        
        # Resize for consistent analysis
        height, width = bgr_image.shape[:2]
        if max(height, width) > self.target_size:
            scale = self.target_size / max(height, width)
            new_size = (int(width * scale), int(height * scale))
            bgr_image = cv2.resize(bgr_image, new_size, interpolation=cv2.INTER_AREA)
            rgb_image = cv2.resize(rgb_image, new_size, interpolation=cv2.INTER_AREA)
        
        return bgr_image, rgb_image
    
    def _calculate_sharpness(self, gray_image: np.ndarray) -> Tuple[float, float]:
        """
        Calculate sharpness using Laplacian variance.
        
        Higher variance = sharper image (more edges detected).
        
        Args:
            gray_image: Grayscale image
            
        Returns:
            Tuple of (normalized score 0-100, raw variance)
        """
        # Apply Laplacian filter
        laplacian = cv2.Laplacian(gray_image, cv2.CV_64F)
        variance = laplacian.var()
        
        # Normalize: typical range is 0-2000 for sharp images
        # We use a sigmoid-like mapping
        score = min(100, (variance / 500) * 100)
        
        return score, variance
    
    def _calculate_noise_level(self, gray_image: np.ndarray) -> Tuple[float, float]:
        """
        Estimate noise level using high-frequency components.
        
        Uses Laplacian to detect noise in smooth regions.
        
        Args:
            gray_image: Grayscale image
            
        Returns:
            Tuple of (noise score 0-100 where higher=less noise, raw noise estimate)
        """
        # Apply Gaussian blur to smooth the image
        blurred = cv2.GaussianBlur(gray_image, (5, 5), 0)
        
        # Noise is the difference between original and blurred
        noise = gray_image.astype(float) - blurred.astype(float)
        
        # Calculate noise standard deviation
        noise_std = np.std(noise)
        
        # Higher noise_std means more noise, so we invert
        # Typical range: 0-50 for noise_std
        score = max(0, 100 - (noise_std * 3))
        
        return score, noise_std
    
    def _calculate_contrast(self, gray_image: np.ndarray) -> Tuple[float, float]:
        """
        Calculate contrast using histogram spread.
        
        Uses the range between 5th and 95th percentile.
        
        Args:
            gray_image: Grayscale image
            
        Returns:
            Tuple of (contrast score 0-100, raw contrast value)
        """
        # Calculate percentiles to avoid outliers
        p5 = np.percentile(gray_image, 5)
        p95 = np.percentile(gray_image, 95)
        
        # Contrast is the dynamic range
        contrast_range = p95 - p5
        
        # Ideal contrast range is around 180-220
        # Score based on how close to ideal
        score = min(100, (contrast_range / 200) * 100)
        
        return score, contrast_range
    
    def _calculate_brightness(self, gray_image: np.ndarray) -> Tuple[float, float]:
        """
        Calculate brightness score based on mean luminance.
        
        Optimal brightness is around 128 (middle of 0-255 range).
        
        Args:
            gray_image: Grayscale image
            
        Returns:
            Tuple of (brightness score 0-100, mean luminance)
        """
        mean_luminance = np.mean(gray_image)
        
        # Optimal is around 128 (50% brightness)
        # Penalize deviation from optimal
        deviation = abs(mean_luminance - 128)
        
        # Score decreases as we deviate from optimal
        # Allow some tolerance (0-50 deviation is still good)
        score = max(0, 100 - (deviation * 0.78))  # 0.78 = 100/128
        
        return score, mean_luminance
    
    def _calculate_warmth(self, rgb_image: np.ndarray) -> Tuple[float, float]:
        """
        Calculate color warmth/temperature.
        
        Warm images have more red/yellow, cool have more blue.
        50 = neutral, higher = warmer, lower = cooler.
        
        Args:
            rgb_image: RGB image
            
        Returns:
            Tuple of (warmth score 0-100, warmth ratio)
        """
        # Calculate mean of each channel
        r_mean = np.mean(rgb_image[:, :, 0])
        g_mean = np.mean(rgb_image[:, :, 1])
        b_mean = np.mean(rgb_image[:, :, 2])
        
        # Warmth ratio: (R - B) / (R + B + epsilon)
        epsilon = 1e-6
        warmth_ratio = (r_mean - b_mean) / (r_mean + b_mean + epsilon)
        
        # Convert to 0-100 scale (0 = very cool, 50 = neutral, 100 = very warm)
        # Ratio ranges from -1 to 1
        score = 50 + (warmth_ratio * 50)
        
        return score, warmth_ratio
    
    def _calculate_clutter(self, gray_image: np.ndarray) -> Tuple[float, float]:
        """
        Calculate background clutter using edge density in periphery.
        
        Less edges in the border region = cleaner background.
        
        Args:
            gray_image: Grayscale image
            
        Returns:
            Tuple of (clutter score 0-100 where higher=less clutter, edge density)
        """
        height, width = gray_image.shape
        
        # Define border region (outer 20%)
        border_width = int(min(height, width) * 0.2)
        
        # Create mask for border region
        mask = np.zeros_like(gray_image, dtype=bool)
        mask[:border_width, :] = True  # Top
        mask[-border_width:, :] = True  # Bottom
        mask[:, :border_width] = True  # Left
        mask[:, -border_width:] = True  # Right
        
        # Detect edges using Canny
        edges = cv2.Canny(gray_image, 50, 150)
        
        # Calculate edge density in border region
        border_edges = edges[mask]
        edge_density = np.sum(border_edges > 0) / len(border_edges) * 100
        
        # Lower edge density = cleaner background = higher score
        score = max(0, 100 - (edge_density * 5))
        
        return score, edge_density
    
    def _calculate_saturation(self, rgb_image: np.ndarray) -> Tuple[float, float]:
        """
        Calculate color saturation.
        
        Optimal saturation is moderate (30-60% for natural images).
        
        Args:
            rgb_image: RGB image
            
        Returns:
            Tuple of (saturation score 0-100, mean saturation)
        """
        # Convert to HSV
        hsv_image = cv2.cvtColor(rgb_image, cv2.COLOR_RGB2HSV)
        
        # Saturation is channel 1
        saturation = hsv_image[:, :, 1]
        mean_saturation = np.mean(saturation)
        
        # Optimal saturation around 100-150 (out of 255)
        # Score based on how close to optimal range
        if mean_saturation < 50:
            score = mean_saturation * 1.5  # Undersaturated
        elif mean_saturation > 200:
            score = max(0, 100 - (mean_saturation - 200) * 0.5)  # Oversaturated
        else:
            # Optimal range
            score = 75 + (min(mean_saturation - 50, 100) / 100) * 25
        
        return score, mean_saturation
    
    def analyze(self, image_path: Union[str, Path]) -> ImageQualityMetrics:
        """
        Perform full quality analysis on an image.
        
        Args:
            image_path: Path to image file
            
        Returns:
            ImageQualityMetrics with all scores
        """
        logger.info(f"Analyzing image quality: {image_path}")
        
        try:
            # Load image
            bgr_image, rgb_image = self._load_image(image_path)
            
            # Convert to grayscale for some metrics
            gray_image = cv2.cvtColor(bgr_image, cv2.COLOR_BGR2GRAY)
            
            # Calculate all metrics
            sharpness_score, raw_sharpness = self._calculate_sharpness(gray_image)
            noise_score, raw_noise = self._calculate_noise_level(gray_image)
            contrast_score, raw_contrast = self._calculate_contrast(gray_image)
            brightness_score, raw_brightness = self._calculate_brightness(gray_image)
            warmth_score, raw_warmth = self._calculate_warmth(rgb_image)
            clutter_score, raw_clutter = self._calculate_clutter(gray_image)
            saturation_score, raw_saturation = self._calculate_saturation(rgb_image)
            
            # Calculate weighted overall score
            overall_score = (
                sharpness_score * self.METRIC_WEIGHTS["sharpness"] +
                noise_score * self.METRIC_WEIGHTS["noise"] +
                contrast_score * self.METRIC_WEIGHTS["contrast"] +
                brightness_score * self.METRIC_WEIGHTS["brightness"] +
                warmth_score * self.METRIC_WEIGHTS["warmth"] +
                clutter_score * self.METRIC_WEIGHTS["clutter"] +
                saturation_score * self.METRIC_WEIGHTS["saturation"]
            )
            
            # Raw metrics for debugging
            raw_metrics = {
                "laplacian_variance": round(raw_sharpness, 2),
                "noise_std": round(raw_noise, 2),
                "contrast_range": round(raw_contrast, 2),
                "mean_luminance": round(raw_brightness, 2),
                "warmth_ratio": round(raw_warmth, 4),
                "edge_density": round(raw_clutter, 2),
                "mean_saturation": round(raw_saturation, 2),
            }
            
            metrics = ImageQualityMetrics(
                sharpness_score=sharpness_score,
                noise_score=noise_score,
                contrast_score=contrast_score,
                brightness_score=brightness_score,
                warmth_score=warmth_score,
                clutter_score=clutter_score,
                saturation_score=saturation_score,
                overall_score=overall_score,
                raw_metrics=raw_metrics,
            )
            
            logger.info(
                f"Quality analysis complete: overall={overall_score:.1f} "
                f"(grade={metrics.quality_grade})"
            )
            
            return metrics
            
        except Exception as e:
            logger.error(f"Error analyzing image: {e}")
            # Return default low-quality metrics on error
            return ImageQualityMetrics(
                sharpness_score=0,
                noise_score=0,
                contrast_score=0,
                brightness_score=0,
                warmth_score=50,
                clutter_score=0,
                saturation_score=0,
                overall_score=0,
                raw_metrics={"error": str(e)},
            )
    
    def analyze_from_url(self, url: str, temp_path: Optional[Path] = None) -> ImageQualityMetrics:
        """
        Download and analyze an image from URL.
        
        Args:
            url: Image URL
            temp_path: Optional path to save temporarily (will be deleted)
            
        Returns:
            ImageQualityMetrics with all scores
        """
        import tempfile
        import requests
        
        try:
            # Download image
            response = requests.get(url, timeout=30)
            response.raise_for_status()
            
            # Save to temp file
            if temp_path:
                file_path = temp_path
            else:
                fd, file_path = tempfile.mkstemp(suffix=".jpg")
                file_path = Path(file_path)
            
            with open(file_path, "wb") as f:
                f.write(response.content)
            
            # Analyze
            metrics = self.analyze(file_path)
            
            # Clean up temp file if we created it
            if not temp_path and file_path.exists():
                file_path.unlink()
            
            return metrics
            
        except Exception as e:
            logger.error(f"Error downloading/analyzing image from URL: {e}")
            return ImageQualityMetrics(
                sharpness_score=0,
                noise_score=0,
                contrast_score=0,
                brightness_score=0,
                warmth_score=50,
                clutter_score=0,
                saturation_score=0,
                overall_score=0,
                raw_metrics={"error": str(e)},
            )


def get_quality_summary(metrics: ImageQualityMetrics) -> str:
    """
    Generate a human-readable summary of image quality.
    
    Args:
        metrics: ImageQualityMetrics object
        
    Returns:
        Summary string
    """
    issues = []
    positives = []
    
    # Check each metric
    if metrics.sharpness_score < 50:
        issues.append("blurry/out of focus")
    elif metrics.sharpness_score > 80:
        positives.append("sharp and in focus")
    
    if metrics.noise_score < 50:
        issues.append("noisy")
    elif metrics.noise_score > 80:
        positives.append("clean/minimal noise")
    
    if metrics.contrast_score < 50:
        issues.append("low contrast")
    elif metrics.contrast_score > 80:
        positives.append("good contrast")
    
    if metrics.brightness_score < 50:
        if metrics.raw_metrics and metrics.raw_metrics.get("mean_luminance", 128) < 100:
            issues.append("underexposed/dark")
        else:
            issues.append("overexposed/bright")
    elif metrics.brightness_score > 80:
        positives.append("well-exposed")
    
    if metrics.clutter_score < 50:
        issues.append("busy/cluttered background")
    elif metrics.clutter_score > 80:
        positives.append("clean background")
    
    if metrics.saturation_score < 40:
        issues.append("desaturated/dull colors")
    elif metrics.saturation_score > 90:
        issues.append("oversaturated colors")
    elif metrics.saturation_score > 70:
        positives.append("vibrant colors")
    
    # Build summary
    summary = f"Grade: {metrics.quality_grade} ({metrics.overall_score:.0f}/100)\n"
    
    if positives:
        summary += f"✓ Strengths: {', '.join(positives)}\n"
    
    if issues:
        summary += f"✗ Issues: {', '.join(issues)}\n"
    
    return summary


if __name__ == "__main__":
    import sys
    
    logging.basicConfig(level=logging.INFO)
    
    if len(sys.argv) > 1:
        image_path = sys.argv[1]
        analyzer = ImageQualityAnalyzer()
        metrics = analyzer.analyze(image_path)
        
        print("\n" + "=" * 50)
        print("IMAGE QUALITY ANALYSIS")
        print("=" * 50)
        print(f"\nFile: {image_path}")
        print(f"\n{get_quality_summary(metrics)}")
        print("\nDetailed Scores:")
        print(f"  Sharpness:   {metrics.sharpness_score:5.1f}/100")
        print(f"  Noise:       {metrics.noise_score:5.1f}/100 (higher = less noise)")
        print(f"  Contrast:    {metrics.contrast_score:5.1f}/100")
        print(f"  Brightness:  {metrics.brightness_score:5.1f}/100")
        print(f"  Warmth:      {metrics.warmth_score:5.1f}/100 (50 = neutral)")
        print(f"  Background:  {metrics.clutter_score:5.1f}/100 (higher = cleaner)")
        print(f"  Saturation:  {metrics.saturation_score:5.1f}/100")
        print(f"\n  OVERALL:     {metrics.overall_score:5.1f}/100")
        print("=" * 50)
    else:
        print("Usage: python image_quality.py <image_path>")
