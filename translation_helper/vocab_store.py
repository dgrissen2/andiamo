"""
Persistence layer for srs_vocab.json.

Handles file I/O, file locking (fcntl.flock), and atomic writes.
Does NOT contain SRS algorithm logic (that's in srs.py) or HTTP logic (server.py).

Locking: All mutation functions accept a `lock_path` parameter. When called from
server.py under vocab_file_lock(), pass the same VOCAB_LOCK_FILE to use a single
unified lock for both legacy and SRS files. This prevents nested locks and deadlocks.
"""

from __future__ import annotations

import datetime
import fcntl
import json
import logging
import math
import os
from collections.abc import Generator
from contextlib import contextmanager
from typing import Any

import b1_classifier
import srs

logger = logging.getLogger(__name__)


# Default lock path (used by standalone calls like migration)
_DEFAULT_LOCK_SUFFIX = ".lock"

# --- Canonical enums (§1.5.2) ---

PRODUCTION_STATUS_VALUES = frozenset({"new", "weak", "good", "fast", "mastered", "deferred"})
PRIORITY_VALUES = frozenset({"A2", "B1_CORE", "B1_PLUS", "B1_NA"})
B1_PRIORITY_VALUES = frozenset({"B1_CORE", "B1_PLUS", "B1_NA"})
DIFFICULTY_VALUES = frozenset({"easy", "medium", "hard"})
GENERATION_STATUS_VALUES = frozenset({"missing", "pending", "complete", "failed"})
EVALUATION_SOURCE_VALUES = frozenset({"pending", "local", "self_grade", "llm"})
VOICE_GRADE_VALUES = frozenset({"fast", "good", "slow", "again"})
TEXT_GRADE_VALUES = frozenset({"correct", "needs_work", "again"})

_DEFAULT_PRODUCTION_SRS: dict[str, Any] = {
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
}

_SNAPSHOT_TEXT_FIELDS = {
    "translation",
    "example_sentence",
    "example_translation",
    "cloze_word",
    "first_seen_at",
    "last_lookup_at",
    "last_review_at",
    "next_review_at",
    "priority",
    "generation_status",
    "b1_category",
    "b1_subcategory",
    "b1_difficulty_tag",
    "b1_priority_reason",
    "b1_priority_source",
    "b1_priority_reviewed_at",
    "b1_second_pass_status",
    "b1_second_pass_error",
}

_SNAPSHOT_BOOLEAN_FIELDS = {
    "b1_exam_priority",
}

_SNAPSHOT_NUMERIC_FIELDS = {
    "lookup_count",
    "review_count",
    "interval_days",
    "ease_factor",
    "consecutive_correct",
    "priority_score",
    "b1_exam_frequency",
    "b1_priority_confidence",
}

_SNAPSHOT_INTEGER_FIELDS = {
    "lookup_count",
    "review_count",
    "consecutive_correct",
    "b1_exam_frequency",
}

_SNAPSHOT_STRUCTURED_FIELDS = {
    "original_texts",
    "tags",
    "notes",
    "verb_analysis",
    "production_srs",
    "b1_metadata",
}

_B1_METADATA_FIELDS = {
    "priority",
    "b1_exam_priority",
    "b1_category",
    "b1_subcategory",
    "b1_difficulty_tag",
    "b1_exam_frequency",
    "b1_priority_reason",
    "b1_priority_confidence",
    "b1_priority_source",
    "b1_priority_reviewed_at",
}


def sanitize_srs_snapshot(snapshot: dict[str, Any]) -> dict[str, Any]:
    """Keep only SRS snapshot fields that the missing-only importer understands."""
    allowed = (
        _SNAPSHOT_TEXT_FIELDS
        | _SNAPSHOT_BOOLEAN_FIELDS
        | _SNAPSHOT_NUMERIC_FIELDS
        | _SNAPSHOT_STRUCTURED_FIELDS
    )
    clean = {key: snapshot[key] for key in allowed if key in snapshot}
    production_srs = clean.get("production_srs")
    if isinstance(production_srs, dict):
        clean["production_srs"] = {
            key: production_srs[key] for key in _DEFAULT_PRODUCTION_SRS if key in production_srs
        }
    b1_metadata = clean.get("b1_metadata")
    if isinstance(b1_metadata, dict):
        clean["b1_metadata"] = {
            key: b1_metadata[key] for key in _B1_METADATA_FIELDS if key in b1_metadata
        }
    return clean


