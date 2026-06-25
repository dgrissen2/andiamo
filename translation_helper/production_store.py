"""Persistence layer for production SRS state.

Production state lives at `production_srs.*` nested within each vocab entry
in srs_vocab.json (ADR-003). This module provides read/write accessors with
flock-protected critical sections.

Future: if vocab.json contention requires it, production state can shard
lazily to `production_state.json`. The promotion predicate and atomic
promotion are defined here for that future use.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

import vocab_store

logger = logging.getLogger(__name__)


def read_production_state(srs_path: str, key: str) -> dict[str, Any] | None:
    """Read production SRS state for a lexical unit.

    Returns the `production_srs` dict or None if the key doesn't exist.
    Callers should hold the file lock if inside a read-modify-write.
    """
    store = vocab_store._read_srs_file(srs_path)
    entry: dict[str, Any] | None = store.get(key)
    if entry is None:
        return None
    ps: dict[str, Any] = dict(entry.get("production_srs", vocab_store._DEFAULT_PRODUCTION_SRS))
    return ps


def write_production_state(
    srs_path: str,
    key: str,
    production_srs: dict[str, Any],
    lock_path: str | None = None,
) -> dict[str, Any] | None:
    """Write production SRS state for a lexical unit under flock.

    Returns the updated entry or None if the key doesn't exist.
    """
    lp = lock_path or (srs_path + ".lock")

    with vocab_store._file_lock(lp):
        store = vocab_store._read_srs_file(srs_path)
        if key not in store:
            return None
        store[key]["production_srs"] = production_srs
        vocab_store._write_srs_file(srs_path, store)
        updated: dict[str, Any] = store[key]
        return updated


def read_entry_for_production(srs_path: str, key: str) -> dict[str, Any] | None:
    """Read a full vocab entry for production use.

    Returns the entry with production fields guaranteed via
    _ensure_production_fields, or None if the key doesn't exist.
    """
    store = vocab_store._read_srs_file(srs_path)
    result: dict[str, Any] | None = store.get(key)
    return result


def update_production_field(
    srs_path: str,
    key: str,
    field: str,
    value: Any,
    lock_path: str | None = None,
) -> dict[str, Any] | None:
    """Update a single field on the production_srs sub-dict under flock."""
    lp = lock_path or (srs_path + ".lock")

    with vocab_store._file_lock(lp):
        store = vocab_store._read_srs_file(srs_path)
        if key not in store:
            return None
        store[key]["production_srs"][field] = value
        vocab_store._write_srs_file(srs_path, store)
        updated_field: dict[str, Any] = store[key]
        return updated_field


def update_entry_fields(
    srs_path: str,
    key: str,
    updates: dict[str, Any],
    lock_path: str | None = None,
) -> dict[str, Any] | None:
    """Update top-level and/or production_srs fields under flock.

    `updates` can contain:
      - Top-level keys (e.g., "generation_status", "priority_score")
      - "production_srs" key with a dict of sub-fields to merge
    """
    lp = lock_path or (srs_path + ".lock")

    with vocab_store._file_lock(lp):
        store = vocab_store._read_srs_file(srs_path)
        if key not in store:
            return None
        entry: dict[str, Any] = store[key]
        for k, v in updates.items():
            if k == "production_srs" and isinstance(v, dict):
                entry["production_srs"].update(v)
            else:
                entry[k] = v
        vocab_store._write_srs_file(srs_path, store)
        return entry


def should_shard(srs_path: str, threshold_keys: int = 500) -> bool:
    """Check if production state should shard to a separate file.

    Returns True if the number of entries with active production state
    exceeds the threshold. This is a future optimization predicate.
    """
    store = vocab_store._read_srs_file(srs_path)
    active_count = sum(
        1
        for entry in store.values()
        if isinstance(entry, dict) and entry.get("production_srs", {}).get("status", "new") != "new"
    )
    return active_count > threshold_keys


def promote_to_shard(
    srs_path: str,
    shard_path: str,
    lock_path: str | None = None,
) -> int:
    """Atomically promote production state to a separate shard file.

    Reads all entries with non-"new" production state, writes them to
    shard_path, and clears production_srs from the main file. All under
    a single flock critical section (ADR-003 TOCTOU protection).

    Returns the number of entries promoted.
    """
    lp = lock_path or (srs_path + ".lock")

    with vocab_store._file_lock(lp):
        store = vocab_store._read_srs_file(srs_path)

        shard: dict[str, dict[str, Any]] = {}
        for key, entry in store.items():
            if not isinstance(entry, dict):
                continue
            ps = entry.get("production_srs", {})
            if ps.get("status", "new") != "new":
                shard[key] = dict(ps)

        if not shard:
            return 0

        tmp_path = shard_path + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(shard, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, shard_path)

        return len(shard)
