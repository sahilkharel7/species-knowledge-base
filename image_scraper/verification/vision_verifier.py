"""
GPT-4o Vision Verifier

Uses OpenAI's GPT-4o vision capabilities to verify and categorize plant images.
Performs species identification, image quality assessment, and aesthetic scoring
to ensure research-grade image quality.
"""

import json
import logging
import re
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple, TYPE_CHECKING

from openai import OpenAI

from ..models import ImageCandidate, VerificationResult, AestheticScore
from ..config import (
    OPENAI_VISION_MODEL,
    IMAGE_CATEGORIES,
    CATEGORY_DESCRIPTIONS,
    MAX_RETRIES,
    RETRY_DELAY,
)

logger = logging.getLogger(__name__)


class VisionVerifier:
    """
    Verifies plant images using GPT-4o vision.
    
    For each candidate image, GPT-4o:
    1. Confirms the species matches the scientific name
    2. Assigns exactly one category
    3. Evaluates image quality
    4. Returns a structured verdict
    """
    
    def __init__(self, api_key: str):
        """
        Initialize the verifier with OpenAI API key.
        
        Args:
            api_key: OpenAI API key
        """
        self.client = OpenAI(api_key=api_key)
        self._last_request_time = 0.0
        self._min_delay = 0.5  # Minimum delay between requests
    
    def _rate_limit(self) -> None:
        """Enforce rate limiting between requests."""
        elapsed = time.time() - self._last_request_time
        if elapsed < self._min_delay:
            time.sleep(self._min_delay - elapsed)
        self._last_request_time = time.time()
    
    def _build_verification_prompt(self, species_name: str, include_aesthetics: bool = True) -> str:
        """
        Build the verification prompt for GPT-4o.
        
        Args:
            species_name: Scientific name of the expected species
            include_aesthetics: Whether to include aesthetic assessment
            
        Returns:
            Prompt string
        """
        aesthetic_json = ""
        if include_aesthetics:
            aesthetic_json = """,
    "aesthetic": {
        "composition": 0-100,
        "lighting_quality": 0-100,
        "color_harmony": 0-100,
        "subject_clarity": 0-100,
        "background_quality": 0-100,
        "overall_aesthetic": 0-100,
        "aesthetic_notes": "Brief notes on image aesthetics - what makes it good or what issues it has"
    }"""
        
        prompt = f"""You are an expert ecological image curator and quality evaluator for a VC-pitch ecological web application. Your job is to select and verify high-quality, research-grade images of plant species.

TASK: Analyze this image for the species "{species_name}"

═══════════════════════════════════════════════════════════════════════════════
STEP 1: SPECIES VERIFICATION
═══════════════════════════════════════════════════════════════════════════════
Does this image show "{species_name}"?
- Examine diagnostic features: leaves, flowers, stems, overall plant structure
- Consider distinctive characteristics of this species
- If you are UNCERTAIN about the species identification → REJECT (species_match: false)
- Misidentified or ambiguous species → REJECT

═══════════════════════════════════════════════════════════════════════════════
STEP 2: CATEGORY ASSIGNMENT (Choose EXACTLY ONE)
═══════════════════════════════════════════════════════════════════════════════
Assign the image to ONE of these categories:

• flower_closeup
  - Flower or reproductive structure clearly visible
  - Subject sharply in focus with background softly blurred (bokeh preferred)
  - Diagnostic traits clearly visible
  - Zoomed in on flower

• entire_plant
  - Full plant visible within frame (root/base to top)
  - Background blurred or minimally distracting
  - No cropping of roots, stem, or canopy
  - Whole plant isolated and clearly visible

• plant_context
  - Plant clearly visible in natural habitat
  - Surrounding vegetation and geography shown
  - Subject identifiable and not visually lost in background

• landscape
  - Wide environmental/landscape view
  - Shows ecosystem, terrain, and ecological setting
  - Plant presence optional - emphasis on habitat

• multiple_plants
  - Multiple individuals of the SAME species visible
  - Natural clustering or population structure
  - No confusion with other species

═══════════════════════════════════════════════════════════════════════════════
STEP 3: MANDATORY QUALITY REJECTION CRITERIA
═══════════════════════════════════════════════════════════════════════════════
REJECT the image (quality passes = false) if ANY of these are present:

❌ Motion blur or poor focus
❌ Excessive background noise or clutter
❌ Strong or harsh shadows (especially human or photographer shadows)
❌ Tilted, skewed, or poorly framed composition
❌ Partial subject cut off unintentionally
❌ Watermarks, text overlays, borders, or UI elements
❌ Artificial staging or human manipulation visible
❌ Misidentified or ambiguous species
❌ Obstructions (hands, tools, objects blocking the subject)

ACCEPT only if ALL of these are satisfied:

✅ Sharp focus and high resolution
✅ Natural lighting (even, soft, no harsh contrast)
✅ Subject centered or intentionally framed
✅ Correct orientation (no tilt)
✅ Clear taxonomic relevance
✅ Clean background with minimal distractions
✅ Species correctly identifiable

═══════════════════════════════════════════════════════════════════════════════
STEP 4: AESTHETIC QUALITY ASSESSMENT (0-100 scale)
═══════════════════════════════════════════════════════════════════════════════
Rate each aspect:
- Composition (0-100): Visual balance, rule of thirds, framing, no tilt
- Lighting Quality (0-100): Natural, even, soft lighting; no harsh shadows or overexposure
- Color Harmony (0-100): Pleasing natural tones, no color cast issues
- Subject Clarity (0-100): How clear, prominent, and well-defined the subject is
- Background Quality (0-100): Clean backdrop, appropriate blur, minimal distractions
- Overall Aesthetic (0-100): General visual appeal and research-grade quality

Scoring guide: 0-40 = poor (reject), 40-60 = acceptable, 60-80 = good, 80-100 = excellent

═══════════════════════════════════════════════════════════════════════════════
RESPONSE FORMAT
═══════════════════════════════════════════════════════════════════════════════
RESPOND IN THIS EXACT JSON FORMAT (no other text):
{{
    "species_match": true or false,
    "confidence": "high" or "medium" or "low",
    "category": "flower_closeup" or "entire_plant" or "plant_context" or "landscape" or "multiple_plants",
    "quality": {{
        "in_focus": true or false,
        "not_obstructed": true or false,
        "correctly_identified": true or false,
        "no_harsh_shadows": true or false,
        "proper_framing": true or false,
        "no_watermarks": true or false,
        "natural_lighting": true or false,
        "passes_all_criteria": true or false
    }}{aesthetic_json},
    "reason": "Brief explanation of classification and any quality issues found"
}}

CRITICAL RULES:
- Be STRICT: This is for a VC-pitch application requiring research-grade quality
- If uncertain about species → REJECT (species_match: false)
- If ANY quality rejection criteria is violated → set passes_all_criteria: false
- Only images with passes_all_criteria: true AND species_match: true should be accepted
- Aesthetic overall_aesthetic below 50 → consider rejection
- When in doubt, REJECT the image"""

        return prompt
    
    def _parse_response(self, response_text: str) -> Optional[Dict]:
        """
        Parse the GPT-4o response into a dictionary.
        
        Args:
            response_text: Raw response from GPT-4o
            
        Returns:
            Parsed dictionary or None if parsing failed
        """
        # Try to extract JSON from the response
        try:
            # Clean up the response
            text = response_text.strip()
            
            # Remove markdown code blocks if present
            if text.startswith("```"):
                text = re.sub(r"^```json?\s*", "", text)
                text = re.sub(r"\s*```$", "", text)
            
            # Parse JSON
            return json.loads(text)
            
        except json.JSONDecodeError as e:
            logger.warning(f"Failed to parse GPT-4o response: {e}")
            logger.debug(f"Raw response: {response_text[:500]}")
            return None
    
    def verify_image(
        self,
        candidate: ImageCandidate,
        include_aesthetics: bool = True,
        local_image_path: Optional[Path] = None
    ) -> VerificationResult:
        """
        Verify a single image using GPT-4o vision.
        
        Args:
            candidate: ImageCandidate to verify
            include_aesthetics: Whether to include aesthetic assessment
            local_image_path: Optional local path for CV-based metrics
            
        Returns:
            VerificationResult with verdict including aesthetic scores
        """
        logger.info(f"Verifying image: {candidate.photo_id} for {candidate.species_name}")
        
        prompt = self._build_verification_prompt(candidate.species_name, include_aesthetics)
        
        for attempt in range(MAX_RETRIES):
            try:
                self._rate_limit()
                
                response = self.client.chat.completions.create(
                    model=OPENAI_VISION_MODEL,
                    messages=[
                        {
                            "role": "user",
                            "content": [
                                {"type": "text", "text": prompt},
                                {
                                    "type": "image_url",
                                    "image_url": {
                                        "url": candidate.original_image_url,
                                        "detail": "high"
                                    }
                                }
                            ]
                        }
                    ],
                    max_tokens=800,  # Increased for aesthetic data
                    temperature=0.1,  # Low temperature for consistency
                )
                
                response_text = response.choices[0].message.content
                
                if not response_text:
                    logger.warning("Empty response from GPT-4o")
                    continue
                
                # Parse the response
                parsed = self._parse_response(response_text)
                
                if not parsed:
                    logger.warning("Could not parse GPT-4o response")
                    continue
                
                # Extract values
                species_match = parsed.get("species_match", False)
                confidence = parsed.get("confidence", "low")
                category = parsed.get("category")
                quality = parsed.get("quality", {})
                reason = parsed.get("reason", "")
                
                # Validate category
                if category and category not in IMAGE_CATEGORIES:
                    logger.warning(f"Invalid category returned: {category}")
                    category = None
                
                # Calculate technical quality score based on new strict criteria
                quality_factors = [
                    quality.get("in_focus", False),
                    quality.get("not_obstructed", False),
                    quality.get("correctly_identified", False),
                    quality.get("no_harsh_shadows", True),  # Default to True for backwards compat
                    quality.get("proper_framing", True),
                    quality.get("no_watermarks", True),
                    quality.get("natural_lighting", True),
                ]
                quality_score = sum(quality_factors) / len(quality_factors)
                
                # Check if all strict criteria pass
                passes_all_criteria = quality.get("passes_all_criteria", False)
                
                # Parse aesthetic scores if present
                aesthetic_score = None
                if include_aesthetics and "aesthetic" in parsed:
                    aesthetic_data = parsed["aesthetic"]
                    aesthetic_score = AestheticScore(
                        composition=float(aesthetic_data.get("composition", 50)),
                        lighting_quality=float(aesthetic_data.get("lighting_quality", 50)),
                        color_harmony=float(aesthetic_data.get("color_harmony", 50)),
                        subject_clarity=float(aesthetic_data.get("subject_clarity", 50)),
                        background_quality=float(aesthetic_data.get("background_quality", 50)),
                        overall_aesthetic=float(aesthetic_data.get("overall_aesthetic", 50)),
                        aesthetic_notes=aesthetic_data.get("aesthetic_notes", ""),
                    )
                
                # Get CV-based metrics if local path provided
                cv_metrics = None
                if local_image_path and local_image_path.exists():
                    try:
                        from .image_quality import ImageQualityAnalyzer
                        analyzer = ImageQualityAnalyzer()
                        cv_quality = analyzer.analyze(local_image_path)
                        cv_metrics = cv_quality.to_dict()
                    except Exception as e:
                        logger.warning(f"Could not compute CV metrics: {e}")
                
                # Calculate combined quality score
                combined_score = None
                if aesthetic_score:
                    # Weight: 60% LLM aesthetic, 40% technical quality
                    combined_score = (aesthetic_score.overall_aesthetic * 0.6) + (quality_score * 100 * 0.4)
                    
                    # If CV metrics available, incorporate them (30% weight)
                    if cv_metrics and "overall_score" in cv_metrics:
                        combined_score = (
                            aesthetic_score.overall_aesthetic * 0.4 +
                            cv_metrics["overall_score"] * 0.3 +
                            quality_score * 100 * 0.3
                        )
                
                # Determine if verified - strict quality requirements for VC-pitch quality
                is_verified = (
                    species_match and
                    category is not None and
                    confidence in ["high", "medium"] and
                    passes_all_criteria and  # Must pass ALL strict quality criteria
                    quality_score >= 0.85  # At least 85% of quality factors must pass
                )
                
                # Apply aesthetic threshold if aesthetic scores are available
                if is_verified and aesthetic_score:
                    # Reject if overall aesthetic is below 50 (research-grade requirement)
                    if aesthetic_score.overall_aesthetic < 50:
                        is_verified = False
                        reason = f"Rejected: Below research-grade aesthetic quality ({aesthetic_score.overall_aesthetic:.0f}/100). {reason}"
                    # Also check individual aesthetic criteria
                    elif aesthetic_score.subject_clarity < 40:
                        is_verified = False
                        reason = f"Rejected: Poor subject clarity ({aesthetic_score.subject_clarity:.0f}/100). {reason}"
                    elif aesthetic_score.background_quality < 35:
                        is_verified = False
                        reason = f"Rejected: Excessive background clutter ({aesthetic_score.background_quality:.0f}/100). {reason}"
                
                result = VerificationResult(
                    is_verified=is_verified,
                    species_match=species_match,
                    category=category,
                    quality_score=quality_score,
                    is_in_focus=quality.get("in_focus", True),
                    is_not_obstructed=quality.get("not_obstructed", True),
                    is_correctly_identified=quality.get("correctly_identified", True),
                    aesthetic_score=aesthetic_score,
                    cv_quality_metrics=cv_metrics,
                    combined_quality_score=combined_score,
                    reason=reason,
                    raw_response=response_text,
                )
                
                aesthetic_info = ""
                if aesthetic_score:
                    aesthetic_info = f", aesthetic={aesthetic_score.overall_aesthetic:.0f}"
                
                logger.info(
                    f"Verification result for {candidate.photo_id}: "
                    f"verified={is_verified}, category={category}, "
                    f"match={species_match}, quality={quality_score:.2f}{aesthetic_info}"
                )
                
                return result
                
            except Exception as e:
                logger.error(f"GPT-4o API error (attempt {attempt + 1}): {e}")
                if attempt < MAX_RETRIES - 1:
                    time.sleep(RETRY_DELAY * (2 ** attempt))
        
        # Return failed result if all retries exhausted
        return VerificationResult(
            is_verified=False,
            species_match=False,
            category=None,
            quality_score=0.0,
            reason="Verification failed after multiple attempts",
        )
    
    def verify_batch(
        self,
        candidates: List[ImageCandidate],
        target_per_category: int = 2
    ) -> Tuple[List[Tuple[ImageCandidate, VerificationResult]], Dict[str, int]]:
        """
        Verify a batch of candidates, stopping when targets are met.
        
        Args:
            candidates: List of candidates to verify
            target_per_category: Target images per category
            
        Returns:
            Tuple of (verified pairs, category counts)
        """
        return self.verify_batch_with_existing(
            candidates,
            target_per_category,
            existing_counts={cat: 0 for cat in IMAGE_CATEGORIES}
        )
    
    def verify_batch_with_existing(
        self,
        candidates: List[ImageCandidate],
        target_per_category: int = 2,
        existing_counts: Optional[Dict[str, int]] = None
    ) -> Tuple[List[Tuple[ImageCandidate, VerificationResult]], Dict[str, int]]:
        """
        Verify a batch of candidates, accounting for existing category counts.
        
        Args:
            candidates: List of candidates to verify
            target_per_category: Target images per category
            existing_counts: Current count of images per category
            
        Returns:
            Tuple of (verified pairs, updated category counts)
        """
        verified = []
        category_counts = existing_counts.copy() if existing_counts else {cat: 0 for cat in IMAGE_CATEGORIES}
        
        for candidate in candidates:
            # Check if we've met all targets
            if all(count >= target_per_category for count in category_counts.values()):
                logger.info("All category targets met, stopping verification")
                break
            
            # Verify the candidate
            result = self.verify_image(candidate)
            
            if result.is_verified and result.category:
                # Check if this category still needs images
                if category_counts[result.category] < target_per_category:
                    verified.append((candidate, result))
                    category_counts[result.category] += 1
                    logger.info(
                        f"Added image to {result.category} "
                        f"({category_counts[result.category]}/{target_per_category})"
                    )
                else:
                    logger.debug(
                        f"Category {result.category} already full, skipping"
                    )
        
        return verified, category_counts


if __name__ == "__main__":
    import os
    
    logging.basicConfig(level=logging.INFO)
    
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        print("Set OPENAI_API_KEY environment variable to test")
    else:
        verifier = VisionVerifier(api_key)
        
        # Create a test candidate
        test_candidate = ImageCandidate(
            source="iNaturalist",
            source_priority_rank=1,
            photo_id="test123",
            original_image_url="https://inaturalist-open-data.s3.amazonaws.com/photos/603149197/original.jpg",
            species_name="Aquilegia canadensis",
        )
        
        result = verifier.verify_image(test_candidate)
        print(f"\nVerification Result:")
        print(f"  Verified: {result.is_verified}")
        print(f"  Species Match: {result.species_match}")
        print(f"  Category: {result.category}")
        print(f"  Quality Score: {result.quality_score}")
        print(f"  Reason: {result.reason}")