def _ensure_production_fields(entry: dict[str, Any]) -> dict[str, Any]:
    """Add safe defaults for production fields on legacy entries.

    Mutates and returns `entry` for convenience. Handles the
    `production_priority` → `priority_score` migration (§1.5.2).
    """
    if "production_srs" not in entry:
        entry["production_srs"] = dict(_DEFAULT_PRODUCTION_SRS)
    else:
        for k, v in _DEFAULT_PRODUCTION_SRS.items():
            entry["production_srs"].setdefault(k, v)

    entry.setdefault("priority", None)
    entry.setdefault("generation_status", "missing")

    if "production_priority" in entry:
        entry.setdefault("priority_score", entry.pop("production_priority"))
    else:
        entry.setdefault("priority_score", None)

    b1_classifier.ensure_entry_classified(entry)

    return entry


def apply_srs_snapshot_to_new_entry(
    entry: dict[str, Any],
    snapshot: dict[str, Any] | None,
) -> dict[str, Any]:
    """Preserve local SRS state when importing a missing word through /save.

    Only used for authenticated missing-only sync creates. Existing entries are
    never merged with snapshots because Fly remains authoritative for duplicates.
    """
    if not isinstance(snapshot, dict):
        return entry

    for field in _SNAPSHOT_TEXT_FIELDS:
        if field in snapshot and (isinstance(snapshot[field], str) or snapshot[field] is None):
            entry[field] = snapshot[field]

    for field in _SNAPSHOT_BOOLEAN_FIELDS:
        if field in snapshot and isinstance(snapshot[field], bool):
            entry[field] = snapshot[field]

    for field in _SNAPSHOT_NUMERIC_FIELDS:
        if field not in snapshot:
            continue
        value = snapshot.get(field)
        if value is None:
            continue
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            continue
        if not math.isfinite(value):
            continue
        if field in _SNAPSHOT_INTEGER_FIELDS and not isinstance(value, int):
            continue
        if value < 0:
            continue
        if field == "ease_factor" and value <= 0:
            continue
        if field == "b1_priority_confidence" and value > 1:
            continue
        entry[field] = value

    original_texts = snapshot.get("original_texts")
    if isinstance(original_texts, list):
        clean_texts = [text for text in original_texts if isinstance(text, str) and text.strip()]
        if clean_texts:
            current_texts = (
                entry.get("original_texts")
                if isinstance(entry.get("original_texts"), list)
                else []
            )
            entry["original_texts"] = list(dict.fromkeys([*current_texts, *clean_texts]))

    tags = snapshot.get("tags")
    if isinstance(tags, list):
        entry["tags"] = srs.normalize_tags(tags)

    notes = snapshot.get("notes")
    if isinstance(notes, list):
        clean_notes = []
        for note in notes:
            if not isinstance(note, dict):
                continue
            text = str(note.get("text") or "").strip()
            added_at = str(note.get("added_at") or "").strip()
            if text:
                clean_notes.append({"text": text, "added_at": added_at})
        entry["notes"] = clean_notes

    if "verb_analysis" in snapshot:
        verb_analysis = snapshot.get("verb_analysis")
        if isinstance(verb_analysis, dict):
            entry["verb_analysis"] = dict(verb_analysis)
        elif verb_analysis is None:
            entry["verb_analysis"] = None

    production_srs = snapshot.get("production_srs")
    if isinstance(production_srs, dict):
        clean_production_srs: dict[str, Any] = dict(_DEFAULT_PRODUCTION_SRS)
        current_production_srs = entry.get("production_srs")
        if isinstance(current_production_srs, dict):
            clean_production_srs.update(current_production_srs)
        for key in _DEFAULT_PRODUCTION_SRS:
            if key not in production_srs:
                continue
            value = production_srs[key]
            if key == "status" and value not in PRODUCTION_STATUS_VALUES:
                continue
            if (
                key in {"interval_days", "ease_factor"}
                and (
                    not isinstance(value, (int, float))
                    or isinstance(value, bool)
                    or not math.isfinite(value)
                    or value < 0
                    or (key == "ease_factor" and value <= 0)
                )
            ):
                continue
            if (
                key in {"consecutive_correct", "review_count"}
                and (not isinstance(value, int) or isinstance(value, bool) or value < 0)
            ):
                continue
            clean_production_srs[key] = value
        entry["production_srs"] = clean_production_srs

    metadata = snapshot.get("b1_metadata")
    if isinstance(metadata, dict) and metadata:
        b1_classifier.apply_metadata_to_entry(entry, metadata)
    else:
        b1_classifier.ensure_entry_classified(entry)

    return _ensure_production_fields(entry)


