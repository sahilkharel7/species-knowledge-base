"""
Validator Module

Orchestrates the multi-LLM validation process for species data extraction.
Uses independent generation from GPT and Claude, then validates and merges
outputs to produce accurate, cross-validated JSON.
"""

import json
import logging
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from llm_clients import AnthropicClient, LLMResponse, OpenAIClient, OpenAIValidatorClient, ValidatorClient

logger = logging.getLogger(__name__)


@dataclass
class ValidationResult:
    """Complete result of the validation process."""
    species_name: str
    final_json: Dict[str, Any]
    status: str
    confidence_score: float
    iterations_used: int
    resolved_conflicts: List[Dict[str, Any]]
    llm1_response: Optional[LLMResponse] = None
    llm2_response: Optional[LLMResponse] = None
    validation_report: Optional[Dict[str, Any]] = None
    errors: List[str] = None
    
    def __post_init__(self):
        if self.errors is None:
            self.errors = []


class SpeciesValidator:
    """
    Orchestrates the multi-LLM validation process for species data.
    
    Workflow:
    1. LLM 1 (GPT) generates JSON independently
    2. LLM 2 (Claude Sonnet) generates JSON independently
    3. LLM 3 (Claude Opus) validates, merges, and produces final JSON
    4. If confidence < 0.9, iterate with feedback (max 3 times)
    """
    
    def __init__(
        self,
        log_dir: Optional[str] = None,
        openai_api_key: Optional[str] = None,
        anthropic_api_key: Optional[str] = None,
        openai_model: str = "gpt-5.2",
        anthropic_model: str = "claude-sonnet-4.5",
        validator_model: str = "claude-opus-4.5",
        max_iterations: int = 3,
        confidence_threshold: float = 0.90
    ):
        """
        Initialize the validator with LLM clients.
        
        Args:
            openai_api_key: OpenAI API key.
            anthropic_api_key: Anthropic API key.
            openai_model: Model for primary generator.
            anthropic_model: Model for independent generator.
            validator_model: Model for validator/arbitrator.
            max_iterations: Maximum validation iterations.
            confidence_threshold: Minimum confidence to accept result.
        """
        self.log_dir = log_dir

        logger.info("Creating OpenAI client...")
        self.llm1 = OpenAIClient(api_key=openai_api_key, model=openai_model, audit_log_dir=log_dir)
        logger.info("OpenAI client ready")

        logger.info("Creating Anthropic generator client...")
        self.llm2 = AnthropicClient(api_key=anthropic_api_key, model=anthropic_model, audit_log_dir=log_dir)
        logger.info("Anthropic generator client ready")

        if (validator_model or "").strip().lower().startswith("gpt-"):
            logger.info("Creating OpenAI validator client...")
            self.validator = OpenAIValidatorClient(
                api_key=openai_api_key,
                model=validator_model,
                audit_log_dir=log_dir,
            )
            logger.info("OpenAI validator client ready")
        else:
            logger.info("Creating Anthropic validator client...")
            self.validator = ValidatorClient(
                api_key=anthropic_api_key,
                model=validator_model,
                audit_log_dir=log_dir,
            )
            logger.info("Anthropic validator client ready")
        
        self.max_iterations = max_iterations
        self.confidence_threshold = confidence_threshold
        
        logger.info(
            f"Initialized SpeciesValidator: "
            f"LLM1={openai_model}, LLM2={anthropic_model}, Validator={validator_model}"
        )
    
    def validate_species(
        self,
        species_name: str,
        template: Dict[str, Any],
        evidence_text: str
    ) -> ValidationResult:
        """
        Run the complete validation workflow for a species.
        
        Args:
            species_name: The species to process.
            template: The JSON template to follow.
            evidence_text: Extracted PDF evidence.
            
        Returns:
            ValidationResult with final JSON and metadata.
        """
        logger.info(f"Starting validation for: {species_name}")
        
        errors: List[str] = []
        feedback: Optional[str] = None
        best_result: Optional[ValidationResult] = None
        
        for iteration in range(1, self.max_iterations + 1):
            logger.info(f"Iteration {iteration}/{self.max_iterations} for {species_name}")
            
            # Step 1: Generate JSON from LLM 1 (GPT)
            response_a = self.llm1.generate_species_json(
                species_name=species_name,
                template=template,
                evidence_text=evidence_text,
                feedback=feedback
            )
            
            if response_a.error:
                errors.append(f"LLM1 error (iteration {iteration}): {response_a.error}")
                logger.warning(f"LLM1 error: {response_a.error}")
            
            # Step 2: Generate JSON from LLM 2 (Claude Sonnet)
            response_b = self.llm2.generate_species_json(
                species_name=species_name,
                template=template,
                evidence_text=evidence_text,
                feedback=feedback
            )
            
            if response_b.error:
                errors.append(f"LLM2 error (iteration {iteration}): {response_b.error}")
                logger.warning(f"LLM2 error: {response_b.error}")
            
            # Handle case where both LLMs failed
            if not response_a.json_data and not response_b.json_data:
                logger.error(f"Both LLMs failed for {species_name}")
                if iteration == self.max_iterations:
                    return ValidationResult(
                        species_name=species_name,
                        final_json={},
                        status="FAILED",
                        confidence_score=0.0,
                        iterations_used=iteration,
                        resolved_conflicts=[],
                        llm1_response=response_a,
                        llm2_response=response_b,
                        errors=errors
                    )
                continue
            
            # Step 3: Validate and merge with LLM 3 (Claude Opus)
            validation_output = self.validator.validate_and_merge(
                species_name=species_name,
                template=template,
                json_a=response_a.json_data,
                json_b=response_b.json_data,
                evidence_text=evidence_text,
                model_a_name="gpt-5.2",
                model_b_name="claude-sonnet-4.5"
            )
            
            # Extract results
            final_json = validation_output.get("final_species_json", {})
            report = validation_output.get("validation_report", {})
            
            confidence = report.get("confidence_score", 0.0)
            status = report.get("status", "UNKNOWN")
            conflicts = report.get("resolved_conflicts", [])
            
            result = ValidationResult(
                species_name=species_name,
                final_json=final_json,
                status=status,
                confidence_score=confidence,
                iterations_used=iteration,
                resolved_conflicts=conflicts,
                llm1_response=response_a,
                llm2_response=response_b,
                validation_report=report,
                errors=errors
            )
            
            # Keep track of best result
            if best_result is None or confidence > best_result.confidence_score:
                best_result = result
            
            # Check if we meet the confidence threshold
            if confidence >= self.confidence_threshold:
                logger.info(
                    f"Validation successful for {species_name}: "
                    f"confidence={confidence:.2f}, status={status}"
                )
                return result
            
            # Generate feedback for next iteration
            if iteration < self.max_iterations:
                feedback = self.validator.generate_feedback(report)
                logger.info(f"Confidence {confidence:.2f} < {self.confidence_threshold}, regenerating...")
        
        # Return best result after max iterations
        logger.warning(
            f"Max iterations reached for {species_name}. "
            f"Best confidence: {best_result.confidence_score:.2f}"
        )
        return best_result


