"""Tests for idempotency.py — dedupe enforcement (§1.5.5, ADR-004)."""

import idempotency
import pytest

import production_attempts


@pytest.fixture
def data_dir(tmp_path):
    d = tmp_path / "data"
    d.mkdir()
    return str(d)


@pytest.fixture
def store(data_dir):
    return idempotency.IdempotencyStore(data_dir)


@pytest.fixture
def attempts_dir(tmp_path):
    d = tmp_path / "production_attempts"
    d.mkdir()
    return str(d)


# ─── /record: Rule 4 — accept fresh attempt ───


def test_fresh_attempt_accepted(store):
    result = store.check_record("a1", "user1", "parlare", "sess1", 1)
    assert result["accepted"] is True
    assert result["deduped"] is False


# ─── /record: Rule 3 — attempt_id replay ───


def test_attempt_id_replay_returns_cached(store):
    store.commit_record("a1", "user1", "parlare", "sess1", 1, result={"grade": "good"})

    result = store.check_record("a1", "user1", "parlare", "sess1", 1)
    assert result["accepted"] is False
    assert result["deduped"] is True
    assert result["status_code"] == 200
    assert result["cached_result"] == {"grade": "good"}


# ─── /record: Rule 2 — duplicate attempt_number, different attempt_id ───


def test_duplicate_attempt_number_different_id(store):
    store.commit_record("a1", "user1", "parlare", "sess1", 1)

    result = store.check_record("a2", "user1", "parlare", "sess1", 1)
    assert result["accepted"] is False
    assert result["deduped"] is True
    assert result["reason"] == "duplicate_attempt_number"
    assert result["status_code"] == 409


# ─── /record: Rule 1 — attempt_number regression ───


def test_attempt_number_regression(store):
    store.commit_record("a1", "user1", "parlare", "sess1", 2)

    result = store.check_record("a0", "user1", "parlare", "sess1", 1)
    assert result["accepted"] is False
    assert result["deduped"] is True
    assert result["reason"] == "regression"
    assert result["status_code"] == 409


# ─── /record: same attempt_number same attempt_id = Rule 3 (replay) ───


def test_same_attempt_same_id_is_replay(store):
    store.commit_record("a1", "user1", "parlare", "sess1", 1, result={"grade": "good"})

    result = store.check_record("a1", "user1", "parlare", "sess1", 1)
    assert result["accepted"] is False
    assert result["deduped"] is True
    assert result["reason"] is None
    assert result["status_code"] == 200


# ─── /record: separate sessions are independent ───


def test_different_sessions_independent(store):
    store.commit_record("a1", "user1", "parlare", "sess1", 1)

    result = store.check_record("a2", "user1", "parlare", "sess2", 1)
    assert result["accepted"] is True


# ─── /evaluate: fresh ───


def test_evaluate_fresh_accepted(store):
    result = store.check_evaluate("eval1")
    assert result["accepted"] is True
    assert result["deduped"] is False


def test_evaluate_duplicate_while_pending_returns_in_progress(store):
    store.claim_evaluate("eval1")

    result = store.claim_evaluate("eval1")
    assert result["accepted"] is False
    assert result["deduped"] is True
    assert result["reason"] == "in_progress"
    assert result["status_code"] == 202


# ─── /evaluate: replay ───


def test_evaluate_replay_returns_cached(store):
    store.commit_evaluate("eval1", result={"verdict": "correct"})

    result = store.check_evaluate("eval1")
    assert result["accepted"] is False
    assert result["deduped"] is True
    assert result["cached_result"] == {"verdict": "correct"}


# ─── cross-namespace independence ───


def test_record_and_evaluate_namespaces_independent(store):
    """Same UUID used as attempt_id and evaluation_id should not collide."""
    shared_id = "shared-uuid-1234"

    store.commit_record(shared_id, "user1", "parlare", "sess1", 1)

    eval_result = store.check_evaluate(shared_id)
    assert eval_result["accepted"] is True

    store.commit_evaluate(shared_id)
    record_result = store.check_record("new-attempt", "user1", "parlare", "sess1", 2)
    assert record_result["accepted"] is True


# ─── rebuild from attempts ───


def test_rebuild_from_attempts(store, attempts_dir):
    line1 = production_attempts.make_record_line(
        user_id="user1",
        attempt_id="a1",
        session_id="sess1",
        key="parlare",
        prompt_id="p1",
        input_mode="voice",
        grade="good",
        latency_ms=1000,
        utterance_ms=800,
        had_scaffold=False,
        attempt_number=1,
        evaluation_source="local",
        had_recovered_promotion=False,
        ts="2026-04-27T10:00:00Z",
    )
    line2 = production_attempts.make_record_line(
        user_id="user1",
        attempt_id="a2",
        session_id="sess1",
        key="parlare",
        prompt_id="p1",
        input_mode="voice",
        grade="recovered",
        latency_ms=900,
        utterance_ms=700,
        had_scaffold=False,
        attempt_number=2,
        evaluation_source="local",
        had_recovered_promotion=True,
        ts="2026-04-27T10:01:00Z",
    )
    production_attempts.append_line(attempts_dir, line1)
    production_attempts.append_line(attempts_dir, line2)

    count = store.rebuild_from_attempts(attempts_dir)
    assert count == 1

    result = store.check_record("a3", "user1", "parlare", "sess1", 1)
    assert result["reason"] == "regression"
    assert result["accepted"] is False


def test_rebuild_skips_evaluate_events(store, attempts_dir):
    eval_line = production_attempts.make_evaluate_line(
        user_id="user1",
        attempt_id="a1",
        evaluation_id="e1",
        session_id="sess1",
        key="parlare",
        prompt_id="p1",
        input_mode="text",
        grade="correct",
        latency_ms=500,
        utterance_ms=None,
        had_scaffold=False,
        attempt_number=1,
        evaluation_source="llm",
        had_recovered_promotion=False,
        ts="2026-04-27T10:00:00Z",
    )
    production_attempts.append_line(attempts_dir, eval_line)

    count = store.rebuild_from_attempts(attempts_dir)
    assert count == 0

    result = store.check_record("new-a", "user1", "parlare", "sess1", 1)
    assert result["accepted"] is True


# ─── persistence across instances ───


def test_state_persists_across_instances(data_dir):
    store1 = idempotency.IdempotencyStore(data_dir)
    store1.commit_record("a1", "user1", "parlare", "sess1", 1, result={"grade": "good"})

    store2 = idempotency.IdempotencyStore(data_dir)
    result = store2.check_record("a1", "user1", "parlare", "sess1", 1)
    assert result["deduped"] is True
    assert result["cached_result"] == {"grade": "good"}
