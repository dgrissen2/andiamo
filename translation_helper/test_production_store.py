"""Tests for production_store.py — production SRS state persistence."""

import json

import production_store
import pytest
import vocab_store


@pytest.fixture
def srs_path(tmp_path):
    return str(tmp_path / "srs_vocab.json")


def _seed_entry(srs_path, key="parlare", **overrides):
    """Create a minimal entry in the store for testing."""
    entry = vocab_store.upsert_word(srs_path, key, {"translation": "to speak"})
    if overrides:
        with open(srs_path) as f:
            store = json.load(f)
        for k, v in overrides.items():
            if k == "production_srs" and isinstance(v, dict):
                store[key].setdefault("production_srs", {}).update(v)
            else:
                store[key][k] = v
        with open(srs_path, "w") as f:
            json.dump(store, f)
    return entry


# ─── read_production_state ───


def test_read_production_state_returns_defaults(srs_path):
    _seed_entry(srs_path)
    state = production_store.read_production_state(srs_path, "parlare")
    assert state is not None
    assert state["status"] == "new"
    assert state["interval_days"] == 1.0
    assert state["graduation_eligible"] is False


def test_read_production_state_missing_key(srs_path):
    assert production_store.read_production_state(srs_path, "nonexistent") is None


def test_read_production_state_returns_copy(srs_path):
    _seed_entry(srs_path)
    state = production_store.read_production_state(srs_path, "parlare")
    state["status"] = "mastered"
    fresh = production_store.read_production_state(srs_path, "parlare")
    assert fresh["status"] == "new"


# ─── write_production_state ───


def test_write_production_state_persists(srs_path):
    _seed_entry(srs_path)
    new_state = {
        "status": "good",
        "interval_days": 3.0,
        "ease_factor": 2.6,
        "next_due_at": "2026-05-01T00:00:00Z",
        "consecutive_correct": 2,
        "first_fluent_success_at": None,
        "last_again_at": None,
        "graduation_eligible": False,
        "review_count": 3,
    }
    result = production_store.write_production_state(srs_path, "parlare", new_state)
    assert result is not None
    assert result["production_srs"]["status"] == "good"

    reread = production_store.read_production_state(srs_path, "parlare")
    assert reread["status"] == "good"
    assert reread["interval_days"] == 3.0


def test_write_production_state_missing_key(srs_path):
    assert production_store.write_production_state(srs_path, "nope", {}) is None


# ─── update_production_field ───


def test_update_single_field(srs_path):
    _seed_entry(srs_path)
    result = production_store.update_production_field(srs_path, "parlare", "status", "weak")
    assert result is not None
    assert result["production_srs"]["status"] == "weak"


# ─── update_entry_fields ───


def test_update_mixed_fields(srs_path):
    _seed_entry(srs_path)
    result = production_store.update_entry_fields(
        srs_path,
        "parlare",
        {
            "generation_status": "complete",
            "priority_score": 0.9,
            "production_srs": {"status": "fast", "review_count": 7},
        },
    )
    assert result is not None
    assert result["generation_status"] == "complete"
    assert result["priority_score"] == 0.9
    assert result["production_srs"]["status"] == "fast"
    assert result["production_srs"]["review_count"] == 7
    assert result["production_srs"]["interval_days"] == 1.0


# ─── read_entry_for_production ───


def test_read_entry_for_production(srs_path):
    _seed_entry(srs_path)
    entry = production_store.read_entry_for_production(srs_path, "parlare")
    assert entry is not None
    assert entry["canonical_key"] == "parlare"
    assert "production_srs" in entry


def test_read_entry_for_production_missing(srs_path):
    assert production_store.read_entry_for_production(srs_path, "nope") is None


# ─── should_shard ───


def test_should_shard_below_threshold(srs_path):
    _seed_entry(srs_path)
    assert production_store.should_shard(srs_path, threshold_keys=500) is False


def test_should_shard_above_threshold(srs_path):
    _seed_entry(srs_path, production_srs={"status": "good"})
    assert production_store.should_shard(srs_path, threshold_keys=0) is True


# ─── promote_to_shard ───


def test_promote_to_shard_moves_active_entries(srs_path, tmp_path):
    shard_path = str(tmp_path / "production_state.json")
    _seed_entry(srs_path, key="parlare", production_srs={"status": "good"})
    _seed_entry(srs_path, key="mangiare")

    count = production_store.promote_to_shard(srs_path, shard_path)
    assert count == 1

    with open(shard_path) as f:
        shard = json.load(f)
    assert "parlare" in shard
    assert shard["parlare"]["status"] == "good"
    assert "mangiare" not in shard


def test_promote_to_shard_no_active_entries(srs_path, tmp_path):
    shard_path = str(tmp_path / "production_state.json")
    _seed_entry(srs_path)
    count = production_store.promote_to_shard(srs_path, shard_path)
    assert count == 0
    assert not (tmp_path / "production_state.json").exists()