def compare_json_fields(
    json_a: Dict[str, Any],
    json_b: Dict[str, Any],
    path: str = ""
) -> List[Dict[str, Any]]:
    """
    Recursively compare two JSON objects and identify differences.
    
    Args:
        json_a: First JSON object.
        json_b: Second JSON object.
        path: Current path in the JSON structure.
        
    Returns:
        List of difference records.
    """
    differences = []
    
    all_keys = set(json_a.keys()) | set(json_b.keys())
    
    for key in all_keys:
        current_path = f"{path}.{key}" if path else key
        
        val_a = json_a.get(key)
        val_b = json_b.get(key)
        
        if val_a != val_b:
            if isinstance(val_a, dict) and isinstance(val_b, dict):
                # Recurse into nested dicts
                differences.extend(compare_json_fields(val_a, val_b, current_path))
            else:
                differences.append({
                    "field": current_path,
                    "value_a": val_a,
                    "value_b": val_b
                })
    
    return differences


def format_validation_summary(result: ValidationResult) -> str:
    """
    Format a human-readable summary of validation results.
    
    Args:
        result: The ValidationResult to summarize.
        
    Returns:
        Formatted summary string.
    """
    lines = [
        f"Validation Summary: {result.species_name}",
        "=" * 50,
        f"Status: {result.status}",
        f"Confidence Score: {result.confidence_score:.2f}",
        f"Iterations Used: {result.iterations_used}",
        f"Conflicts Resolved: {len(result.resolved_conflicts)}",
    ]
    
    if result.resolved_conflicts:
        lines.append("\nResolved Conflicts:")
        for conflict in result.resolved_conflicts:
            lines.append(f"  - {conflict.get('field', 'unknown')}: {conflict.get('justification', 'N/A')}")
    
    if result.errors:
        lines.append("\nErrors Encountered:")
        for error in result.errors:
            lines.append(f"  - {error}")
    
    return "\n".join(lines)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print("Validator module loaded successfully.")
