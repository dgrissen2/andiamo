"""Tests for cluster_precompute.py (E.2)."""

import os
import time

import cluster_cache
import cluster_precompute
import pytest


@pytest.fixture
def data_dir(tmp_path):
    return str(tmp_path)


def _stub_generator(payload):
    return {"cluster_id": payload.get("cache_key", "x"), "prompts": []}


def test_enqueue_creates_file(data_dir):
    fn = cluster_precompute.enqueue(data_dir, {"cache_key": "abc"})
    assert fn.endswith(".json")
    assert cluster_precompute.queue_depth(data_dir) == 1


def test_enqueue_rejects_invalid_priority(data_dir):
    with pytest.raises(ValueError):
        cluster_precompute.enqueue(data_dir, {}, priority=-1)
    with pytest.raises(ValueError):
        cluster_precompute.enqueue(data_dir, {}, priority=10000)


def test_priority_ordering(data_dir):
    cluster_precompute.enqueue(data_dir, {"k": "low"}, priority=9000)
    time.sleep(0.001)
    cluster_precompute.enqueue(data_dir, {"k": "high"}, priority=1)
    time.sleep(0.001)
    cluster_precompute.enqueue(data_dir, {"k": "mid"}, priority=5000)

    jobs = cluster_precompute.list_jobs(data_dir)
    assert jobs[0].startswith("0001_")
    assert jobs[1].startswith("5000_")
    assert jobs[2].startswith("9000_")


def test_consume_empty_queue(data_dir):
    result = cluster_precompute.consume_one(data_dir, _stub_generator)
    assert result["status"] == "empty"
    health = cluster_precompute.get_health(data_dir)
    assert health["last_status"] == "empty"


def test_consume_one_writes_to_cache_and_removes_job(data_dir):
    cluster_precompute.enqueue(data_dir, {"cache_key": "k1"})
    result = cluster_precompute.consume_one(data_dir, _stub_generator)
    assert result["status"] == "ok"
    assert result["cache_key"] == "k1"
    assert cluster_precompute.queue_depth(data_dir) == 0
    assert cluster_cache.read(data_dir, "k1") is not None


def test_consume_processes_highest_priority_first(data_dir):
    cluster_precompute.enqueue(data_dir, {"cache_key": "low"}, priority=9000)
    time.sleep(0.001)
    cluster_precompute.enqueue(data_dir, {"cache_key": "high"}, priority=1)

    consumed = []

    def _track_gen(payload):
        consumed.append(payload["cache_key"])
        return {"id": payload["cache_key"]}

    cluster_precompute.consume_one(data_dir, _track_gen)
    cluster_precompute.consume_one(data_dir, _track_gen)
    assert consumed == ["high", "low"]


def test_cost_cap_pause_skips_consumption(data_dir):
    cluster_precompute.enqueue(data_dir, {"cache_key": "k"})

    def _no_budget():
        return False

    result = cluster_precompute.consume_one(
        data_dir, _stub_generator, cost_check=_no_budget
    )
    assert result["status"] == "cost_paused"
    assert cluster_precompute.queue_depth(data_dir) == 1
    health = cluster_precompute.get_health(data_dir)
    assert health["last_status"] == "cost_paused"


def test_cost_cap_allows_consumption_when_budget_remains(data_dir):
    cluster_precompute.enqueue(data_dir, {"cache_key": "k"})

    def _has_budget():
        return True

    result = cluster_precompute.consume_one(
        data_dir, _stub_generator, cost_check=_has_budget
    )
    assert result["status"] == "ok"


def test_generator_failure_first_attempt_retries(data_dir):
    cluster_precompute.enqueue(data_dir, {"cache_key": "doomed"})

    def _broken(_payload):
        raise RuntimeError("LLM down")

    result = cluster_precompute.consume_one(data_dir, _broken)
    assert result["status"] == "gen_error_retry"
    assert "LLM down" in result["error"]
    # Retry job was re-enqueued.
    assert cluster_precompute.queue_depth(data_dir) == 1


def test_generator_failure_after_max_attempts_dead_letters(data_dir):
    """Three failed attempts → dead letter."""

    def _broken(_payload):
        raise RuntimeError("LLM down")

    cluster_precompute.enqueue(data_dir, {"cache_key": "doomed"})
    # Each consume retries until attempts >= 3 (initial + 2 retries).
    cluster_precompute.consume_one(data_dir, _broken)  # attempt 1 -> retry
    cluster_precompute.consume_one(data_dir, _broken)  # attempt 2 -> retry
    result = cluster_precompute.consume_one(data_dir, _broken)  # attempt 3 -> dead-letter
    assert result["status"] == "gen_error_dead"
    assert cluster_precompute.queue_depth(data_dir) == 0
    dead_letter_dir = os.path.join(data_dir, "precompute_dead_letter")
    assert os.path.isdir(dead_letter_dir)
    assert len(os.listdir(dead_letter_dir)) == 1


def test_dedupe_in_flight_jobs(data_dir):
    """Two enqueues of the same cache_key while pending → only one job."""
    fn1 = cluster_precompute.enqueue(data_dir, {"cache_key": "shared"})
    fn2 = cluster_precompute.enqueue(data_dir, {"cache_key": "shared"})
    assert fn1 is not None
    assert fn2 is None  # deduped
    assert cluster_precompute.queue_depth(data_dir) == 1


def test_dedupe_disabled_explicitly(data_dir):
    fn1 = cluster_precompute.enqueue(data_dir, {"cache_key": "shared"})
    fn2 = cluster_precompute.enqueue(
        data_dir, {"cache_key": "shared"}, dedupe_by_cache_key=False
    )
    assert fn1 is not None
    assert fn2 is not None


def test_heartbeat_updated_after_run(data_dir):
    cluster_precompute.enqueue(data_dir, {"cache_key": "k"})
    before = int(time.time() * 1000)
    cluster_precompute.consume_one(data_dir, _stub_generator)
    health = cluster_precompute.get_health(data_dir)
    assert health["last_run_ts_ms"] is not None
    assert health["last_run_ts_ms"] >= before


def test_corrupted_job_file_removed_and_reported(data_dir):
    cluster_precompute.enqueue(data_dir, {"cache_key": "x"})
    jobs_dir = os.path.join(data_dir, "precompute_jobs")
    job_file = os.path.join(jobs_dir, os.listdir(jobs_dir)[0])
    with open(job_file, "w") as f:
        f.write("not json{")

    result = cluster_precompute.consume_one(data_dir, _stub_generator)
    assert result["status"] == "read_error"
    assert cluster_precompute.queue_depth(data_dir) == 0


def test_get_health_when_no_runs_yet(data_dir):
    health = cluster_precompute.get_health(data_dir)
    assert health["queue_depth"] == 0
    assert health["last_run_ts_ms"] is None
