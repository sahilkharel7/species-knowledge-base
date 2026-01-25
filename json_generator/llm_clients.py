"""
LLM Clients Module

Handles communication with OpenAI and Anthropic APIs for JSON generation.
Provides structured prompts for species data extraction and validation.
"""

import json
import logging
import os
import time
import urllib.error
import urllib.request
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Dict, Optional


def _http_post_json(
    url: str,
    headers: Dict[str, str],
    payload: Dict[str, Any],
    timeout_seconds: int = 180,
) -> Dict[str, Any]:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    for k, v in headers.items():
        req.add_header(k, v)

    try:
        with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", errors="replace")
        except Exception:
            body = ""
        raise RuntimeError(f"HTTP {e.code} from {url}: {body or e.reason}")
    except urllib.error.URLError as e:
        raise RuntimeError(f"Network error calling {url}: {e}")


def _http_get_json(
    url: str,
    headers: Dict[str, str],
    timeout_seconds: int = 60,
) -> Dict[str, Any]:
    req = urllib.request.Request(url, method="GET")
    for k, v in headers.items():
        req.add_header(k, v)

    try:
        with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", errors="replace")
        except Exception:
            body = ""
        raise RuntimeError(f"HTTP {e.code} from {url}: {body or e.reason}")
    except urllib.error.URLError as e:
        raise RuntimeError(f"Network error calling {url}: {e}")

logger = logging.getLogger(__name__)


FIELD_DEFINITIONS = """FIELD DEFINITIONS (what each template field means):
- scientific_name: Official Latin botanical name
- common_name: Everyday name for the plant
- suitability_tier: Ranking for how well-suited the plant is for specific uses
- traits.flower_color: Colors of the blooms
- traits.bloom_season: Months when flowers appear
- traits.sun: Light/shade requirements
- traits.water: Moisture and irrigation needs
- traits.deer_resistant: Whether deer avoid eating it
- traits.pollinators: Animals that pollinate the flowers
- traits.maintenance: Care requirements and common issues
- traits.height: How tall the plant grows
- traits.width: How wide the plant spreads
- traits.native_regions: Geographic areas where it naturally occurs
- traits.soil_type: Preferred soil conditions
- traits.growth_rate: How fast the plant develops
- traits.wildlife_value: Benefits to animals and ecosystems
- traits.seasonal_interest: Appealing features throughout the year
- traits.flower_size_original: Description of bloom size (as stated in sources)
- traits.flower_size_class: Categorized bloom size derived from flower_size_original
- traits.inflorescence: Whether flowers grow in clusters
- care_summary: Condensed growing instructions
- description: Detailed botanical and habitat information
- usda_Hardiness_zones: Geographic zones where it survives winter temperatures
- what_else_matters: Additional noteworthy characteristics
"""


def _get_evidence_char_limit(env_name: str, default: int) -> int:
    """Get a bounded evidence character limit from env."""
    raw = os.getenv(env_name)
    if not raw:
        return default
    try:
        val = int(raw)
    except Exception:
        return default
    # Safety bounds to avoid enormous requests.
    if val < 10_000:
        return 10_000
    if val > 250_000:
        return 250_000
    return val


def _resolve_anthropic_model(model: str, role: str) -> tuple[str, str]:
    """Resolve friendly Anthropic model names to concrete API model IDs.

    Anthropic's API expects specific model IDs. The project-level spec uses friendly
    names (e.g. "claude-sonnet-4.5" / "claude-opus-4.5"). We support those
    friendly names while mapping them to real IDs via environment variables.

    Env overrides:
      - ANTHROPIC_SONNET_MODEL_ID
      - ANTHROPIC_OPUS_MODEL_ID

    Fallbacks are provided to make the pipeline run out-of-the-box.
    """
    friendly = model
    m = (model or "").strip()

    # Allow direct usage of a real model ID.
    if m and not m.startswith("claude-"):
        return m, friendly

    if m == "claude-sonnet-4.5":
        api_model = os.getenv("ANTHROPIC_SONNET_MODEL_ID") or os.getenv("ANTHROPIC_MODEL_ID")
        if not api_model:
            # Conservative, known Anthropic ID (update via env if you want newer).
            api_model = "claude-3-5-sonnet-20241022"
        return api_model, friendly

    if m == "claude-opus-4.5":
        api_model = os.getenv("ANTHROPIC_OPUS_MODEL_ID") or os.getenv("ANTHROPIC_MODEL_ID")
        if not api_model:
            api_model = "claude-3-opus-20240229"
        return api_model, friendly

    # Default: pass through (may still 404 if not a valid Anthropic model).
    return m, friendly


def _anthropic_list_model_ids(base_url: str, api_key: str) -> list[str]:
    """Best-effort list of available Anthropic model IDs for this key."""
    url = f"{base_url}/models"
    headers = {
        "x-api-key": api_key,
        "anthropic-version": os.getenv("ANTHROPIC_VERSION", "2023-06-01"),
        "Content-Type": "application/json",
    }
    data = _http_get_json(url=url, headers=headers)

    # Common response shapes over time:
    # {"data": [{"id": "..."}, ...]}
    # {"models": [{"id": "..."}, ...]}
    items = []
    if isinstance(data, dict):
        if isinstance(data.get("data"), list):
            items = data.get("data")
        elif isinstance(data.get("models"), list):
            items = data.get("models")

    ids: list[str] = []
    for item in items:
        if isinstance(item, dict) and isinstance(item.get("id"), str):
            ids.append(item["id"])
    return ids


