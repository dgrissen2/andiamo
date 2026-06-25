"""Tests for production_record.py — POST /review/production/record logic."""

import os

import production_record
import pytest
import srs
import vocab_store
from idempotency import IdempotencyStore

import production_attempts


@pytest.fixture
def data_dir(tmp_path):
    d = tmp_path / "data"
    d.mkdir()
    return str(d)


@pytest.fixture
def srs_file(data_dir):
    path = os.path.join(data_dir, "srs_vocab.json")
    entry = srs.create_srs_entry(
        "parlare", "parlare", {"translation": "to speak"}, "2026-04-01T00:00:00+00:00"
    )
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
def idemp(data_dir):
    return IdempotencyStore(data_dir)


def _base_request(**overrides):
    req = {
        "attempt_id": "aaa-111",
        "session_id": "sess-001",
        "key": "parlare",
        "prompt_id": "parlare_anchor_1",
        "grade": "good",
        "input_mode": "voice",
        "attempt_number": 1,
        "latency_ms": 2000,
        "utterance_ms": 1800,
        "had_scaffold": False,
    }
    req.update(overrides)
    return req


NOW = "2026-04-27T10:00:00+00:00"
NOW_MONTHS = ["2026-04"]


# ─── validate_request ───


def test_validate_request_valid():
    errors = production_record.validate_request(_base_request())
    assert errors == []


def test_validate_request_accepts_cross_family_grade_for_normalization():
    errors = production_record.validate_request(_base_request(input_mode="text", grade="good"))
    assert errors == []


def test_process_record_normalizes_text_grade(srs_file, lock_path, attempts_dir, idemp):
    result = production_record.process_record(
        _base_request(input_mode="text", grade="good"),
        srs_path=srs_file,
        lock_path=lock_path,
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        user_id="user-1",
        now_iso=NOW,
    )
    assert result["status_code"] == 200
    lines = production_attempts.read_lines(attempts_dir, months=NOW_MONTHS)
    assert lines[0]["grade"] == "correct"


def test_validate_request_missing_fields():
    errors = production_record.validate_request({})
    assert len(errors) >= len(production_record.REQUIRED_FIELDS)


def test_validate_request_invalid_grade():
    errors = production_record.validate_request(_base_request(grade="bogus"))
    assert any("invalid grade" in e for e in errors)


def test_validate_request_invalid_input_mode():
    errors = production_record.validate_request(_base_request(input_mode="morse"))
    assert any("invalid input_mode" in e for e in errors)


def test_validate_request_invalid_attempt_number():
    errors = production_record.validate_request(_base_request(attempt_number=0))
    assert any("attempt_number" in e for e in errors)


# ─── process_record: happy path ───


def test_process_record_success(srs_file, lock_path, attempts_dir, idemp):
    result = production_record.process_record(
        _base_request(),
        srs_path=srs_file,
        lock_path=lock_path,
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        user_id="user-1",
        now_iso=NOW,
    )
    assert result["status_code"] == 200
    assert result["body"]["ok"] is True
    assert result["body"]["deduped"] is False
    assert result["body"]["production_status"] is not None
    assert result["body"]["next_due_at"] is not None


def test_process_record_updates_srs(srs_file, lock_path, attempts_dir, idemp):
    production_record.process_record(
        _base_request(grade="good"),
        srs_path=srs_file,
        lock_path=lock_path,
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        user_id="user-1",
        now_iso=NOW,
    )
    import production_store

    ps = production_store.read_production_state(srs_file, "parlare")
    assert ps is not None
    assert ps["consecutive_correct"] == 1
    assert ps["review_count"] == 1


def test_process_record_appends_attempt(srs_file, lock_path, attempts_dir, idemp):
    production_record.process_record(
        _base_request(),
        srs_path=srs_file,
        lock_path=lock_path,
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        user_id="user-1",
        now_iso=NOW,
    )
    lines = production_attempts.read_lines(attempts_dir, months=NOW_MONTHS)
    assert len(lines) == 1
    assert lines[0]["event"] == "record"
    assert lines[0]["key"] == "parlare"


