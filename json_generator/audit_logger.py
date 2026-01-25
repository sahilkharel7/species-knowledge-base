"""audit_logger

Writes structured, append-only audit logs for LLM prompts/responses.

Requirement coverage:
- "Log all LLM prompts and responses" without dumping massive blobs into the
  main human-readable run log.
- Stores SHA-256 hashes for large fields to preserve auditability.

Files written under: <log_dir>/audit/
"""

import hashlib
import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="ignore")).hexdigest()


def write_audit_event(
    log_dir: str,
    event_type: str,
    payload: Dict[str, Any],
    species_name: Optional[str] = None,
) -> str:
    """Write a single audit event as JSON.

    Args:
        log_dir: Base logs directory.
        event_type: Event type string (e.g., "openai.request").
        payload: Arbitrary structured payload.
        species_name: Optional species name for filename labeling.

    Returns:
        Path to the written audit file.
    """
    audit_dir = Path(log_dir) / "audit"
    audit_dir.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    safe_species = (species_name or "unknown").replace(" ", "_")
    filepath = audit_dir / f"{timestamp}__{event_type}__{safe_species}.json"

    envelope = {
        "timestamp": datetime.now().isoformat(),
        "event_type": event_type,
        "species": species_name,
        "payload": payload,
    }

    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(envelope, f, indent=2, ensure_ascii=False)

    logger.debug(f"Audit event written: {filepath}")
    return str(filepath)


def redact_large_text_fields(
    payload: Dict[str, Any],
    max_chars: int = 120_000,
) -> Dict[str, Any]:
    """Redact large string fields while preserving hash/length for auditability."""

    def redact_value(value: Any) -> Any:
        if isinstance(value, str) and len(value) > max_chars:
            return {
                "_truncated": True,
                "length": len(value),
                "sha256": _sha256(value),
                "head": value[:max_chars],
            }
        if isinstance(value, dict):
            return {k: redact_value(v) for k, v in value.items()}
        if isinstance(value, list):
            return [redact_value(v) for v in value]
        return value

    return redact_value(payload)