def _pick_anthropic_model_id(model_ids: list[str], preference: str) -> Optional[str]:
    """Pick a model id matching preference ('sonnet' or 'opus')."""
    if not model_ids:
        return None
    pref = preference.lower().strip()

    # Prefer latest-looking IDs (lexicographic works ok for YYYYMMDD suffixes).
    candidates = [m for m in model_ids if pref in m.lower()]
    if candidates:
        return sorted(candidates)[-1]

    # Fallback: any claude model
    candidates = [m for m in model_ids if "claude" in m.lower()]
    return sorted(candidates)[-1] if candidates else None


@dataclass
class LLMResponse:
    """Represents a response from an LLM."""
    model: str
    content: str
    json_data: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    tokens_used: int = 0


class BaseLLMClient(ABC):
    """Abstract base class for LLM clients."""
    
    @abstractmethod
    def generate_species_json(
        self,
        species_name: str,
        template: Dict[str, Any],
        evidence_text: str,
        feedback: Optional[str] = None
    ) -> LLMResponse:
        """Generate a species JSON based on template and evidence."""
        pass


class OpenAIClient(BaseLLMClient):
    """OpenAI GPT client for species JSON generation."""
    
    def __init__(
        self,
        api_key: Optional[str] = None,
        model: str = "gpt-5.2",
        audit_log_dir: Optional[str] = None,
    ):
        """
        Initialize the OpenAI client.
        
        Args:
            api_key: OpenAI API key. If not provided, reads from OPENAI_API_KEY env var.
            model: Model to use for generation.
        """
        self.api_key = api_key or os.getenv("OPENAI_API_KEY")
        if not self.api_key:
            raise ValueError("OpenAI API key not provided")

        self.base_url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
        self.model = model
        self.audit_log_dir = audit_log_dir
        logger.info(f"Initialized OpenAI client with model: {model}")
    
    def generate_species_json(
        self,
        species_name: str,
        template: Dict[str, Any],
        evidence_text: str,
        feedback: Optional[str] = None
    ) -> LLMResponse:
        """
        Generate species JSON using OpenAI.
        
        Args:
            species_name: The species to generate data for.
            template: The JSON template to follow.
            evidence_text: Extracted PDF evidence text.
            feedback: Optional feedback from validator for regeneration.
            
        Returns:
            LLMResponse containing the generated JSON.
        """
        system_prompt = self._build_system_prompt(template)
        user_prompt = self._build_user_prompt(species_name, evidence_text, feedback)

        if self.audit_log_dir:
            from audit_logger import redact_large_text_fields, write_audit_event

            write_audit_event(
                self.audit_log_dir,
                event_type="openai.request",
                species_name=species_name,
                payload=redact_large_text_fields(
                    {
                        "model": self.model,
                        "system_prompt": system_prompt,
                        "user_prompt": user_prompt,
                    }
                ),
            )
        
        try:
            logger.info(f"Calling OpenAI ({self.model}) for species: {species_name}")
            start = time.perf_counter()

            url = f"{self.base_url}/chat/completions"
            headers = {
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            }
            payload = {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "temperature": 0.2,
                # Newer OpenAI models (incl. GPT-5.x) use max_completion_tokens.
                "max_completion_tokens": 8000,
                "response_format": {"type": "json_object"},
            }

            response = _http_post_json(url=url, headers=headers, payload=payload)
            choices = response.get("choices") or []
            content = ((choices[0].get("message") or {}).get("content")) if choices else ""
            usage = response.get("usage") or {}
            tokens_used = int(usage.get("total_tokens") or 0)

            logger.info(
                f"OpenAI call completed in {time.perf_counter() - start:.2f}s "
                f"(tokens={tokens_used})"
            )

            if self.audit_log_dir:
                from audit_logger import redact_large_text_fields, write_audit_event

                write_audit_event(
                    self.audit_log_dir,
                    event_type="openai.response",
                    species_name=species_name,
                    payload=redact_large_text_fields(
                        {
                            "model": self.model,
                            "tokens_used": tokens_used,
                            "raw_content": content,
                        }
                    ),
                )
            
            # Parse the JSON response
            try:
                json_data = json.loads(content)
                logger.info(f"OpenAI successfully generated JSON for {species_name}")
                return LLMResponse(
                    model=self.model,
                    content=content,
                    json_data=json_data,
                    tokens_used=tokens_used
                )
            except json.JSONDecodeError as e:
                logger.error(f"OpenAI returned invalid JSON: {e}")
                return LLMResponse(
                    model=self.model,
                    content=content,
                    error=f"Invalid JSON response: {e}",
                    tokens_used=tokens_used
                )
                
        except Exception as e:
            logger.error(f"OpenAI API error: {e}")
            return LLMResponse(
                model=self.model,
                content="",
                error=str(e)
            )
    
    def _build_system_prompt(self, template: Dict[str, Any]) -> str:
        """Build the system prompt for JSON generation."""
        return f"""You are a scientific data extraction specialist generating structured JSON for biological species data.

CRITICAL RULES:
1. Output ONLY valid JSON - no additional text, explanations, or markdown
2. Follow the template structure EXACTLY - all keys must match
3. Extract data ONLY from the provided evidence - NEVER hallucinate or invent data
4. Use null for any field where evidence is insufficient or unclear
5. Be precise with units and measurements
6. Preserve scientific accuracy above all else

{FIELD_DEFINITIONS}

SOURCE PRIORITY RULE (HIGHEST TRUST FIRST):
When the same field appears in multiple sources or sources conflict, resolve using this strict priority:
1) Missouri Botanical Garden (MBG)
2) USDA
3) iNaturalist
4) LBJ
5) NCSU
6) Wikipedia
Use the SOURCE headers in the evidence ("SOURCE: <filename>") to identify which source a statement comes from.
If a higher-priority source conflicts with a lower-priority source, always use the higher-priority one.

EXTRACTION DEPTH:
The PDFs contain more detail than a typical summary. Extract ALL available details that fit the template fields.

FLOWER SIZE CLASS RULE:
- Populate traits.flower_size_class based on traits.flower_size_original using this mapping (convert to mm if needed):
    Minute: < 1 mm
    Micro: 1–5 mm
    Small: >5–10 mm
    Medium: >10–20 mm
    Large: >20–40 mm
    Very Large: >40 mm
    Showy: qualitative only when evidence explicitly says showy/conspicuous.

TEMPLATE TO FOLLOW:
{json.dumps(template, indent=2)}

The output must be a single species object following this template exactly."""
    
    def _build_user_prompt(
        self,
        species_name: str,
        evidence_text: str,
        feedback: Optional[str] = None
    ) -> str:
        """Build the user prompt with species and evidence."""
        limit = _get_evidence_char_limit("EVIDENCE_CHAR_LIMIT_OPENAI", 80000)
        prompt = f"""Generate a complete JSON entry for the species: {species_name}

EXTRACTED EVIDENCE FROM PDF SOURCES:
{evidence_text[:limit]}  # Truncate to avoid token limits

INSTRUCTIONS:
1. Extract all relevant information from the evidence above
2. Map the information to the template fields
3. Use null for any field without clear evidence
4. Ensure all measurements include proper units
5. List arrays should contain all relevant items from evidence

OUTPUT: Generate ONLY the JSON object for this species. No explanations."""

        if feedback:
            prompt += f"""

VALIDATOR FEEDBACK (address these issues):
{feedback}"""

        return prompt


