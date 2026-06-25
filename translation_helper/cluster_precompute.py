"""File-based cluster precompute job queue (E.2).

No daemon thread — jobs are consumed by an explicit endpoint
(`POST /internal/precompute/run`) so workers can run them on demand
(e.g., a cron, manual call, or post-request hook). This avoids the
worker-startup races inherent to daemon-thread queues.

Layout:
    data/precompute_jobs/<priority>_<ts_ms>_<id>.json   (pending)
    data/precompute_heartbeat.json                      (last run timestamp)

Priority is a 4-digit zero-padded int — lower = higher priority. Filename
sorting picks the next-best job, which is fast and atomic on POSIX.
"""

from __future__ import annotations

import json
import logging
import os
import time
import uuid
from typing import Any, Callable

import cluster_cache

logger = logging.getLogger(__name__)

JOBS_DIRNAME = "precompute_jobs"
HEARTBEAT_FILE = "precompute_heartbeat.json"
DEFAULT_PRIORITY = 5000


def _jobs_dir(data_dir: str) -> str:
    return os.path.join(data_dir, JOBS_DIRNAME)


def _heartbeat_path(data_dir: str) -> str:
    return os.path.join(data_dir, HEARTBEAT_FILE)


def has_pending_for_key(data_dir: str, cache_key: str) -> bool:
    """Return True if a pending job exists for the given cache_key."""
    if not cache_key:
        return False
    jobs_dir = _jobs_dir(data_dir)
    if not os.path.isdir(jobs_dir):
        return False
    for fn in os.listdir(jobs_dir):
        if not fn.endswith(".json"):
            continue
        try:
            with open(os.path.join(jobs_dir, fn), "r", encoding="utf-8") as f:
                payload = json.load(f)
            if payload.get("cache_key") == cache_key:
                return True
        except (json.JSONDecodeError, OSError):
            continue
    return False


def enqueue(
    data_dir: str,
    payload: dict[str, Any],
    *,
    priority: int = DEFAULT_PRIORITY,
    dedupe_by_cache_key: bool = True,
) -> str | None:
    """Write a job file. Returns the filename, or None if deduped against an in-flight job."""
    if not (0 <= priority <= 9999):
        raise ValueError(f"priority must be in [0, 9999], got {priority}")
    cache_key = payload.get("cache_key", "") if isinstance(payload, dict) else ""
    if dedupe_by_cache_key and cache_key and has_pending_for_key(data_dir, cache_key):
        return None
    jobs_dir = _jobs_dir(data_dir)
    os.makedirs(jobs_dir, exist_ok=True)
    job_id = uuid.uuid4().hex[:8]
    ts_ms = int(time.time() * 1000)
    filename = f"{priority:04d}_{ts_ms}_{job_id}.json"
    path = os.path.join(jobs_dir, filename)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)
    os.replace(tmp, path)
    return filename


def list_jobs(data_dir: str) -> list[str]:
    """Return pending job filenames sorted by priority then insertion time."""
    jobs_dir = _jobs_dir(data_dir)
    if not os.path.isdir(jobs_dir):
        return []
    return sorted(f for f in os.listdir(jobs_dir) if f.endswith(".json"))


def queue_depth(data_dir: str) -> int:
    return len(list_jobs(data_dir))


def _read_heartbeat(data_dir: str) -> dict[str, Any]:
    path = _heartbeat_path(data_dir)
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, OSError):
        return {}


def _write_heartbeat(data_dir: str, payload: dict[str, Any]) -> None:
    path = _heartbeat_path(data_dir)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f)
    os.replace(tmp, path)


def get_health(data_dir: str) -> dict[str, Any]:
    hb = _read_heartbeat(data_dir)
    return {
        "queue_depth": queue_depth(data_dir),
        "last_run_ts_ms": hb.get("last_run_ts_ms"),
        "last_status": hb.get("last_status"),
    }


GeneratorFn = Callable[[dict[str, Any]], dict[str, Any]]
"""Signature: (job_payload) -> generated_cluster_payload."""

CostCheckFn = Callable[[], bool]
"""Returns True if budget remains; False to pause."""


def consume_one(
    data_dir: str,
    generator: GeneratorFn,
    *,
    cost_check: CostCheckFn | None = None,
) -> dict[str, Any]:
    """Consume one job from the queue. Returns status dict."""
    jobs = list_jobs(data_dir)
    if not jobs:
        result = {"status": "empty"}
        _write_heartbeat(
            data_dir,
            {"last_run_ts_ms": int(time.time() * 1000), "last_status": "empty"},
        )
        return result

    if cost_check is not None and not cost_check():
        _write_heartbeat(
            data_dir,
            {"last_run_ts_ms": int(time.time() * 1000), "last_status": "cost_paused"},
        )
        return {"status": "cost_paused"}

    filename = jobs[0]
    job_path = os.path.join(_jobs_dir(data_dir), filename)
    try:
        with open(job_path, "r", encoding="utf-8") as f:
            payload = json.load(f)
    except (json.JSONDecodeError, OSError) as e:
        logger.error("Failed to read job %s: %s", filename, e)
        os.remove(job_path)
        _write_heartbeat(
            data_dir,
            {"last_run_ts_ms": int(time.time() * 1000), "last_status": "read_error"},
        )
        return {"status": "read_error", "filename": filename}

    cache_key: str = payload.get("cache_key", "")
    try:
        generated = generator(payload)
    except Exception as e:
        logger.error("Generator failed for %s: %s", filename, e)
        attempts = int(payload.get("_attempts", 0)) + 1
        max_attempts = 3
        os.remove(job_path)
        if attempts < max_attempts:
            # Re-enqueue at a lower priority (push back) so other work proceeds first.
            retry_payload = {**payload, "_attempts": attempts}
            enqueue(
                data_dir,
                retry_payload,
                priority=min(9999, 5000 + attempts * 100),
                dedupe_by_cache_key=False,
            )
            _write_heartbeat(
                data_dir,
                {
                    "last_run_ts_ms": int(time.time() * 1000),
                    "last_status": f"gen_error_retry_{attempts}",
                },
            )
            return {"status": "gen_error_retry", "filename": filename, "error": str(e)}
        # Exceeded retry budget — write to dead-letter queue.
        dead_letter_dir = os.path.join(data_dir, "precompute_dead_letter")
        os.makedirs(dead_letter_dir, exist_ok=True)
        dl_payload = {**payload, "_attempts": attempts, "_last_error": str(e)}
        with open(os.path.join(dead_letter_dir, filename), "w", encoding="utf-8") as f:
            json.dump(dl_payload, f, ensure_ascii=False)
        _write_heartbeat(
            data_dir,
            {"last_run_ts_ms": int(time.time() * 1000), "last_status": "gen_error_dead"},
        )
        return {"status": "gen_error_dead", "filename": filename, "error": str(e)}

    if cache_key:
        cluster_cache.write(data_dir, cache_key, generated)
    os.remove(job_path)
    _write_heartbeat(
        data_dir,
        {"last_run_ts_ms": int(time.time() * 1000), "last_status": "ok"},
    )
    return {"status": "ok", "filename": filename, "cache_key": cache_key}