def test_process_record_preserves_prompt_type(srs_file, lock_path, attempts_dir, idemp):
    production_record.process_record(
        _base_request(prompt_type="scenario_production"),
        srs_path=srs_file,
        lock_path=lock_path,
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        user_id="user-1",
        now_iso=NOW,
    )
    lines = production_attempts.read_lines(attempts_dir, months=NOW_MONTHS)
    assert lines[0]["prompt_type"] == "scenario_production"


# ─── idempotency ───


def test_process_record_dedupe_replay(srs_file, lock_path, attempts_dir, idemp):
    r1 = production_record.process_record(
        _base_request(),
        srs_path=srs_file,
        lock_path=lock_path,
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        user_id="user-1",
        now_iso=NOW,
    )
    assert r1["status_code"] == 200
    assert r1["body"]["deduped"] is False

    r2 = production_record.process_record(
        _base_request(),
        srs_path=srs_file,
        lock_path=lock_path,
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        user_id="user-1",
        now_iso=NOW,
    )
    assert r2["status_code"] == 200
    assert r2["body"]["deduped"] is True


def test_process_record_duplicate_attempt_number(srs_file, lock_path, attempts_dir, idemp):
    production_record.process_record(
        _base_request(attempt_id="aaa-111"),
        srs_path=srs_file,
        lock_path=lock_path,
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        user_id="user-1",
        now_iso=NOW,
    )
    r2 = production_record.process_record(
        _base_request(attempt_id="bbb-222"),
        srs_path=srs_file,
        lock_path=lock_path,
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        user_id="user-1",
        now_iso=NOW,
    )
    assert r2["status_code"] == 409
    assert r2["body"]["reason"] == "duplicate_attempt_number"


def test_process_record_regression(srs_file, lock_path, attempts_dir, idemp):
    production_record.process_record(
        _base_request(attempt_id="aaa-111", attempt_number=2),
        srs_path=srs_file,
        lock_path=lock_path,
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        user_id="user-1",
        now_iso=NOW,
    )
    r2 = production_record.process_record(
        _base_request(attempt_id="bbb-222", attempt_number=1),
        srs_path=srs_file,
        lock_path=lock_path,
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        user_id="user-1",
        now_iso=NOW,
    )
    assert r2["status_code"] == 409
    assert r2["body"]["reason"] == "regression"


# ─── Recovered validation (§1.5.6) ───


def test_recovered_valid(srs_file, lock_path, attempts_dir, idemp):
    production_record.process_record(
        _base_request(attempt_id="first-1", grade="again", attempt_number=1),
        srs_path=srs_file,
        lock_path=lock_path,
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        user_id="user-1",
        now_iso=NOW,
    )
    r2 = production_record.process_record(
        _base_request(attempt_id="second-2", grade="recovered", attempt_number=2),
        srs_path=srs_file,
        lock_path=lock_path,
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        user_id="user-1",
        now_iso=NOW,
    )
    assert r2["status_code"] == 200
    assert r2["body"]["ok"] is True


def test_recovered_wrong_attempt_number(srs_file, lock_path, attempts_dir, idemp):
    r = production_record.process_record(
        _base_request(grade="recovered", attempt_number=1),
        srs_path=srs_file,
        lock_path=lock_path,
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        user_id="user-1",
        now_iso=NOW,
    )
    assert r["status_code"] == 400
    assert r["body"]["reason"] == "wrong_attempt_number"


def test_recovered_no_prior_fail(srs_file, lock_path, attempts_dir, idemp):
    r = production_record.process_record(
        _base_request(grade="recovered", attempt_number=2, attempt_id="rec-1"),
        srs_path=srs_file,
        lock_path=lock_path,
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        user_id="user-1",
        now_iso=NOW,
    )
    assert r["status_code"] == 400
    assert r["body"]["reason"] == "no_matching_first_attempt_fail"


# ─── word not found ───


def test_process_record_word_not_found(data_dir, attempts_dir, idemp):
    empty_srs = os.path.join(data_dir, "empty_srs.json")
    vocab_store._write_srs_file(empty_srs, {})
    lock = os.path.join(data_dir, ".lock")

    r = production_record.process_record(
        _base_request(key="nonexistent"),
        srs_path=empty_srs,
        lock_path=lock,
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        user_id="user-1",
        now_iso=NOW,
    )
    assert r["status_code"] == 404