class AnthropicClient(BaseLLMClient):
    """Anthropic Claude client for species JSON generation."""
    
    def __init__(
        self,
        api_key: Optional[str] = None,
        model: str = "claude-sonnet-4.5",
        audit_log_dir: Optional[str] = None,
    ):
        """
        Initialize the Anthropic client.
        
        Args:
            api_key: Anthropic API key. If not provided, reads from ANTHROPIC_API_KEY env var.
            model: Model to use for generation.
        """
        self.api_key = api_key or os.getenv("ANTHROPIC_API_KEY")
        if not self.api_key:
            raise ValueError("Anthropic API key not provided")

        self.base_url = os.getenv("ANTHROPIC_BASE_URL", "https://api.anthropic.com/v1")
        self.api_model, self.model = _resolve_anthropic_model(model, role="generator")
        self.audit_log_dir = audit_log_dir
        if self.api_model != self.model:
            logger.info(
                f"Initialized Anthropic client with model: {self.model} (api_model={self.api_model})"
            )
        else:
            logger.info(f"Initialized Anthropic client with model: {self.model}")
    
    def generate_species_json(
        self,
        species_name: str,
        template: Dict[str, Any],
        evidence_text: str,
        feedback: Optional[str] = None
    ) -> LLMResponse:
        """
        Generate species JSON using Anthropic Claude.
        
        Args:
            species_name: The species to generate data for.
            template: The JSON template to follow.
            evidence_text: Extracted PDF evidence text.
            feedback: Optional feedback from validator for regeneration.
            
        Returns:
            LLMResponse containing the generated JSON.
        """
        system_prompt = self._build_system_prompt(template)
        user_prompt = self._build_user_prompt(species_name, evidence_text, feedback)

        if self.audit_log_dir:
            from audit_logger import redact_large_text_fields, write_audit_event

            write_audit_event(
                self.audit_log_dir,
                event_type="anthropic.request",
                species_name=species_name,
                payload=redact_large_text_fields(
                    {
                        "model": self.model,
                        "system_prompt": system_prompt,
                        "user_prompt": user_prompt,
                    }
                ),
            )
        
        def _do_call(model_id: str) -> LLMResponse:
            logger.info(f"Calling Anthropic ({self.model}) for species: {species_name}")

            start = time.perf_counter()

            url = f"{self.base_url}/messages"
            headers = {
                "x-api-key": self.api_key,
                "anthropic-version": os.getenv("ANTHROPIC_VERSION", "2023-06-01"),
                "Content-Type": "application/json",
            }
            payload = {
                "model": model_id,
                "max_tokens": 8000,
                "system": system_prompt,
                "messages": [{"role": "user", "content": user_prompt}],
            }

            response = _http_post_json(url=url, headers=headers, payload=payload)
            content_blocks = response.get("content") or []
            content = content_blocks[0].get("text") if content_blocks else ""
            usage = response.get("usage") or {}
            tokens_used = int(usage.get("input_tokens") or 0) + int(usage.get("output_tokens") or 0)

            logger.info(
                f"Anthropic call completed in {time.perf_counter() - start:.2f}s "
                f"(tokens={tokens_used})"
            )

            if self.audit_log_dir:
                from audit_logger import redact_large_text_fields, write_audit_event

                write_audit_event(
                    self.audit_log_dir,
                    event_type="anthropic.response",
                    species_name=species_name,
                    payload=redact_large_text_fields(
                        {
                            "model": self.model,
                            "tokens_used": tokens_used,
                            "raw_content": content,
                        }
                    ),
                )
            
            # Extract JSON from response (Claude might include some text)
            json_str = self._extract_json(content)
            
            try:
                json_data = json.loads(json_str)
                logger.info(f"Anthropic successfully generated JSON for {species_name}")
                return LLMResponse(
                    model=self.model,
                    content=content,
                    json_data=json_data,
                    tokens_used=tokens_used
                )
            except json.JSONDecodeError as e:
                logger.error(f"Anthropic returned invalid JSON: {e}")
                return LLMResponse(
                    model=self.model,
                    content=content,
                    error=f"Invalid JSON response: {e}",
                    tokens_used=tokens_used
                )

        try:
            return _do_call(self.api_model)
        except Exception as e:
            # Auto-detect available models if the configured model is not found.
            msg = str(e)
            if "not_found_error" in msg and "model:" in msg:
                try:
                    ids = _anthropic_list_model_ids(self.base_url, self.api_key)
                    picked = _pick_anthropic_model_id(ids, preference="sonnet")
                    if picked and picked != self.api_model:
                        logger.warning(
                            f"Anthropic model '{self.api_model}' not found; retrying with available model '{picked}'. "
                            f"(Set ANTHROPIC_SONNET_MODEL_ID to pin a model.)"
                        )
                        self.api_model = picked
                        return _do_call(self.api_model)
                except Exception as e2:
                    logger.warning(f"Anthropic model auto-detection failed: {e2}")

            logger.error(f"Anthropic API error: {e}")
            return LLMResponse(
                model=self.model,
                content="",
                error=str(e)
            )
    
    def _build_system_prompt(self, template: Dict[str, Any]) -> str:
        """Build the system prompt for JSON generation."""
        return f"""You are a scientific data extraction specialist generating structured JSON for biological species data.

CRITICAL RULES:
1. Output ONLY valid JSON - no additional text, explanations, or markdown code blocks
2. Follow the template structure EXACTLY - all keys must match
3. Extract data ONLY from the provided evidence - NEVER hallucinate or invent data
4. Use null for any field where evidence is insufficient or unclear
5. Be precise with units and measurements
6. Preserve scientific accuracy above all else

{FIELD_DEFINITIONS}

SOURCE PRIORITY RULE (HIGHEST TRUST FIRST):
When the same field appears in multiple sources or sources conflict, resolve using this strict priority:
1) Missouri Botanical Garden (MBG)
2) USDA
3) iNaturalist
4) LBJ
5) NCSU
6) Wikipedia
Use the SOURCE headers in the evidence ("SOURCE: <filename>") to identify which source a statement comes from.
If a higher-priority source conflicts with a lower-priority source, always use the higher-priority one.

EXTRACTION DEPTH:
The PDFs contain more detail than a typical summary. Extract ALL available details that fit the template fields.

FLOWER SIZE CLASS RULE:
- Populate traits.flower_size_class based on traits.flower_size_original using this mapping (convert to mm if needed):
    Minute: < 1 mm
    Micro: 1–5 mm
    Small: >5–10 mm
    Medium: >10–20 mm
    Large: >20–40 mm
    Very Large: >40 mm
    Showy: qualitative only when evidence explicitly says showy/conspicuous.

TEMPLATE TO FOLLOW:
{json.dumps(template, indent=2)}

The output must be a single species object following this template exactly."""
    
    def _build_user_prompt(
        self,
        species_name: str,
        evidence_text: str,
        feedback: Optional[str] = None
    ) -> str:
        """Build the user prompt with species and evidence."""
        limit = _get_evidence_char_limit("EVIDENCE_CHAR_LIMIT_ANTHROPIC", 120000)
        prompt = f"""Generate a complete JSON entry for the species: {species_name}

EXTRACTED EVIDENCE FROM PDF SOURCES:
{evidence_text[:limit]}  # Claude has larger context

INSTRUCTIONS:
1. Extract all relevant information from the evidence above
2. Map the information to the template fields
3. Use null for any field without clear evidence
4. Ensure all measurements include proper units
5. List arrays should contain all relevant items from evidence

OUTPUT: Generate ONLY the raw JSON object for this species. No markdown, no explanations, no code blocks."""

        if feedback:
            prompt += f"""

VALIDATOR FEEDBACK (address these issues):
{feedback}"""

        return prompt
    
    def _extract_json(self, content: str) -> str:
        """Extract JSON from response that might contain additional text."""
        # Try to find JSON object in the response
        content = content.strip()
        
        # If it starts with {, assume it's pure JSON
        if content.startswith("{"):
            # Find the matching closing brace
            brace_count = 0
            for i, char in enumerate(content):
                if char == "{":
                    brace_count += 1
                elif char == "}":
                    brace_count -= 1
                    if brace_count == 0:
                        return content[:i+1]
            return content
        
        # Try to find JSON block in markdown code blocks
        if "```json" in content:
            start = content.find("```json") + 7
            end = content.find("```", start)
            if end > start:
                return content[start:end].strip()
        
        if "```" in content:
            start = content.find("```") + 3
            end = content.find("```", start)
            if end > start:
                return content[start:end].strip()
        
        return content


