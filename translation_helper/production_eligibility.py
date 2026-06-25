"""Production eligibility predicate (§15.1).

Determines whether a vocab entry is eligible for production drills
based on recognition state, lookup history, priority, and user marks.
"""

from __future__ import annotations

from typing import Any


def is_eligible(entry: dict[str, Any]) -> bool:
    """Return True if the entry qualifies for production drills.

    A word becomes eligible when ANY of these are true (§15.1):
    - priority is "B1_CORE"
    - lookup_count >= 2
    - recognition consecutive_correct >= 2
    - user manually marked for production practice
    - appears in a generated lesson (has lesson_ids)
    """
    if entry.get("priority") == "B1_NA":
        return False
    if _is_b1_core(entry):
        return True
    if _has_repeated_lookups(entry):
        return True
    if _has_recognition_stability(entry):
        return True
    if _has_manual_production_mark(entry):
        return True
    if _appears_in_lesson(entry):
        return True
    return False


def explain_eligibility(entry: dict[str, Any]) -> dict[str, Any]:
    """Return eligibility status with per-rule breakdown."""
    rules = {
        "b1_na": entry.get("priority") == "B1_NA",
        "b1_core": _is_b1_core(entry),
        "repeated_lookups": _has_repeated_lookups(entry),
        "recognition_stability": _has_recognition_stability(entry),
        "manual_mark": _has_manual_production_mark(entry),
        "lesson_appearance": _appears_in_lesson(entry),
    }
    return {
        "eligible": False if rules["b1_na"] else any(v for k, v in rules.items() if k != "b1_na"),
        "rules": rules,
    }


def _is_b1_core(entry: dict[str, Any]) -> bool:
    return entry.get("priority") == "B1_CORE"


def _has_repeated_lookups(entry: dict[str, Any]) -> bool:
    return (entry.get("lookup_count") or 0) >= 2


def _has_recognition_stability(entry: dict[str, Any]) -> bool:
    return (entry.get("consecutive_correct") or 0) >= 2


def _has_manual_production_mark(entry: dict[str, Any]) -> bool:
    tags = entry.get("tags") or []
    return "practice speaking" in tags


def _appears_in_lesson(entry: dict[str, Any]) -> bool:
    lesson_ids = entry.get("lesson_ids")
    if isinstance(lesson_ids, list) and len(lesson_ids) > 0:
        return True
    return False
