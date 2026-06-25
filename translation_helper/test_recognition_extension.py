"""Tests for §15.9 recognition-extension hook (G.1)."""

import os

import production_record
import production_store
import pytest
import srs as srs_module
import vocab_store
from idempotency import IdempotencyStore

NOW = "2026-05-04T10:00:00+00:00"


@pytest.fixture
def data_dir(tmp_path):
    d = tmp_path / "data"
    d.mkdir()
    return str(d)


@pytest.fixture
def srs_file(data_dir):
    path = os.path.join(data_dir, "srs.json")
    entry = srs_module.create_srs_entry(
        "parlare", "parlare", {"translation": "to speak"}, NOW
    )
    # Set the entry to the trigger threshold for §15.9.
    entry["consecutive_correct"] = 3
    entry["interval_days"] = 7.0
    entry["production_srs"] = {
        "status": "good",
        "interval_days": 1.0,
        "ease_factor": 2.5,
        "next_due_at": None,
        "consecutive_correct": 1,
        "first_fluent_success_at": None,
        "last_again_at": None,
        "graduation_eligible": False,
        "review_count": 1,
        "last_grade": None,
    }
    vocab_store._write_srs_file(path, {"parlare": entry})
    return path


@pytest.fixture
def lock_path(data_dir):
    return os.path.join(data_dir, ".vocab.lock")


@pytest.fixture
def attempts_dir(data_dir):
    d = os.path.join(data_dir, "production_attempts")
    os.makedirs(d, exist_ok=True)
    return d


@pytest.fixture
def idemp(data_dir, attempts_dir):
    store = IdempotencyStore(data_dir)
    store.attempts_dir = attempts_dir
    return store


def _request(**overrides):
    base = {
        "attempt_id": "a-1",
        "session_id": "s-1",
        "key": "parlare",
        "prompt_id": "p-1",
        "input_mode": "voice",
        "grade": "good",
        "attempt_number": 1,
    }
    base.update(overrides)
    return base


# ─── Direct unit tests on the predicate ───


def test_predicate_misses_when_grade_is_again():
    entry = {
        "consecutive_correct": 3,
        "production_srs": {"status": "good"},
        "interval_days": 7.0,
    }
    out = vocab_store.maybe_extend_recognition_on_production_success(
        entry, "again", NOW
    )
    assert out["interval_days"] == 7.0  # unchanged


def test_predicate_misses_when_consecutive_correct_below_2():
    entry = {
        "consecutive_correct": 1,
        "production_srs": {"status": "good"},
        "interval_days": 7.0,
    }
    out = vocab_store.maybe_extend_recognition_on_production_success(
        entry, "good", NOW
    )
    assert out["interval_days"] == 7.0
    assert out["consecutive_correct"] == 1


def test_predicate_misses_when_production_status_is_weak():
    entry = {
        "consecutive_correct": 5,
        "production_srs": {"status": "weak"},
        "interval_days": 7.0,
    }
    out = vocab_store.maybe_extend_recognition_on_production_success(
        entry, "good", NOW
    )
    assert out["interval_days"] == 7.0


def test_predicate_fires_extends_interval_and_bumps_cc():
    entry = {
        "consecutive_correct": 3,
        "production_srs": {"status": "fast"},
        "interval_days": 10.0,
    }
    out = vocab_store.maybe_extend_recognition_on_production_success(
        entry, "fast", NOW
    )
    assert out["consecutive_correct"] == 4
    assert abs(out["interval_days"] - 13.0) < 1e-9
    assert "next_review_at" in out


def test_predicate_caps_interval_at_365():
    entry = {
        "consecutive_correct": 10,
        "production_srs": {"status": "mastered"},
        "interval_days": 300.0,
    }
    out = vocab_store.maybe_extend_recognition_on_production_success(
        entry, "good", NOW
    )
    assert out["interval_days"] == 365.0