# ─── SRS state transitions ───


def test_again_sets_weak(srs_file, lock_path, attempts_dir, idemp):
    r = production_record.process_record(
        _base_request(grade="again"),
        srs_path=srs_file,
        lock_path=lock_path,
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        user_id="user-1",
        now_iso=NOW,
    )
    assert r["body"]["production_status"] == "weak"


def test_fast_sets_first_fluent(srs_file, lock_path, attempts_dir, idemp):
    r = production_record.process_record(
        _base_request(grade="fast"),
        srs_path=srs_file,
        lock_path=lock_path,
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        user_id="user-1",
        now_iso=NOW,
    )
    assert r["body"]["production_status"] is not None

    import production_store

    ps = production_store.read_production_state(srs_file, "parlare")
    assert ps["first_fluent_success_at"] == NOW


# ─── Recovered cross-month boundary (C.4) ───


def test_recovered_finds_first_attempt_across_month_boundary(attempts_dir):
    """First attempt in April, recovered validation in May — must succeed."""
    # April: first attempt failed
    line = production_attempts.make_record_line(
        user_id="user-1",
        attempt_id="aaaa-1111",
        session_id="sess-cross",
        key="parlare",
        prompt_id="p-cross",
        input_mode="voice",
        grade="again",
        latency_ms=2000,
        utterance_ms=800,
        had_scaffold=False,
        attempt_number=1,
        evaluation_source="local",
        had_recovered_promotion=False,
        ts="2026-04-30T23:59:00+00:00",
    )
    production_attempts.append_line(attempts_dir, line)

    # May: validate_recovered must find the April fail
    err = production_record.validate_recovered(
        grade="recovered",
        attempt_number=2,
        user_id="user-1",
        key="parlare",
        session_id="sess-cross",
        prompt_id="p-cross",
        attempts_dir=attempts_dir,
        now_iso="2026-05-01T00:01:00+00:00",
    )
    assert err is None


def test_recovered_does_not_find_attempt_two_months_back(attempts_dir):
    """First attempt in March, recovered validation in May — must reject (only prev+current)."""
    line = production_attempts.make_record_line(
        user_id="user-1",
        attempt_id="bbbb-2222",
        session_id="sess-far",
        key="parlare",
        prompt_id="p-far",
        input_mode="voice",
        grade="again",
        latency_ms=2000,
        utterance_ms=800,
        had_scaffold=False,
        attempt_number=1,
        evaluation_source="local",
        had_recovered_promotion=False,
        ts="2026-03-15T10:00:00+00:00",
    )
    production_attempts.append_line(attempts_dir, line)

    err = production_record.validate_recovered(
        grade="recovered",
        attempt_number=2,
        user_id="user-1",
        key="parlare",
        session_id="sess-far",
        prompt_id="p-far",
        attempts_dir=attempts_dir,
        now_iso="2026-05-01T00:01:00+00:00",
    )
    assert err is not None
    assert err["reason"] == "no_matching_first_attempt_fail"


def test_recovered_finds_first_attempt_same_month(attempts_dir):
    line = production_attempts.make_record_line(
        user_id="user-1",
        attempt_id="cccc-3333",
        session_id="sess-same",
        key="parlare",
        prompt_id="p-same",
        input_mode="voice",
        grade="again",
        latency_ms=2000,
        utterance_ms=800,
        had_scaffold=False,
        attempt_number=1,
        evaluation_source="local",
        had_recovered_promotion=False,
        ts="2026-05-15T10:00:00+00:00",
    )
    production_attempts.append_line(attempts_dir, line)

    err = production_record.validate_recovered(
        grade="recovered",
        attempt_number=2,
        user_id="user-1",
        key="parlare",
        session_id="sess-same",
        prompt_id="p-same",
        attempts_dir=attempts_dir,
        now_iso="2026-05-20T10:00:00+00:00",
    )
    assert err is None