def update_recognition_fields(
    srs_path: str,
    canonical_key: str,
    updates: dict[str, Any],
    lock_path: str | None = None,
) -> bool:
    """Atomically update flat recognition SRS fields (G.1).

    Allowed keys: interval_days, consecutive_correct, next_review_at, ease_factor.
    Other keys are silently ignored. Returns True on success, False if key missing.
    """
    allowed = {"interval_days", "consecutive_correct", "next_review_at", "ease_factor"}
    safe_updates = {k: v for k, v in updates.items() if k in allowed and v is not None}
    if not safe_updates:
        return False
    lp = lock_path or (srs_path + _DEFAULT_LOCK_SUFFIX)
    with _file_lock(lp):
        store = _read_srs_file(srs_path)
        entry = store.get(canonical_key)
        if entry is None:
            return False
        entry.update(safe_updates)
        store[canonical_key] = entry
        _write_srs_file(srs_path, store)
    return True


def maybe_extend_recognition_on_production_success(
    entry: dict[str, Any],
    production_grade: str,
    now_iso: str,
) -> dict[str, Any]:
    """§15.9 hook (G.1): extend recognition SRS on production success.

    Trigger predicate (closes Codex v1.1 #12 — uses real flat field names):
        entry["consecutive_correct"] >= 2
        AND entry["production_srs"]["status"] in ("good", "fast", "mastered")
        AND production_grade in ("good", "fast", "correct")

    On trigger: bump entry["consecutive_correct"] += 1 and extend
    entry["interval_days"] *= 1.3 (capped at 365). Sets next_review_at by
    leaving it for downstream srs.update_on_review or recomputing here.

    Returns the (mutated) entry. No-op + return entry on any miss.
    """
    if production_grade not in ("good", "fast", "correct"):
        return entry

    rec_consecutive = int(entry.get("consecutive_correct", 0) or 0)
    if rec_consecutive < 2:
        return entry

    ps = entry.get("production_srs") or {}
    ps_status = ps.get("status")
    if ps_status not in ("good", "fast", "mastered"):
        return entry

    # Trigger fires.
    entry["consecutive_correct"] = rec_consecutive + 1
    current_interval = float(entry.get("interval_days", 1.0) or 1.0)
    new_interval = min(365.0, current_interval * 1.3)
    entry["interval_days"] = new_interval
    # Recompute next_review_at = now + interval_days (caller may overwrite).
    try:
        from datetime import datetime, timedelta

        now_dt = datetime.fromisoformat(now_iso.replace("Z", "+00:00"))
        next_dt = now_dt + timedelta(days=new_interval)
        entry["next_review_at"] = next_dt.isoformat()
    except (ValueError, TypeError):
        pass
    return entry


@contextmanager
def _file_lock(lock_path: str) -> Generator[None, None, None]:
    """Exclusive file lock for read-modify-write operations."""
    fd = open(lock_path, "w")
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        fd.close()


def _read_srs_file(srs_path: str) -> dict[str, Any]:
    """Read srs_vocab.json. Returns {} if missing or corrupt.

    Applies _ensure_production_fields to every entry so callers
    can rely on production_srs.* existing with safe defaults.
    """
    if not os.path.exists(srs_path):
        return {}
    try:
        with open(srs_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return {}
        for entry in data.values():
            if isinstance(entry, dict):
                _ensure_production_fields(entry)
        return data
    except (json.JSONDecodeError, OSError) as e:
        logger.warning("Failed to read SRS file %s: %s", srs_path, e)
        return {}


def _write_srs_file(srs_path: str, data: dict[str, Any]) -> None:
    """Atomic write: tmp file + os.replace."""
    tmp_path = srs_path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp_path, srs_path)


