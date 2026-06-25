"""Local evaluator for strict production drills (§15.4, fix #11).

Handles anchor_recall, cloze, and fast_phrase drills locally without
an LLM call. Returns evaluation_source: "local".

Normalization: lowercase, strip punctuation, strip accents for fuzzy
matching, NFC unicode normalization.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any


def _normalize(text: str) -> str:
    """Lowercase, strip leading/trailing whitespace and punctuation."""
    text = unicodedata.normalize("NFC", text.strip().lower())
    text = re.sub(r"^[^\w]+|[^\w]+$", "", text)
    return text


def _strip_accents(text: str) -> str:
    """Remove diacritics for fuzzy matching."""
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(c for c in nfkd if not unicodedata.combining(c))


def _fuzzy_match(answer: str, target: str, threshold: float = 0.85) -> float:
    """Simple character-level similarity ratio.

    Returns a score between 0.0 and 1.0.
    """
    a = _strip_accents(_normalize(answer))
    t = _strip_accents(_normalize(target))
    if not t:
        return 0.0
    if a == t:
        return 1.0

    max_len = max(len(a), len(t))
    if max_len == 0:
        return 1.0

    distance = _levenshtein(a, t)
    return 1.0 - (distance / max_len)


def _levenshtein(s1: str, s2: str) -> int:
    """Compute Levenshtein edit distance."""
    if len(s1) < len(s2):
        return _levenshtein(s2, s1)

    prev_row = list(range(len(s2) + 1))
    for i, c1 in enumerate(s1):
        curr_row = [i + 1]
        for j, c2 in enumerate(s2):
            insertions = prev_row[j + 1] + 1
            deletions = curr_row[j] + 1
            substitutions = prev_row[j] + (c1 != c2)
            curr_row.append(min(insertions, deletions, substitutions))
        prev_row = curr_row

    return prev_row[-1]


def evaluate_anchor(answer: str, target: str) -> dict[str, Any]:
    """Evaluate an anchor recall drill (strict).

    Exact match after normalization, with fuzzy fallback.
    """
    norm_answer = _normalize(answer)
    norm_target = _normalize(target)

    if norm_answer == norm_target:
        return {
            "verdict": "correct",
            "confidence": 1.0,
            "evaluation_source": "local",
        }

    score = _fuzzy_match(answer, target)
    if score >= 0.85:
        return {
            "verdict": "correct",
            "confidence": score,
            "evaluation_source": "local",
        }

    return {
        "verdict": "incorrect",
        "confidence": 1.0 - score,
        "evaluation_source": "local",
    }


def evaluate_cloze(answer: str, target_word: str) -> dict[str, Any]:
    """Evaluate a cloze drill (strict target word match)."""
    norm_answer = _normalize(answer)
    norm_target = _normalize(target_word)

    if norm_answer == norm_target:
        return {
            "verdict": "correct",
            "confidence": 1.0,
            "evaluation_source": "local",
        }

    score = _fuzzy_match(answer, target_word)
    if score >= 0.85:
        return {
            "verdict": "correct",
            "confidence": score,
            "evaluation_source": "local",
        }

    return {
        "verdict": "incorrect",
        "confidence": 1.0 - score,
        "evaluation_source": "local",
    }


def evaluate_fast_phrase(answer: str, target: str) -> dict[str, Any]:
    """Evaluate a fast phrase recall drill (strict).

    Checks if the answer matches the full target phrase.
    """
    norm_answer = _normalize(answer)
    norm_target = _normalize(target)

    if norm_answer == norm_target:
        return {
            "verdict": "correct",
            "confidence": 1.0,
            "evaluation_source": "local",
        }

    score = _fuzzy_match(answer, target)
    if score >= 0.85:
        return {
            "verdict": "correct",
            "confidence": score,
            "evaluation_source": "local",
        }

    return {
        "verdict": "incorrect",
        "confidence": 1.0 - score,
        "evaluation_source": "local",
    }