class ValidatorClient:
    """Anthropic Claude Opus client for validation and final arbitration."""
    
    def __init__(
        self,
        api_key: Optional[str] = None,
        model: str = "claude-opus-4.5",
        audit_log_dir: Optional[str] = None,
    ):
        """
        Initialize the validator client.
        
        Args:
            api_key: Anthropic API key.
            model: Model to use for validation (Claude Opus).
        """
        self.api_key = api_key or os.getenv("ANTHROPIC_API_KEY")
        if not self.api_key:
            raise ValueError("Anthropic API key not provided")

        self.base_url = os.getenv("ANTHROPIC_BASE_URL", "https://api.anthropic.com/v1")
        self.api_model, self.model = _resolve_anthropic_model(model, role="validator")
        self.audit_log_dir = audit_log_dir
        if self.api_model != self.model:
            logger.info(
                f"Initialized Validator client with model: {self.model} (api_model={self.api_model})"
            )
        else:
            logger.info(f"Initialized Validator client with model: {self.model}")
    
    def validate_and_merge(
        self,
        species_name: str,
        template: Dict[str, Any],
        json_a: Dict[str, Any],
        json_b: Dict[str, Any],
        evidence_text: str,
        model_a_name: str = "gpt-5.2",
        model_b_name: str = "claude-sonnet-4.5"
    ) -> Dict[str, Any]:
        """
        Validate and merge two JSON outputs into a final authoritative version.
        
        Args:
            species_name: The species being validated.
            template: The JSON template for reference.
            json_a: First LLM's JSON output.
            json_b: Second LLM's JSON output.
            evidence_text: Original PDF evidence for verification.
            model_a_name: Name of first model for reporting.
            model_b_name: Name of second model for reporting.
            
        Returns:
            Dictionary containing final_species_json and validation_report.
        """
        system_prompt = self._build_validator_system_prompt()
        user_prompt = self._build_validator_user_prompt(
            species_name, template, json_a, json_b, evidence_text,
            model_a_name, model_b_name
        )

        if self.audit_log_dir:
            from audit_logger import redact_large_text_fields, write_audit_event

            write_audit_event(
                self.audit_log_dir,
                event_type="validator.request",
                species_name=species_name,
                payload=redact_large_text_fields(
                    {
                        "model": self.model,
                        "system_prompt": system_prompt,
                        "user_prompt": user_prompt,
                    }
                ),
            )
        
        def _do_call(model_id: str) -> Dict[str, Any]:
            logger.info(f"Validating JSON for species: {species_name}")

            start = time.perf_counter()

            url = f"{self.base_url}/messages"
            headers = {
                "x-api-key": self.api_key,
                "anthropic-version": os.getenv("ANTHROPIC_VERSION", "2023-06-01"),
                "Content-Type": "application/json",
            }
            payload = {
                "model": model_id,
                "max_tokens": 12000,
                "system": system_prompt,
                "messages": [{"role": "user", "content": user_prompt}],
            }

            response = _http_post_json(url=url, headers=headers, payload=payload)
            content_blocks = response.get("content") or []
            content = content_blocks[0].get("text") if content_blocks else ""

            logger.info(
                f"Validator call completed in {time.perf_counter() - start:.2f}s"
            )

            if self.audit_log_dir:
                from audit_logger import redact_large_text_fields, write_audit_event

                write_audit_event(
                    self.audit_log_dir,
                    event_type="validator.response",
                    species_name=species_name,
                    payload=redact_large_text_fields(
                        {
                            "model": self.model,
                            "raw_content": content,
                        }
                    ),
                )
            
            # Extract JSON from response
            json_str = self._extract_json(content)
            
            try:
                result = json.loads(json_str)
                logger.info(f"Validation completed for {species_name}")
                return result
            except json.JSONDecodeError as e:
                logger.error(f"Validator returned invalid JSON: {e}")
                # Return a minimal valid response
                return {
                    "final_species_json": json_a if json_a else json_b,
                    "validation_report": {
                        "status": "LOW_CONFIDENCE",
                        "resolved_conflicts": [],
                        "confidence_score": 0.5,
                        "iterations_used": 1,
                        "error": f"Validator JSON parse error: {e}"
                    }
                }

        try:
            return _do_call(self.api_model)
        except Exception as e:
            msg = str(e)
            if "not_found_error" in msg and "model:" in msg:
                try:
                    ids = _anthropic_list_model_ids(self.base_url, self.api_key)
                    picked = _pick_anthropic_model_id(ids, preference="opus")
                    if picked and picked != self.api_model:
                        logger.warning(
                            f"Validator model '{self.api_model}' not found; retrying with available model '{picked}'. "
                            f"(Set ANTHROPIC_OPUS_MODEL_ID to pin a model.)"
                        )
                        self.api_model = picked
                        return _do_call(self.api_model)
                except Exception as e2:
                    logger.warning(f"Validator model auto-detection failed: {e2}")

            logger.error(f"Validator API error: {e}")
            return {
                "final_species_json": json_a if json_a else json_b,
                "validation_report": {
                    "status": "LOW_CONFIDENCE",
                    "resolved_conflicts": [],
                    "confidence_score": 0.3,
                    "iterations_used": 1,
                    "error": str(e)
                }
            }
    
    def _build_validator_system_prompt(self) -> str:
        """Build the system prompt for the validator."""
        return """You are the FINAL AUTHORITY validator for scientific species data. Your role is critical:

1. Compare two independent JSON outputs field-by-field
2. Resolve ALL conflicts using ONLY the PDF evidence provided
3. NEVER hallucinate - if evidence is unclear, use null
4. Normalize wording, units, and formatting for consistency
5. Remove any hallucinated fields not supported by evidence
6. Produce ONE final authoritative JSON

""" + FIELD_DEFINITIONS + """

SOURCE PRIORITY RULE (HIGHEST TRUST FIRST):
When sources conflict or disagree, you MUST resolve using this strict priority:
1) Missouri Botanical Garden (MBG)
2) USDA
3) iNaturalist
4) LBJ
5) NCSU
6) Wikipedia
Use the SOURCE headers in the evidence ("SOURCE: <filename>") to identify which source a statement comes from.
If a higher-priority source conflicts with a lower-priority one, always choose the higher-priority value.

NORMALIZATION RULE (FLOWER SIZE CLASS):
- Ensure traits.flower_size_class matches traits.flower_size_original using this mapping (convert to mm if needed):
    Minute: < 1 mm; Micro: 1–5 mm; Small: >5–10 mm; Medium: >10–20 mm; Large: >20–40 mm; Very Large: >40 mm.
    Use Showy only when evidence explicitly describes showy/conspicuous.

OUTPUT FORMAT (STRICT JSON ONLY):
{
  "final_species_json": {
    // The complete, validated species JSON following the template exactly
  },
  "validation_report": {
    "status": "APPROVED | APPROVED_WITH_RESOLUTION | LOW_CONFIDENCE",
    "resolved_conflicts": [
      {
        "field": "field_name",
                "gpt5_2": "value from GPT-5.2",
                "sonnet_4_5": "value from Claude Sonnet 4.5",
        "final_value": "chosen value",
        "justification": "PDF-based reasoning"
      }
    ],
    "confidence_score": 0.0 to 1.0,
    "iterations_used": 1
  }
}

CRITICAL: Output ONLY the JSON object above. No markdown, no explanations, no additional text."""
    
    def _build_validator_user_prompt(
        self,
        species_name: str,
        template: Dict[str, Any],
        json_a: Dict[str, Any],
        json_b: Dict[str, Any],
        evidence_text: str,
        model_a_name: str,
        model_b_name: str
    ) -> str:
        """Build the user prompt for validation."""
        limit = _get_evidence_char_limit("EVIDENCE_CHAR_LIMIT_VALIDATOR", 120000)
        return f"""VALIDATE AND MERGE JSON FOR: {species_name}

TEMPLATE REFERENCE:
{json.dumps(template, indent=2)}

JSON FROM {model_a_name.upper()}:
{json.dumps(json_a, indent=2) if json_a else "ERROR: No JSON generated"}

JSON FROM {model_b_name.upper()}:
{json.dumps(json_b, indent=2) if json_b else "ERROR: No JSON generated"}

ORIGINAL PDF EVIDENCE:
{evidence_text[:limit]}

INSTRUCTIONS:
1. Compare each field between the two JSONs
2. For conflicts, determine the correct value from PDF evidence
3. If neither value is supported by evidence, use null
4. Ensure the final JSON matches the template structure exactly
5. Report all resolved conflicts with justifications
6. Assign a confidence score (0.0-1.0) based on evidence quality

OUTPUT: Generate ONLY the validation result JSON object."""
    
    def _extract_json(self, content: str) -> str:
        """Extract JSON from response."""
        content = content.strip()
        
        if content.startswith("{"):
            brace_count = 0
            for i, char in enumerate(content):
                if char == "{":
                    brace_count += 1
                elif char == "}":
                    brace_count -= 1
                    if brace_count == 0:
                        return content[:i+1]
            return content
        
        if "```json" in content:
            start = content.find("```json") + 7
            end = content.find("```", start)
            if end > start:
                return content[start:end].strip()
        
        if "```" in content:
            start = content.find("```") + 3
            end = content.find("```", start)
            if end > start:
                return content[start:end].strip()
        
        return content
    
    def generate_feedback(self, validation_report: Dict[str, Any]) -> str:
        """
        Generate feedback for regeneration based on validation report.
        
        Args:
            validation_report: The validation report from a previous run.
            
        Returns:
            Feedback string for the generator LLMs.
        """
        feedback_parts = []
        
        if validation_report.get("resolved_conflicts"):
            feedback_parts.append("CONFLICTS FOUND AND RESOLVED:")
            for conflict in validation_report["resolved_conflicts"]:
                feedback_parts.append(
                    f"- Field '{conflict['field']}': "
                    f"Chose '{conflict.get('final_value')}' because: {conflict.get('justification', 'N/A')}"
                )
        
        if validation_report.get("error"):
            feedback_parts.append(f"ERROR: {validation_report['error']}")
        
        score = validation_report.get("confidence_score", 0)
        if score < 0.9:
            feedback_parts.append(
                f"CONFIDENCE SCORE: {score} (below 0.9 threshold). "
                "Please provide more precise data extraction."
            )
        
        return "\n".join(feedback_parts) if feedback_parts else ""