def test_predicate_handles_correct_grade_for_text_mode():
    entry = {
        "consecutive_correct": 2,
        "production_srs": {"status": "good"},
        "interval_days": 5.0,
    }
    out = vocab_store.maybe_extend_recognition_on_production_success(
        entry, "correct", NOW
    )
    assert out["consecutive_correct"] == 3


# ─── End-to-end via process_record ───


def test_e2e_recognition_extended_on_production_success(
    srs_file, lock_path, attempts_dir, idemp
):
    before = production_store.read_entry_for_production(srs_file, "parlare") or {}
    # Sanity: entry is at the trigger threshold for §15.9.
    assert before["consecutive_correct"] == 3
    assert before["interval_days"] == 7.0

    r = production_record.process_record(
        _request(grade="fast"),
        srs_path=srs_file,
        lock_path=lock_path,
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        user_id="u1",
        now_iso=NOW,
    )
    assert r["status_code"] == 200

    after = vocab_store._read_srs_file(srs_file)["parlare"]
    assert after["consecutive_correct"] == 4
    assert abs(after["interval_days"] - 9.1) < 1e-9


def test_e2e_no_extension_on_again(
    srs_file, lock_path, attempts_dir, idemp
):
    before = vocab_store._read_srs_file(srs_file)["parlare"]
    r = production_record.process_record(
        _request(grade="again"),
        srs_path=srs_file,
        lock_path=lock_path,
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        user_id="u1",
        now_iso=NOW,
    )
    assert r["status_code"] == 200
    after = vocab_store._read_srs_file(srs_file)["parlare"]
    assert after["consecutive_correct"] == before["consecutive_correct"]
    assert after["interval_days"] == before["interval_days"]


def test_e2e_no_extension_when_recognition_consecutive_too_low(
    data_dir, lock_path, attempts_dir, idemp
):
    """Recognition with cc=1 → trigger does not fire even on production success."""
    path = os.path.join(data_dir, "srs2.json")
    entry = srs_module.create_srs_entry(
        "venire", "venire", {"translation": "to come"}, NOW
    )
    entry["consecutive_correct"] = 1
    entry["interval_days"] = 4.0
    entry["production_srs"] = {
        "status": "good",
        "interval_days": 1.0,
        "ease_factor": 2.5,
        "next_due_at": None,
        "consecutive_correct": 1,
        "first_fluent_success_at": None,
        "last_again_at": None,
        "graduation_eligible": False,
        "review_count": 1,
        "last_grade": None,
    }
    vocab_store._write_srs_file(path, {"venire": entry})

    r = production_record.process_record(
        _request(grade="good", key="venire"),
        srs_path=path,
        lock_path=lock_path,
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        user_id="u1",
        now_iso=NOW,
    )
    assert r["status_code"] == 200

    after = vocab_store._read_srs_file(path)["venire"]
    assert after["consecutive_correct"] == 1
    assert after["interval_days"] == 4.0


def test_update_recognition_fields_helper(srs_file, lock_path):
    ok = vocab_store.update_recognition_fields(
        srs_file,
        "parlare",
        {"interval_days": 100.0, "consecutive_correct": 9},
        lock_path=lock_path,
    )
    assert ok is True
    after = vocab_store._read_srs_file(srs_file)["parlare"]
    assert after["interval_days"] == 100.0
    assert after["consecutive_correct"] == 9


def test_update_recognition_fields_unknown_key(srs_file, lock_path):
    ok = vocab_store.update_recognition_fields(
        srs_file,
        "nonexistent",
        {"interval_days": 5.0},
        lock_path=lock_path,
    )
    assert ok is False


def test_update_recognition_fields_ignores_unsafe_keys(srs_file, lock_path):
    vocab_store.update_recognition_fields(
        srs_file,
        "parlare",
        {"production_srs": {"status": "hacked"}, "interval_days": 50.0},
        lock_path=lock_path,
    )
    after = vocab_store._read_srs_file(srs_file)["parlare"]
    # production_srs untouched
    assert after["production_srs"]["status"] == "good"
    # interval_days updated
    assert after["interval_days"] == 50.0