def track_word(
    srs_path: str,
    original_text: str,
    analysis: dict[str, Any],
    lock_path: str | None = None,
) -> dict[str, Any] | None:
    """
    Track an analyze-only lookup for an existing SRS entry.

    Only updates words that were previously saved — does NOT create new entries.
    This avoids phantom entries from casual browsing and prevents double-counting
    when the user subsequently saves (analyze increments count, then save would too).

    Returns the updated entry, or None if the word isn't in SRS yet.
    """
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    key = srs.normalize_key(original_text, analysis.get("verb_analysis"))

    if not key:
        return None

    lp = lock_path or (srs_path + _DEFAULT_LOCK_SUFFIX)

    with _file_lock(lp):
        store = _read_srs_file(srs_path)
        if key not in store:
            return None
        entry = srs.track_analyze(store[key], original_text, analysis, now_iso)
        store[key] = entry
        _write_srs_file(srs_path, store)
        return entry


def upsert_word(
    srs_path: str,
    original_text: str,
    analysis: dict[str, Any],
    already_locked: bool = False,
    srs_snapshot: dict[str, Any] | None = None,
    missing_only: bool = False,
) -> dict[str, Any]:
    """
    Create or update an SRS entry for the given word.

    Returns the upserted entry (with srs metadata for the API response).
    Pass already_locked=True when calling from within vocab_file_lock() scope.
    When missing_only=True, existing entries are returned with
    `_upsert_status == "skipped"` and are not mutated; created entries return
    `_upsert_status == "created"`.
    """
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    key = srs.normalize_key(original_text, analysis.get("verb_analysis"))

    if not key:
        return {}

    def _do_upsert() -> dict[str, Any]:
        store = _read_srs_file(srs_path)
        if key in store:
            if missing_only:
                existing = _ensure_production_fields(dict(store[key]))
                existing["_upsert_status"] = "skipped"
                return existing
            entry = srs.update_on_lookup(store[key], original_text, analysis, now_iso)
            upsert_status = "updated"
            metadata = analysis.get("b1_metadata")
            if (
                isinstance(metadata, dict)
                and metadata.get("b1_priority_source") == b1_classifier.MANUAL_PRIORITY_SOURCE
            ):
                # Only explicit manual overrides replace existing B1 labels.
                b1_classifier.apply_metadata_to_entry(entry, metadata)
        else:
            entry = srs.create_srs_entry(key, original_text, analysis, now_iso)
            upsert_status = "created"
            metadata = analysis.get("b1_metadata")
            if isinstance(metadata, dict):
                b1_classifier.apply_metadata_to_entry(entry, metadata)
            if missing_only:
                entry = apply_srs_snapshot_to_new_entry(entry, srs_snapshot)
        b1_classifier.ensure_entry_classified(entry)
        store[key] = entry
        _write_srs_file(srs_path, store)
        result = dict(entry)
        result["_upsert_status"] = upsert_status
        return result

    if already_locked:
        return _do_upsert()

    with _file_lock(srs_path + _DEFAULT_LOCK_SUFFIX):
        return _do_upsert()


def record_review(
    srs_path: str,
    canonical_key: str,
    grade: str,
    lock_path: str | None = None,
) -> dict[str, Any] | None:
    """
    Record a review grade for a word. Returns updated entry or None if not found.

    Uses lock_path for locking (defaults to srs_path + ".lock").
    Pass the same VOCAB_LOCK_FILE used by server.py to share a single lock.
    """
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    lp = lock_path or (srs_path + _DEFAULT_LOCK_SUFFIX)

    with _file_lock(lp):
        store = _read_srs_file(srs_path)

        if canonical_key not in store:
            return None

        entry = srs.update_on_review(store[canonical_key], grade, now_iso)
        store[canonical_key] = entry
        _write_srs_file(srs_path, store)

    return entry