class OpenAIValidatorClient:
    """OpenAI GPT validator for final arbitration (replaces Claude Opus when selected)."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: str = "gpt-5.2",
        audit_log_dir: Optional[str] = None,
    ):
        self.api_key = api_key or os.getenv("OPENAI_API_KEY")
        if not self.api_key:
            raise ValueError("OpenAI API key not provided")

        self.base_url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
        self.model = model
        self.audit_log_dir = audit_log_dir
        logger.info(f"Initialized OpenAI Validator client with model: {model}")

    def validate_and_merge(
        self,
        species_name: str,
        template: Dict[str, Any],
        json_a: Dict[str, Any],
        json_b: Dict[str, Any],
        evidence_text: str,
        model_a_name: str = "gpt-5.2",
        model_b_name: str = "claude-sonnet-4.5",
    ) -> Dict[str, Any]:
        system_prompt = self._build_validator_system_prompt()
        user_prompt = self._build_validator_user_prompt(
            species_name, template, json_a, json_b, evidence_text, model_a_name, model_b_name
        )

        if self.audit_log_dir:
            from audit_logger import redact_large_text_fields, write_audit_event

            write_audit_event(
                self.audit_log_dir,
                event_type="openai_validator.request",
                species_name=species_name,
                payload=redact_large_text_fields(
                    {
                        "model": self.model,
                        "system_prompt": system_prompt,
                        "user_prompt": user_prompt,
                    }
                ),
            )

        start = time.perf_counter()
        try:
            logger.info(f"Validating JSON for species: {species_name} (OpenAI validator)")

            url = f"{self.base_url}/chat/completions"
            headers = {
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            }
            payload = {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "temperature": 0.0,
                "max_completion_tokens": 8000,
                "response_format": {"type": "json_object"},
            }

            response = _http_post_json(url=url, headers=headers, payload=payload)
            choices = response.get("choices") or []
            content = ""
            if choices:
                msg = choices[0].get("message") or {}
                content = msg.get("content") or ""

            logger.info(
                f"OpenAI validator call completed in {time.perf_counter() - start:.2f}s"
            )

            if self.audit_log_dir:
                from audit_logger import redact_large_text_fields, write_audit_event

                write_audit_event(
                    self.audit_log_dir,
                    event_type="openai_validator.response",
                    species_name=species_name,
                    payload=redact_large_text_fields(
                        {
                            "model": self.model,
                            "raw_content": content,
                        }
                    ),
                )

            try:
                result = json.loads(content) if content else {}
                if isinstance(result, dict) and "final_species_json" in result:
                    return result
            except Exception:
                pass

            # Fallback minimal
            return {
                "final_species_json": json_a if json_a else json_b,
                "validation_report": {
                    "status": "LOW_CONFIDENCE",
                    "resolved_conflicts": [],
                    "confidence_score": 0.5,
                    "iterations_used": 1,
                    "error": "OpenAI validator returned invalid JSON",
                },
            }
        except Exception as e:
            logger.error(f"OpenAI validator API error: {e}")
            return {
                "final_species_json": json_a if json_a else json_b,
                "validation_report": {
                    "status": "LOW_CONFIDENCE",
                    "resolved_conflicts": [],
                    "confidence_score": 0.3,
                    "iterations_used": 1,
                    "error": str(e),
                },
            }

    def _build_validator_system_prompt(self) -> str:
        return (
            "You are the FINAL AUTHORITY validator for scientific species data. Your role is critical:\n\n"
            "1. Compare two independent JSON outputs field-by-field\n"
            "2. Resolve ALL conflicts using ONLY the PDF evidence provided\n"
            "3. NEVER hallucinate - if evidence is unclear, use null\n"
            "4. Normalize wording, units, and formatting for consistency\n"
            "5. Remove any hallucinated fields not supported by evidence\n"
            "6. Produce ONE final authoritative JSON\n\n"
            "SOURCE PRIORITY RULE (HIGHEST TRUST FIRST):\n"
            "When sources conflict or disagree, you MUST resolve using this strict priority:\n"
            "1) Missouri Botanical Garden (MBG)\n"
            "2) USDA\n"
            "3) iNaturalist\n"
            "4) LBJ\n"
            "5) NCSU\n"
            "6) Wikipedia\n"
            "Use the SOURCE headers in the evidence (\"SOURCE: <filename>\") to identify which source a statement comes from.\n"
            "If a higher-priority source conflicts with a lower-priority one, always choose the higher-priority value.\n\n"
            "NORMALIZATION RULE (FLOWER SIZE CLASS):\n"
            "- Ensure traits.flower_size_class matches traits.flower_size_original using this mapping (convert to mm if needed):\n"
            "  Minute: < 1 mm; Micro: 1–5 mm; Small: >5–10 mm; Medium: >10–20 mm; Large: >20–40 mm; Very Large: >40 mm.\n"
            "  Use Showy only when evidence explicitly describes showy/conspicuous.\n\n"
            + FIELD_DEFINITIONS
            + "\nOUTPUT FORMAT (STRICT JSON ONLY):\n"
            "{\n"
            "  \"final_species_json\": {\n"
            "    // The complete, validated species JSON following the template exactly\n"
            "  },\n"
            "  \"validation_report\": {\n"
            "    \"status\": \"APPROVED | APPROVED_WITH_RESOLUTION | LOW_CONFIDENCE\",\n"
            "    \"resolved_conflicts\": [\n"
            "      {\n"
            "        \"field\": \"field_name\",\n"
            "        \"gpt5_2\": \"value from GPT-5.2\",\n"
            "        \"sonnet_4_5\": \"value from Claude Sonnet 4.5\",\n"
            "        \"final_value\": \"chosen value\",\n"
            "        \"justification\": \"PDF-based reasoning\"\n"
            "      }\n"
            "    ],\n"
            "    \"confidence_score\": 0.0,\n"
            "    \"iterations_used\": 1\n"
            "  }\n"
            "}\n\n"
            "CRITICAL: Output ONLY the JSON object above."
        )

    def _build_validator_user_prompt(
        self,
        species_name: str,
        template: Dict[str, Any],
        json_a: Dict[str, Any],
        json_b: Dict[str, Any],
        evidence_text: str,
        model_a_name: str,
        model_b_name: str,
    ) -> str:
        limit = _get_evidence_char_limit("EVIDENCE_CHAR_LIMIT_VALIDATOR", 120000)
        return f"""VALIDATE AND MERGE JSON FOR: {species_name}

