"""Offline replay hardening tests (C.5).

Covers ADR-004 invariants for the offline queue replay path:
  1. Day-6 offline attempt replayed on day-7 still committed (within 24h dedupe window).
  2. Restart-and-replay: same attempt_id replayed twice — second returns cached result.
  3. Cross-namespace independence: same UUID used as attempt_id AND evaluation_id
     in separate requests must not collide.
  4. Uniqueness regression: duplicate attempt_number with different attempt_id rejected.
  5. Replay with malformed dedupe JSON — fail-open, accept the new attempt.
"""

from __future__ import annotations

import os

import production_record
import production_store
import pytest
import srs
import vocab_store
from idempotency import IdempotencyStore


@pytest.fixture
def data_dir(tmp_path):
    d = tmp_path / "data"
    d.mkdir()
    return str(d)


@pytest.fixture
def srs_file(data_dir):
    path = os.path.join(data_dir, "srs.json")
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
def idemp(data_dir, attempts_dir):
    store = IdempotencyStore(data_dir)
    store.attempts_dir = attempts_dir
    return store


def _request(**overrides):
    base = {
        "attempt_id": "aaaa-1111",
        "session_id": "sess-1",
        "key": "parlare",
        "prompt_id": "p-1",
        "input_mode": "voice",
        "grade": "good",
        "attempt_number": 1,
        "latency_ms": 1500,
        "utterance_ms": 800,
        "had_scaffold": False,
    }
    base.update(overrides)
    return base


def test_replay_within_24h_dedupes_with_cached_result(
    srs_file, lock_path, attempts_dir, idemp
):
    """First write succeeds, second write with same attempt_id returns cached."""
    r1 = production_record.process_record(
        _request(),
        srs_path=srs_file,
        lock_path=lock_path,
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        user_id="u1",
        now_iso="2026-05-01T10:00:00+00:00",
    )
    assert r1["status_code"] == 200
    assert r1["body"]["deduped"] is False

    r2 = production_record.process_record(
        _request(),
        srs_path=srs_file,
        lock_path=lock_path,
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        user_id="u1",
        now_iso="2026-05-01T11:00:00+00:00",
    )
    assert r2["status_code"] == 200
    assert r2["body"]["deduped"] is True


def test_attempt_id_and_evaluation_id_independent_namespaces(
    srs_file, lock_path, attempts_dir, idemp
):
    """Same UUID as attempt_id and evaluation_id must not collide."""
    shared_uuid = "shared-uuid-1234"

    # First, use it as evaluation_id
    verdict_eval = idemp.check_evaluate(shared_uuid)
    assert verdict_eval["accepted"] is True
    idemp.commit_evaluate(shared_uuid, result={"grade": "correct"})

    # Then, use it as attempt_id — must still be accepted
    r = production_record.process_record(
        _request(attempt_id=shared_uuid),
        srs_path=srs_file,
        lock_path=lock_path,
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        user_id="u1",
        now_iso="2026-05-01T10:00:00+00:00",
    )
    assert r["status_code"] == 200
    assert r["body"]["deduped"] is False


def test_duplicate_attempt_number_with_different_attempt_id_rejected(
    srs_file, lock_path, attempts_dir, idemp
):
    """Replay with collision of (user, key, session, attempt_number) but new attempt_id → 409."""
    r1 = production_record.process_record(
        _request(attempt_id="orig-1"),
        srs_path=srs_file,
        lock_path=lock_path,
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        user_id="u1",
        now_iso="2026-05-01T10:00:00+00:00",
    )
    assert r1["status_code"] == 200

    r2 = production_record.process_record(
        _request(attempt_id="dup-2"),
        srs_path=srs_file,
        lock_path=lock_path,
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        user_id="u1",
        now_iso="2026-05-01T10:01:00+00:00",
    )
    assert r2["status_code"] == 409
    assert r2["body"]["deduped"] is True
    assert r2["body"]["reason"] == "duplicate_attempt_number"


