"""
Pure SM-2 spaced repetition functions. No I/O, no Flask — fully testable.

See docs/adr/002-spaced-repetition-system.md for design decisions.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timedelta, timezone
from typing import Any

# SM-2 grade mapping: Again=1, Hard=3, Good=4, Easy=5
GRADE_MAP = {"again": 1, "hard": 3, "good": 4, "easy": 5}

MIN_EASE = 1.3
DEFAULT_EASE = 2.5
LOOKUP_EASE_PENALTY = 0.1
AGAIN_EASE_PENALTY = 0.2  # applied on review failure
EASY_BONUS = 1.3  # easy interval multiplier over good
HARD_PENALTY = 0.5  # hard interval multiplier under good


def normalize_tags(tags: list[str] | None) -> list[str]:
    """Normalize user tags for storage and comparison."""
    if not tags:
        return []
    if isinstance(tags, str):
        tags = [tags]

    normalized: list[str] = []
    seen: set[str] = set()
    for tag in tags:
        if not isinstance(tag, str):
            continue
        clean = " ".join(tag.strip().split()).lower()
        if not clean or clean in seen:
            continue
        normalized.append(clean)
        seen.add(clean)
    return normalized


def normalize_key(original_text: str, verb_analysis: dict[str, Any] | None) -> str:
    """
    Compute canonical key for deduplication.

    Single-word verbs use infinitive ("vado" -> "andare").
    Multi-word phrases use the original text even if they contain a verb,
    because phrases like "ce la faccio" and "fammi vedere" are semantically
    distinct from their root verb "fare".
    Non-verbs use lowercase NFC-normalized text.
    Only strips reflexive -si suffix (svegliarsi -> svegliare).
    """
    is_verb = (verb_analysis or {}).get("is_verb", False)
    infinitive = (verb_analysis or {}).get("infinitive", "") if is_verb else ""
    text = original_text.strip()
    is_phrase = " " in text

    if is_verb and infinitive and not is_phrase:
        # Single-word verb: normalize to infinitive
        key = infinitive.strip().lower()
        # Strip reflexive -si suffix (svegliarsi -> svegliare)
        # But NOT -sene (andarsene) or -cela (farcela) — semantically distinct
        if key.endswith("si") and not key.endswith("sene") and not key.endswith("cela"):
            base = key[:-2]
            # Ensure we get a valid infinitive ending (-are, -ere, -ire)
            if base.endswith(("ar", "er", "ir")):
                key = base + "e"
    else:
        # Multi-word phrase or non-verb: use original text
        key = text.lower()

    # Unicode NFC normalization
    key = unicodedata.normalize("NFC", key)
    # Strip leading/trailing punctuation
    key = re.sub(r"^[^\w]+|[^\w]+$", "", key)
    return key


def create_srs_entry(
    canonical_key: str,
    original_text: str,
    analysis: dict[str, Any],
    now_iso: str,
) -> dict[str, Any]:
    """Create a new SRS entry with SM-2 defaults."""
    user_note = (analysis.get("user_note") or "").strip()
    notes: list[dict[str, str]] = []
    if user_note:
        notes.append({"text": user_note, "added_at": now_iso})
    tags = normalize_tags(analysis.get("tags"))

    return {
        "canonical_key": canonical_key,
        "original_texts": [original_text],
        "translation": analysis.get("translation", ""),
        "example_sentence": analysis.get("example_sentence", ""),
        "example_translation": analysis.get("example_translation", ""),
        "cloze_word": analysis.get("cloze_word", ""),
        "verb_analysis": analysis.get("verb_analysis"),
        "tags": tags,
        "notes": notes,
        "first_seen_at": now_iso,
        "last_lookup_at": now_iso,
        "last_review_at": None,
        "lookup_count": 1,
        "review_count": 0,
        # Recognition SRS (flat fields — §1.5.2)
        "interval_days": 1.0,
        "ease_factor": DEFAULT_EASE,
        "next_review_at": now_iso,
        "consecutive_correct": 0,
        # Production fields (§1.5.2)
        "priority": None,
        "priority_score": None,
        "generation_status": "missing",
        "production_srs": {
            "status": "new",
            "interval_days": 1.0,
            "ease_factor": 2.5,
            "next_due_at": None,
            "consecutive_correct": 0,
            "first_fluent_success_at": None,
            "last_again_at": None,
            "graduation_eligible": False,
            "review_count": 0,
            "last_grade": None,
        },
    }


def track_analyze(
    entry: dict[str, Any],
    original_text: str,
    analysis: dict[str, Any],
    now_iso: str,
) -> dict[str, Any]:
    """
    Track an analyze-only lookup (no save). Very light touch:
    increments lookup_count and updates metadata, but does NOT
    penalize ease or reset interval. The user just looked it up —
    they haven't committed to "I don't know this" yet.
    """
    entry["lookup_count"] += 1
    entry["last_lookup_at"] = now_iso

    if original_text not in entry["original_texts"]:
        entry["original_texts"].append(original_text)

    if analysis.get("translation"):
        entry["translation"] = analysis["translation"]
    if analysis.get("example_sentence"):
        entry["example_sentence"] = analysis["example_sentence"]
        entry["cloze_word"] = analysis.get("cloze_word", "")
    if analysis.get("example_translation"):
        entry["example_translation"] = analysis["example_translation"]
    if analysis.get("verb_analysis"):
        entry["verb_analysis"] = analysis["verb_analysis"]
    _merge_tags(entry, analysis.get("tags"))
    _append_user_note(entry, analysis.get("user_note"), now_iso)

    return entry


def update_on_lookup(
    entry: dict[str, Any],
    original_text: str,
    analysis: dict[str, Any],
    now_iso: str,
) -> dict[str, Any]:
    """
    Update SRS entry on a repeated save (passive 'forgot' signal).

    Gentle penalty: ease -0.1, interval reset to 1, consecutive_correct = 0.
    """
    entry["lookup_count"] += 1
    entry["last_lookup_at"] = now_iso
    entry["ease_factor"] = max(MIN_EASE, entry["ease_factor"] - LOOKUP_EASE_PENALTY)
    entry["interval_days"] = 1.0
    entry["consecutive_correct"] = 0
    entry["next_review_at"] = now_iso

    # Track original text variant
    if original_text not in entry["original_texts"]:
        entry["original_texts"].append(original_text)

    # Update translation/example to latest (most accurate from LLM)
    if analysis.get("translation"):
        entry["translation"] = analysis["translation"]
    if analysis.get("example_sentence"):
        entry["example_sentence"] = analysis["example_sentence"]
        entry["cloze_word"] = analysis.get("cloze_word", "")
    if analysis.get("example_translation"):
        entry["example_translation"] = analysis["example_translation"]
    if analysis.get("verb_analysis"):
        entry["verb_analysis"] = analysis["verb_analysis"]
    _merge_tags(entry, analysis.get("tags"))
    _append_user_note(entry, analysis.get("user_note"), now_iso)

    return entry


def _merge_tags(entry: dict[str, Any], tags: list[str] | None) -> None:
    """Merge normalized tags into an entry."""
    merged = entry.setdefault("tags", [])
    existing = set(normalize_tags(merged))
    entry["tags"] = normalize_tags(merged)

    for tag in normalize_tags(tags):
        if tag in existing:
            continue
        entry["tags"].append(tag)
        existing.add(tag)


def _append_user_note(entry: dict[str, Any], user_note: str | None, now_iso: str) -> None:
    """Append a user-authored note while avoiding duplicate consecutive entries."""
    note = (user_note or "").strip()
    if not note:
        return

    notes = entry.setdefault("notes", [])
    if notes and notes[-1].get("text") == note:
        return

    notes.append({"text": note, "added_at": now_iso})


def update_on_review(entry: dict[str, Any], grade: str, now_iso: str) -> dict[str, Any]:
    """
    Apply SM-2 algorithm after an explicit review.

    Grades: again (q=1), hard (q=3), good (q=4), easy (q=5).
    """
    if grade not in GRADE_MAP:
        raise ValueError(f"Invalid grade '{grade}'. Must be one of: {list(GRADE_MAP)}")
    q = GRADE_MAP[grade]

    entry["review_count"] += 1
    entry["last_review_at"] = now_iso

    if q < 2:
        # Again: reset interval, reset streak, penalize ease
        entry["interval_days"] = 1.0
        entry["consecutive_correct"] = 0
        entry["ease_factor"] = max(MIN_EASE, entry["ease_factor"] - AGAIN_EASE_PENALTY)
    else:
        # Hard/Good/Easy: advance — compute good path first, then apply grade multiplier
        entry["consecutive_correct"] += 1
        cc = entry["consecutive_correct"]
        if cc == 1:
            good_interval = 1.0
        elif cc == 2:
            good_interval = 3.0
        else:
            good_interval = entry["interval_days"] * entry["ease_factor"]

        if grade == "hard":
            entry["interval_days"] = max(1.0, round(good_interval * HARD_PENALTY * 10) / 10)
        elif grade == "easy":
            entry["interval_days"] = round(good_interval * EASY_BONUS * 10) / 10
        else:
            entry["interval_days"] = good_interval

    # Ease factor update (only for grades >= 2; "again" skips to avoid double punishment)
    # EF' = EF + (0.1 - (5-q) * (0.08 + (5-q) * 0.02))
    if q >= 2:
        entry["ease_factor"] += 0.1 - (5 - q) * (0.08 + (5 - q) * 0.02)
        entry["ease_factor"] = max(MIN_EASE, entry["ease_factor"])

    # Schedule next review
    _schedule_next_review(entry, now_iso)

    return entry


def _schedule_next_review(entry: dict[str, Any], now_iso: str) -> None:
    """Set next_review_at based on current interval_days."""
    try:
        now = datetime.fromisoformat(now_iso.replace("Z", "+00:00"))
    except ValueError:
        now = datetime.now(timezone.utc)

    delta = timedelta(days=entry["interval_days"])
    entry["next_review_at"] = (now + delta).isoformat()
