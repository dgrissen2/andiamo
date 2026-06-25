"""Tests for IdempotencyStore.prune_uniqueness_map (P.4)."""

import datetime
import json
import os

import pytest
from idempotency import IdempotencyStore


@pytest.fixture
def data_dir(tmp_path):
    return str(tmp_path)


@pytest.fixture
def store(data_dir):
    return IdempotencyStore(data_dir)


def _write_uniqueness(store, entries):
    """entries: list of (ukey, attempt_number, attempt_id, ts)."""
    out: dict = {}
    for ukey, an, aid, ts in entries:
        out.setdefault(ukey, {})[str(an)] = {"attempt_id": aid, "ts": ts}
    with open(store.uniqueness_path, "w", encoding="utf-8") as f:
        json.dump(out, f)


def _read_uniqueness(store):
    if not os.path.exists(store.uniqueness_path):
        return {}
    with open(store.uniqueness_path, "r", encoding="utf-8") as f:
        return json.load(f)


def test_prune_empty_map_is_noop(store):
    assert store.prune_uniqueness_map() == 0


def test_prune_keeps_recent_entries(store):
    now = datetime.datetime(2026, 5, 4, tzinfo=datetime.timezone.utc)
    _write_uniqueness(
        store,
        [
            ("u1\x1fk\x1fs1", 1, "a1", "2026-05-01T10:00:00+00:00"),
            ("u1\x1fk\x1fs1", 2, "a2", "2026-05-02T10:00:00+00:00"),
        ],
    )
    removed = store.prune_uniqueness_map(now=now, ttl_days=14)
    assert removed == 0
    assert _read_uniqueness(store)["u1\x1fk\x1fs1"]


def test_prune_drops_stale_entries(store):
    now = datetime.datetime(2026, 5, 4, tzinfo=datetime.timezone.utc)
    _write_uniqueness(
        store,
        [
            ("u1\x1fk\x1fs_old", 1, "a-old", "2025-12-01T00:00:00+00:00"),
            ("u1\x1fk\x1fs_new", 1, "a-new", "2026-05-01T10:00:00+00:00"),
        ],
    )
    removed = store.prune_uniqueness_map(now=now, ttl_days=14)
    assert removed == 1
    after = _read_uniqueness(store)
    assert "u1\x1fk\x1fs_old" not in after
    assert "u1\x1fk\x1fs_new" in after


def test_prune_drops_partially_stale_session(store):
    """Session with one stale and one fresh attempt — only the stale one drops."""
    now = datetime.datetime(2026, 5, 4, tzinfo=datetime.timezone.utc)
    _write_uniqueness(
        store,
        [
            ("u1\x1fk\x1fs", 1, "a-old", "2026-04-01T00:00:00+00:00"),
            ("u1\x1fk\x1fs", 2, "a-new", "2026-05-03T00:00:00+00:00"),
        ],
    )
    removed = store.prune_uniqueness_map(now=now, ttl_days=14)
    assert removed == 1
    after = _read_uniqueness(store)
    assert "1" not in after["u1\x1fk\x1fs"]
    assert "2" in after["u1\x1fk\x1fs"]


def test_prune_at_exactly_cutoff_keeps_entry(store):
    """An entry exactly at cutoff is kept (>= comparison)."""
    now = datetime.datetime(2026, 5, 14, 12, 0, tzinfo=datetime.timezone.utc)
    cutoff_iso = (now - datetime.timedelta(days=14)).isoformat()
    _write_uniqueness(store, [("u1\x1fk\x1fs", 1, "a", cutoff_iso)])
    removed = store.prune_uniqueness_map(now=now, ttl_days=14)
    assert removed == 0


def test_prune_drops_entries_with_missing_ts(store):
    now = datetime.datetime(2026, 5, 4, tzinfo=datetime.timezone.utc)
    with open(store.uniqueness_path, "w") as f:
        json.dump(
            {
                "u1\x1fk\x1fs": {
                    "1": {"attempt_id": "a", "ts": ""},
                    "2": {"attempt_id": "b"},
                }
            },
            f,
        )
    removed = store.prune_uniqueness_map(now=now, ttl_days=14)
    assert removed == 2


def test_prune_invalid_ttl_rejected(store):
    with pytest.raises(ValueError):
        store.prune_uniqueness_map(ttl_days=0)
    with pytest.raises(ValueError):
        store.prune_uniqueness_map(ttl_days=-7)


def test_prune_handles_corrupted_attempt_map(store):
    """A non-dict attempt_map is treated as fully invalid and dropped."""
    with open(store.uniqueness_path, "w") as f:
        json.dump({"u1\x1fk\x1fs": "not_a_dict"}, f)
    removed = store.prune_uniqueness_map(ttl_days=14)
    assert removed == 0  # nothing to count
    assert "u1\x1fk\x1fs" not in _read_uniqueness(store)


def test_prune_at_scale(store):
    """Sanity: 1000-entry map prunes correctly."""
    now = datetime.datetime(2026, 5, 4, tzinfo=datetime.timezone.utc)
    entries = []
    for i in range(500):
        entries.append((f"u\x1fk\x1fold_{i}", 1, f"a{i}", "2026-04-01T10:00:00+00:00"))
    for i in range(500):
        entries.append((f"u\x1fk\x1fnew_{i}", 1, f"b{i}", "2026-05-03T10:00:00+00:00"))
    _write_uniqueness(store, entries)
    removed = store.prune_uniqueness_map(now=now, ttl_days=14)
    assert removed == 500
    after = _read_uniqueness(store)
    assert len(after) == 500


def test_prune_default_now_uses_real_clock(store):
    """When now is omitted, prune uses datetime.now(UTC). All-recent => no drop."""
    fresh_iso = (datetime.datetime.now(datetime.timezone.utc)).isoformat()
    _write_uniqueness(store, [("u\x1fk\x1fs", 1, "a", fresh_iso)])
    removed = store.prune_uniqueness_map(ttl_days=14)
    assert removed == 0