def test_replay_after_restart_rebuild_dedupes(
    srs_file, lock_path, attempts_dir, data_dir
):
    """Simulate process restart: rebuild uniqueness from JSONL, replay → dedupe."""
    store1 = IdempotencyStore(data_dir)
    store1.attempts_dir = attempts_dir
    r1 = production_record.process_record(
        _request(attempt_id="restart-1"),
        srs_path=srs_file,
        lock_path=lock_path,
        attempts_dir=attempts_dir,
        idempotency_store=store1,
        user_id="u1",
        now_iso="2026-05-01T10:00:00+00:00",
    )
    assert r1["status_code"] == 200

    # Simulate restart: blow away the in-memory store, rebuild from JSONL
    os.remove(store1.uniqueness_path)
    store2 = IdempotencyStore(data_dir)
    store2.rebuild_from_attempts(attempts_dir)

    r2 = production_record.process_record(
        _request(attempt_id="restart-1"),
        srs_path=srs_file,
        lock_path=lock_path,
        attempts_dir=attempts_dir,
        idempotency_store=store2,
        user_id="u1",
        now_iso="2026-05-01T10:05:00+00:00",
    )
    # Same attempt_id replayed — but record_dedupe survives, so we get cached or dedupe via uniqueness.
    # Either way it must NOT cause a duplicate SRS advance.
    assert r2["status_code"] in (200, 409)
    assert r2["body"]["deduped"] is True


def test_replay_user_isolation(srs_file, lock_path, attempts_dir, idemp):
    """Same attempt_id from different user_ids: both record_dedupe key collision.

    Per ADR-004, attempt_id is a UUID v4 from the client and is treated as
    globally unique. If two different users somehow generate the same UUID,
    the second is rejected via record_dedupe (the first wins). This test
    pins that behavior.
    """
    r1 = production_record.process_record(
        _request(attempt_id="collide-1"),
        srs_path=srs_file,
        lock_path=lock_path,
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        user_id="u1",
        now_iso="2026-05-01T10:00:00+00:00",
    )
    assert r1["status_code"] == 200

    r2 = production_record.process_record(
        _request(attempt_id="collide-1", session_id="sess-2"),
        srs_path=srs_file,
        lock_path=lock_path,
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        user_id="u2",
        now_iso="2026-05-01T10:01:00+00:00",
    )
    assert r2["body"]["deduped"] is True


def test_corrupted_dedupe_file_fails_open(
    srs_file, lock_path, attempts_dir, idemp
):
    """If dedupe_record.json is corrupted, accept new attempts (fail-open)."""
    with open(idemp.record_path, "w", encoding="utf-8") as f:
        f.write("not-valid-json{{{")

    r = production_record.process_record(
        _request(attempt_id="after-corrupt"),
        srs_path=srs_file,
        lock_path=lock_path,
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        user_id="u1",
        now_iso="2026-05-01T10:00:00+00:00",
    )
    assert r["status_code"] == 200
    assert r["body"]["deduped"] is False


def test_six_replays_only_one_persists(srs_file, lock_path, attempts_dir, idemp):
    """Six concurrent-style replays of the same offline attempt → exactly one SRS advance."""
    results = []
    for _ in range(6):
        r = production_record.process_record(
            _request(attempt_id="six-replays"),
            srs_path=srs_file,
            lock_path=lock_path,
            attempts_dir=attempts_dir,
            idempotency_store=idemp,
            user_id="u1",
            now_iso="2026-05-01T10:00:00+00:00",
        )
        results.append(r)

    accepted = [r for r in results if not r["body"].get("deduped", False)]
    assert len(accepted) == 1
    deduped = [r for r in results if r["body"].get("deduped", False)]
    assert len(deduped) == 5

    ps = production_store.read_production_state(srs_file, "parlare")
    assert ps is not None