def patch_vocab(
    srs_path: str,
    canonical_key: str,
    updates: dict[str, Any],
    lock_path: str | None = None,
) -> tuple[dict[str, Any] | None, str | None]:
    """
    Patch an SRS entry's translation and/or canonical_key.

    Returns (updated_entry, None) on success.
    Returns (None, "not_found") if the key doesn't exist.
    Returns (None, "conflict") if new_canonical_key already exists.
    """
    new_key = updates.get("new_canonical_key", "").strip()
    new_translation = updates.get("translation", "").strip()
    has_user_note = "user_note" in updates
    user_note = str(updates.get("user_note") or "").strip()
    lp = lock_path or (srs_path + _DEFAULT_LOCK_SUFFIX)

    with _file_lock(lp):
        store = _read_srs_file(srs_path)

        if canonical_key not in store:
            return None, "not_found"

        if new_key and new_key != canonical_key and new_key in store:
            return None, "conflict"

        entry = store[canonical_key]

        if new_translation:
            entry["translation"] = new_translation
        if has_user_note:
            if user_note:
                entry["notes"] = [
                    {
                        "text": user_note,
                        "added_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                    }
                ]
            else:
                entry["notes"] = []

        if new_key and new_key != canonical_key:
            entry["canonical_key"] = new_key
            entry["original_texts"] = _replace_original_text(
                entry.get("original_texts") or [], canonical_key, new_key
            )
            verb_analysis = entry.get("verb_analysis")
            if isinstance(verb_analysis, dict) and verb_analysis.get("infinitive") == canonical_key:
                verb_analysis["infinitive"] = new_key
            store[new_key] = entry
            del store[canonical_key]
        else:
            store[canonical_key] = entry

        _write_srs_file(srs_path, store)
        return entry, None


def _replace_original_text(values: list[Any], old: str, new: str) -> list[str]:
    """Replace an old saved surface form while preserving order and uniqueness."""
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        text = str(value or "").strip()
        if not text:
            continue
        replacement = new if text == old else text
        if replacement not in seen:
            result.append(replacement)
            seen.add(replacement)
    if new and new not in seen:
        result.insert(0, new)
    return result


def apply_b1_metadata(
    srs_path: str,
    classifications: list[dict[str, Any]],
    lock_path: str | None = None,
) -> dict[str, Any]:
    """Merge approved B1 exam metadata into existing SRS entries.

    The batch console intentionally sends already-reviewed classifications.
    This function only writes metadata for existing words and does not alter
    review scheduling, tags, notes, lookup counts, or examples.
    """
    lp = lock_path or (srs_path + _DEFAULT_LOCK_SUFFIX)
    allowed_fields = {
        "priority",
        "b1_exam_priority",
        "b1_category",
        "b1_subcategory",
        "b1_difficulty_tag",
        "b1_exam_frequency",
        "b1_priority_reason",
        "b1_priority_confidence",
        "b1_priority_source",
        "b1_priority_reviewed_at",
    }
    applied: list[str] = []
    skipped: list[dict[str, str]] = []

    with _file_lock(lp):
        store = _read_srs_file(srs_path)

        for item in classifications:
            canonical_key = (item.get("canonical_key") or "").strip()
            metadata = item.get("b1_metadata") or item

            if not canonical_key or canonical_key not in store:
                skipped.append({"canonical_key": canonical_key, "reason": "not_found"})
                continue
            clean_metadata = {key: metadata[key] for key in allowed_fields if key in metadata}
            if not clean_metadata:
                skipped.append({"canonical_key": canonical_key, "reason": "empty_metadata"})
                continue

            entry = store[canonical_key]
            b1_classifier.apply_metadata_to_entry(entry, clean_metadata)
            store[canonical_key] = entry
            applied.append(canonical_key)

        if applied:
            _write_srs_file(srs_path, store)

    return {"applied": applied, "skipped": skipped}


def get_due_reviews(
    srs_path: str,
    limit: int = 20,
    force_new_tags: list[str] | None = None,
    b1_priorities: list[str] | None = None,
    min_new: int = 0,
) -> list[dict[str, Any]]:
    """Get review words, optionally prioritizing selected tags.

    When ``force_new_tags`` is provided, tagged never-reviewed words and tagged
    due words are prioritized. Other due words remain eligible as fallback.
    ``min_new`` reserves slots for never-reviewed due words when available.
    Reviewed tagged words that are not yet due remain excluded.
    """
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    store = _read_srs_file(srs_path)
    priority_filter = normalize_b1_priority_filter(b1_priorities)
    min_new = max(0, min(int(min_new or 0), limit))

    def sort_key(entry: dict[str, Any]) -> tuple[str, str]:
        return entry.get("next_review_at", ""), entry.get("canonical_key", "")

    def is_new(entry: dict[str, Any]) -> bool:
        try:
            return int(entry.get("review_count", 0) or 0) == 0
        except (TypeError, ValueError):
            return False

    def mix_with_new_floor(
        primary_new: list[dict[str, Any]],
        primary_review: list[dict[str, Any]],
        fallback_new: list[dict[str, Any]] | None = None,
        fallback_review: list[dict[str, Any]] | None = None,
        prioritize_primary_new: bool = True,
    ) -> list[dict[str, Any]]:
        fallback_new = fallback_new or []
        fallback_review = fallback_review or []
        selected: list[dict[str, Any]] = []
        selected_keys: set[str] = set()
        available_new = len(primary_new) + len(fallback_new)
        target_new = min(min_new, available_new, limit)

        def add_from(bucket: list[dict[str, Any]], max_count: int | None = None) -> None:
            slots = limit - len(selected)
            if slots <= 0:
                return
            if max_count is not None:
                slots = min(slots, max_count)
            if slots <= 0:
                return
            for candidate in bucket:
                key = candidate.get("canonical_key")
                if not key or key in selected_keys:
                    continue
                selected.append(candidate)
                selected_keys.add(key)
                slots -= 1
                if slots <= 0:
                    return

        add_from(primary_new, None if prioritize_primary_new else target_new)
        current_new = sum(1 for entry in selected if is_new(entry))
        if current_new < target_new:
            add_from(fallback_new, target_new - current_new)
        add_from(primary_review)
        add_from(fallback_review)
        add_from(primary_new)
        add_from(fallback_new)
        return selected[:limit]

    if not force_new_tags:
        if min_new <= 0:
            due = [
                entry
                for entry in store.values()
                if matches_b1_priority_filter(entry, priority_filter)
                and entry.get("next_review_at", "") <= now_iso
            ]
            due.sort(key=sort_key)
            return due[:limit]

        due_new: list[dict[str, Any]] = []
        due_review: list[dict[str, Any]] = []
        for entry in store.values():
            if not (
                matches_b1_priority_filter(entry, priority_filter)
                and entry.get("next_review_at", "") <= now_iso
            ):
                continue
            if is_new(entry):
                due_new.append(entry)
            else:
                due_review.append(entry)
        due_new.sort(key=sort_key)
        due_review.sort(key=sort_key)
        return mix_with_new_floor(due_new, due_review, prioritize_primary_new=False)

    tag_set = {tag.lower() for tag in force_new_tags}
    tagged_new: list[dict[str, Any]] = []
    tagged_due: list[dict[str, Any]] = []
    fallback_new: list[dict[str, Any]] = []
    fallback_due: list[dict[str, Any]] = []
    seen_keys: set[str] = set()

    for entry in store.values():
        if not matches_b1_priority_filter(entry, priority_filter):
            continue
        key = entry.get("canonical_key")
        if not key or key in seen_keys:
            continue

        is_due = entry.get("next_review_at", "") <= now_iso
        entry_tags = {tag.lower() for tag in entry.get("tags", [])}
        has_selected_tag = bool(entry_tags & tag_set)

        if has_selected_tag and is_new(entry):
            tagged_new.append(entry)
            seen_keys.add(key)
            continue

        if has_selected_tag and is_due:
            tagged_due.append(entry)
            seen_keys.add(key)
            continue

        if is_due and is_new(entry):
            fallback_new.append(entry)
            continue

        if is_due:
            fallback_due.append(entry)

    tagged_new.sort(key=sort_key)
    tagged_due.sort(key=sort_key)
    fallback_new.sort(key=sort_key)
    fallback_due.sort(key=sort_key)
    if min_new <= 0:
        fallback_all = fallback_new + fallback_due
        fallback_all.sort(key=sort_key)
        return (tagged_new + tagged_due + fallback_all)[:limit]
    return mix_with_new_floor(tagged_new, tagged_due, fallback_new, fallback_due)


def normalize_b1_priority_filter(priorities: list[str] | None) -> set[str] | None:
    """Return a validated B1 priority allow-list, or None when filtering is off."""
    if not priorities:
        return None
    normalized: set[str] = set()
    invalid: list[str] = []
    for priority in priorities:
        value = str(priority).strip().upper()
        if value in B1_PRIORITY_VALUES:
            normalized.add(value)
        elif value:
            invalid.append(str(priority))
    if invalid:
        allowed = ", ".join(sorted(B1_PRIORITY_VALUES))
        raise ValueError(f"b1_priorities must contain only {allowed}; invalid: {invalid}")
    return normalized


def entry_b1_priority(entry: dict[str, Any]) -> str | None:
    """Return the effective B1 priority, preferring the top-level override."""
    metadata = entry.get("b1_metadata")
    metadata_priority = metadata.get("priority") if isinstance(metadata, dict) else None
    metadata_difficulty = metadata.get("b1_difficulty_tag") if isinstance(metadata, dict) else None
    for priority in (
        entry.get("priority"),
        metadata_priority,
        entry.get("b1_difficulty_tag"),
        metadata_difficulty,
    ):
        normalized = str(priority or "").strip().upper()
        if normalized in B1_PRIORITY_VALUES:
            return normalized
    return None


def matches_b1_priority_filter(
    entry: dict[str, Any],
    priority_filter: set[str] | None,
) -> bool:
    if priority_filter is None:
        return True
    return entry_b1_priority(entry) in priority_filter


def get_stats(srs_path: str, b1_priorities: list[str] | None = None) -> dict[str, int]:
    """Return summary statistics for the SRS store."""
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    store = _read_srs_file(srs_path)
    priority_filter = normalize_b1_priority_filter(b1_priorities)
    entries = [
        entry for entry in store.values() if matches_b1_priority_filter(entry, priority_filter)
    ]

    total = len(entries)
    due_now = sum(1 for e in entries if e.get("next_review_at", "") <= now_iso)
    never_reviewed = sum(1 for e in entries if e.get("review_count", 0) == 0)
    return {"total_words": total, "due_now": due_now, "never_reviewed": never_reviewed}


def list_words(
    srs_path: str,
    category: str = "all",
    b1_priorities: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Return word summaries filtered by category: 'new', 'due', or 'all'."""
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    store = _read_srs_file(srs_path)
    priority_filter = normalize_b1_priority_filter(b1_priorities)

    words: list[dict[str, Any]] = []
    for entry in store.values():
        if not matches_b1_priority_filter(entry, priority_filter):
            continue
        if category == "new" and entry.get("review_count", 0) != 0:
            continue
        if category == "due" and entry.get("next_review_at", "") > now_iso:
            continue
        words.append(
            {
                "canonical_key": entry.get("canonical_key", ""),
                "translation": entry.get("translation", ""),
                "example_sentence": entry.get("example_sentence", ""),
                "example_translation": entry.get("example_translation", ""),
                "cloze_word": entry.get("cloze_word", ""),
                "tags": entry.get("tags", []),
                "b1_metadata": entry.get("b1_metadata", {}),
                "lookup_count": entry.get("lookup_count", 0),
                "review_count": entry.get("review_count", 0),
                "ease_factor": entry.get("ease_factor", 2.5),
                "interval_days": entry.get("interval_days", 1),
                "next_review_at": entry.get("next_review_at", ""),
                "first_seen_at": entry.get("first_seen_at", ""),
            }
        )
    # Sort by recency: new/all by first_seen_at desc, due by next_review_at asc (most overdue first)
    if category == "due":
        words.sort(key=lambda w: w.get("next_review_at", ""))
    else:
        words.sort(key=lambda w: w.get("first_seen_at", ""), reverse=True)
    return words


def list_tags(srs_path: str) -> list[str]:
    """Return known tags sorted by frequency, then alphabetically."""
    store = _read_srs_file(srs_path)
    counts: dict[str, int] = {}

    for entry in store.values():
        for tag in srs.normalize_tags(entry.get("tags")):
            counts[tag] = counts.get(tag, 0) + 1

    return sorted(counts, key=lambda tag: (-counts[tag], tag))


def list_legacy_tags(legacy_path: str) -> list[str]:
    """Return tags from the legacy saved_vocab.json capture log."""
    if not os.path.exists(legacy_path):
        return []

    try:
        with open(legacy_path, "r", encoding="utf-8") as f:
            legacy_data = json.load(f)
    except (json.JSONDecodeError, OSError):
        return []

    if not isinstance(legacy_data, list):
        return []

    counts: dict[str, int] = {}
    for entry in legacy_data:
        if not isinstance(entry, dict):
            continue
        data = entry.get("data", {})
        if not isinstance(data, dict):
            continue
        for tag in srs.normalize_tags(data.get("tags")):
            counts[tag] = counts.get(tag, 0) + 1

    return sorted(counts, key=lambda tag: (-counts[tag], tag))


def merge_tag_lists(*tag_lists: list[str]) -> list[str]:
    """Merge already-ranked tag lists while preserving first occurrence."""
    merged: list[str] = []
    seen: set[str] = set()
    for tags in tag_lists:
        for tag in srs.normalize_tags(tags):
            if tag in seen:
                continue
            merged.append(tag)
            seen.add(tag)
    return merged


def delete_srs_entries(
    srs_path: str,
    entries_to_delete: list[dict[str, Any]],
    remaining_entries: list[dict[str, Any]],
    already_locked: bool = False,
) -> int:
    """
    Sync SRS store after legacy entries are deleted.

    For each canonical_key derived from deleted entries, remove from SRS only if
    NO remaining legacy entries map to the same key.
    Pass already_locked=True when calling from within vocab_file_lock() scope.
    """
    if not entries_to_delete:
        return 0

    # Compute canonical keys for deleted entries
    deleted_keys: set[str] = set()
    for entry in entries_to_delete:
        word_data = entry.get("data", {})
        original_text = word_data.get("original_text", "")
        if not original_text:
            continue
        key = srs.normalize_key(original_text, word_data.get("verb_analysis"))
        if key:
            deleted_keys.add(key)

    if not deleted_keys:
        return 0

    # Compute canonical keys for remaining entries
    remaining_keys: set[str] = set()
    for entry in remaining_entries:
        word_data = entry.get("data", {})
        original_text = word_data.get("original_text", "")
        if not original_text:
            continue
        key = srs.normalize_key(original_text, word_data.get("verb_analysis"))
        if key:
            remaining_keys.add(key)

    # Only remove keys that have NO remaining legacy entries
    keys_to_remove = deleted_keys - remaining_keys

    if not keys_to_remove:
        return 0

    def _do_delete() -> int:
        store = _read_srs_file(srs_path)
        removed = 0
        for key in keys_to_remove:
            if key in store:
                del store[key]
                removed += 1
        if removed:
            _write_srs_file(srs_path, store)
        return removed

    if already_locked:
        return _do_delete()

    with _file_lock(srs_path + _DEFAULT_LOCK_SUFFIX):
        return _do_delete()


def migrate_from_legacy(legacy_path: str, srs_path: str) -> int:
    """
    One-time idempotent migration from saved_vocab.json to srs_vocab.json.

    Returns count of entries migrated, or 0 if already migrated.
    """
    # Fast-path: skip if SRS file already exists and is non-empty
    try:
        if os.path.exists(srs_path) and os.path.getsize(srs_path) > 2:
            return 0
    except OSError:
        pass  # Fall through to locked check

    if not os.path.exists(legacy_path):
        return 0

    with _file_lock(srs_path + _DEFAULT_LOCK_SUFFIX):
        # Re-check inside lock (another worker may have migrated)
        if os.path.exists(srs_path) and os.path.getsize(srs_path) > 2:
            return 0

        try:
            with open(legacy_path, "r", encoding="utf-8") as f:
                legacy_data = json.load(f)
        except (json.JSONDecodeError, OSError) as e:
            logger.error("Failed to read legacy vocab for migration: %s", e)
            return 0

        if not isinstance(legacy_data, list):
            return 0

        # Sort by timestamp (oldest first) so we keep earliest first_seen_at
        legacy_data.sort(key=lambda e: e.get("timestamp", ""))

        store: dict[str, Any] = {}
        count = 0

        for entry in legacy_data:
            word_data = entry.get("data", {})
            original_text = word_data.get("original_text", "")
            if not original_text:
                logger.warning(
                    "Skipping legacy entry without original_text: %s",
                    entry.get("timestamp", "unknown"),
                )
                continue

            verb_analysis = word_data.get("verb_analysis")
            key = srs.normalize_key(original_text, verb_analysis)
            if not key:
                continue

            timestamp = entry.get("timestamp", "")

            if key in store:
                existing = store[key]
                existing["lookup_count"] += 1
                if original_text not in existing["original_texts"]:
                    existing["original_texts"].append(original_text)
                # Keep earliest first_seen_at, latest last_lookup_at
                if timestamp > existing.get("last_lookup_at", ""):
                    existing["last_lookup_at"] = timestamp
                    # Update to latest translation/example
                    if word_data.get("translation"):
                        existing["translation"] = word_data["translation"]
                    if word_data.get("example_sentence"):
                        existing["example_sentence"] = word_data["example_sentence"]
                        existing["cloze_word"] = word_data.get("cloze_word", "")
                    if word_data.get("example_translation"):
                        existing["example_translation"] = word_data["example_translation"]
                    if verb_analysis:
                        existing["verb_analysis"] = verb_analysis
                srs._merge_tags(existing, word_data.get("tags"))
                srs._append_user_note(existing, word_data.get("user_note"), timestamp)
            else:
                store[key] = srs.create_srs_entry(key, original_text, word_data, timestamp)
                count += 1

        _write_srs_file(srs_path, store)
        logger.info("Migrated %d unique entries from legacy vocab", count)

    return count
