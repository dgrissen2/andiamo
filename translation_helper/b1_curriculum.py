"""B1 curriculum loader and validator (§9, A.13).

Loads b1_curriculum.json, validates schema integrity on load,
and provides lookup functions for category data.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

logger = logging.getLogger(__name__)

REQUIRED_CATEGORY_FIELDS = frozenset(
    {
        "category_id",
        "label",
        "subcategories",
        "common_scenarios",
        "communicative_functions",
        "grammar_functions",
        "register_notes",
    }
)

REQUIRED_TOP_LEVEL_FIELDS = frozenset({"version", "categories"})


class CurriculumValidationError(Exception):
    pass


def validate_curriculum(data: dict[str, Any]) -> list[str]:
    """Validate curriculum JSON structure. Returns list of errors."""
    errors: list[str] = []

    for field in REQUIRED_TOP_LEVEL_FIELDS:
        if field not in data:
            errors.append(f"missing top-level field: {field}")

    categories = data.get("categories", [])
    if not isinstance(categories, list):
        errors.append("categories must be a list")
        return errors

    if len(categories) == 0:
        errors.append("categories must not be empty")

    seen_ids: set[str] = set()
    for i, cat in enumerate(categories):
        if not isinstance(cat, dict):
            errors.append(f"categories[{i}] must be a dict")
            continue

        for field in REQUIRED_CATEGORY_FIELDS:
            if field not in cat:
                errors.append(f"categories[{i}] missing field: {field}")

        cid = cat.get("category_id", "")
        if not cid:
            errors.append(f"categories[{i}] has empty category_id")
        elif cid in seen_ids:
            errors.append(f"duplicate category_id: {cid}")
        else:
            seen_ids.add(cid)

        for list_field in (
            "subcategories",
            "common_scenarios",
            "communicative_functions",
            "grammar_functions",
            "register_notes",
        ):
            val = cat.get(list_field)
            if val is not None and not isinstance(val, list):
                errors.append(f"categories[{i}].{list_field} must be a list")

    return errors


def load_curriculum(
    path: str | None = None,
) -> dict[str, Any]:
    """Load and validate the B1 curriculum file.

    Raises CurriculumValidationError if validation fails.
    """
    if path is None:
        path = os.path.join(os.path.dirname(__file__), "b1_curriculum.json")

    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    errors = validate_curriculum(data)
    if errors:
        raise CurriculumValidationError(f"Curriculum validation failed: {'; '.join(errors)}")

    logger.info(
        "B1 curriculum loaded: %d categories, version %s",
        len(data["categories"]),
        data.get("version", "unknown"),
    )
    return data


def get_category_ids(data: dict[str, Any]) -> list[str]:
    return [c["category_id"] for c in data.get("categories", [])]


def get_category(data: dict[str, Any], category_id: str) -> dict[str, Any] | None:
    for cat in data.get("categories", []):
        if cat["category_id"] == category_id:
            return cat
    return None
