"""Flower size parsing and classification.

We derive a categorical `flower_size_class` from the free-text `flower_size_original`.
The classification is intended to be deterministic and consistent across runs.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Optional


_UNIT_MARKERS = [
    ("mm", ["mm", "millimeter", "millimeters"]),
    ("cm", ["cm", "centimeter", "centimeters"]),
    ("in", ["inches", "inch", " in ", "\"", "in."]),
]


def _strip_parenthetical(text: str) -> str:
    # Prefer the primary measurement if the string contains converted units in parentheses.
    before = text.split("(", 1)[0]
    return before.strip() if before.strip() else text.strip()


def _parse_number_token(token: str) -> Optional[float]:
    token = token.strip()
    if not token:
        return None

    # Fraction like 1/2
    if re.fullmatch(r"\d+\s*/\s*\d+", token):
        n, d = token.split("/", 1)
        try:
            denom = float(d.strip())
            return float(n.strip()) / denom if denom != 0 else None
        except Exception:
            return None

    # Decimal / integer
    try:
        return float(token)
    except Exception:
        return None


def _extract_numeric_values(text: str) -> list[float]:
    # Capture integers, decimals, and simple fractions.
    tokens = re.findall(r"\d+\s*/\s*\d+|\d+(?:\.\d+)?", text)
    values: list[float] = []
    for t in tokens:
        v = _parse_number_token(t)
        if v is not None:
            values.append(v)
    return values


def _detect_unit(text: str) -> Optional[str]:
    lower = text.lower()

    # Choose the earliest occurring unit marker in the string.
    best_unit: Optional[str] = None
    best_idx: Optional[int] = None

    for unit, markers in _UNIT_MARKERS:
        for marker in markers:
            idx = lower.find(marker)
            if idx != -1 and (best_idx is None or idx < best_idx):
                best_idx = idx
                best_unit = unit

    return best_unit


def _to_mm(value: float, unit: Optional[str]) -> float:
    if unit == "in":
        return value * 25.4
    if unit == "cm":
        return value * 10.0
    # Default / mm
    return value


def flower_size_mm_from_original(flower_size_original: Optional[str]) -> Optional[float]:
    """Parse a representative flower size (mm) from the free-text original.

    Strategy:
    - If a range is provided, use the midpoint (more stable than min/max).
    - If multiple values are present, use min/max midpoint.
    - If units are missing, assume mm.
    """

    if not flower_size_original or not isinstance(flower_size_original, str):
        return None

    text = flower_size_original.strip()
    if not text:
        return None

    # Qualitative-only sizes can't be converted.
    lower = text.lower()
    if any(word in lower for word in ["minute", "micro", "small", "medium", "large", "very large"]):
        # We'll still allow numeric parsing if present.
        pass

    primary = _strip_parenthetical(text)
    unit = _detect_unit(primary)

    values = _extract_numeric_values(primary)
    if not values:
        return None

    v_min = min(values)
    v_max = max(values)
    representative = (v_min + v_max) / 2.0

    return _to_mm(representative, unit)


def flower_size_class_from_original(flower_size_original: Optional[str]) -> Optional[str]:
    """Derive the flower size class from `flower_size_original`.

    Categories (North American context):
    - Minute: < 1 mm
    - Micro: 1–5 mm
    - Small: >5–10 mm
    - Medium: >10–20 mm
    - Large: >20–40 mm
    - Very Large: >40 mm
    - Showy: qualitative; if the original explicitly describes as showy/conspicuous.
    """

    if not flower_size_original or not isinstance(flower_size_original, str):
        return None

    lower = flower_size_original.lower()
    if "showy" in lower or "conspicuous" in lower:
        return "Showy"

    mm = flower_size_mm_from_original(flower_size_original)
    if mm is None:
        return None

    if mm < 1.0:
        return "Minute"
    if mm <= 5.0:
        return "Micro"
    if mm <= 10.0:
        return "Small"
    if mm <= 20.0:
        return "Medium"
    if mm <= 40.0:
        return "Large"
    return "Very Large"


def apply_flower_size_class(species_json: Dict[str, Any]) -> None:
    """Mutate `species_json` in-place to populate `traits.flower_size_class`."""

    if not isinstance(species_json, dict):
        return

    traits = species_json.get("traits")
    if not isinstance(traits, dict):
        return

    original = traits.get("flower_size_original")
    cls = flower_size_class_from_original(original if isinstance(original, str) else None)

    if cls is None:
        return

    traits["flower_size_class"] = cls