TEMPLATE REFERENCE:
{json.dumps(template, indent=2)}

JSON FROM {model_a_name.upper()}:
{json.dumps(json_a, indent=2) if json_a else "ERROR: No JSON generated"}

JSON FROM {model_b_name.upper()}:
{json.dumps(json_b, indent=2) if json_b else "ERROR: No JSON generated"}

ORIGINAL PDF EVIDENCE:
{evidence_text[:limit]}

INSTRUCTIONS:
1. Compare each field between the two JSONs
2. For conflicts, determine the correct value from PDF evidence
3. If neither value is supported by evidence, use null
4. Ensure the final JSON matches the template structure exactly
5. Report all resolved conflicts with justifications
6. Assign a confidence score (0.0-1.0) based on evidence quality

OUTPUT: Generate ONLY the validation result JSON object."""

    def generate_feedback(self, validation_report: Dict[str, Any]) -> str:
        # Reuse the same feedback logic as the Anthropic validator.
        feedback_parts = []

        if validation_report.get("resolved_conflicts"):
            feedback_parts.append("CONFLICTS FOUND AND RESOLVED:")
            for conflict in validation_report["resolved_conflicts"]:
                feedback_parts.append(
                    f"- Field '{conflict['field']}': "
                    f"Chose '{conflict.get('final_value')}' because: {conflict.get('justification', 'N/A')}"
                )

        if validation_report.get("error"):
            feedback_parts.append(f"ERROR: {validation_report['error']}")

        score = validation_report.get("confidence_score", 0)
        if score < 0.9:
            feedback_parts.append(
                f"CONFIDENCE SCORE: {score} (below 0.9 threshold). "
                "Please provide more precise data extraction."
            )

        return "\n".join(feedback_parts) if feedback_parts else ""


if __name__ == "__main__":
    # Test the module
    logging.basicConfig(level=logging.INFO)
    
    print("LLM Clients module loaded successfully.")
    print("Available clients: OpenAIClient, AnthropicClient, ValidatorClient")
