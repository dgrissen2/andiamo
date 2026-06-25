"""Business logic for POST /review/production/cluster (E.3, §16.3).

On hit: return cached cluster immediately (200).
On miss: enqueue precompute job and return 202 with anchor-first payload
so the client can start the session on anchor cards while the cluster
generates asynchronously.
"""

from __future__ import annotations

import logging
from typing import Any

import cluster_cache
import cluster_precompute
import production_content_generator

logger = logging.getLogger(__name__)

MAX_TARGET_WORDS = 3
MAX_TARGET_WORD_LEN = 80


def _validate_cluster(
    payload: dict[str, Any],
    *,
    cluster_type: str,
    target_words: list[str],
) -> dict[str, Any]:
    return production_content_generator.validate_cluster_payload_for_request(
        payload,
        cluster_type=cluster_type,
        target_words=target_words,
    )


def validate_request(data: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if not data.get("user_id"):
        errors.append("missing required field: user_id")
    target_words = data.get("target_words")
    if not isinstance(target_words, list) or not target_words:
        errors.append("target_words must be a non-empty list")
    elif not all(isinstance(w, str) and w for w in target_words):
        errors.append("target_words entries must be non-empty strings")
    else:
        if len(target_words) > MAX_TARGET_WORDS:
            errors.append(f"target_words must contain at most {MAX_TARGET_WORDS} entries")
        if any(len(w) > MAX_TARGET_WORD_LEN for w in target_words):
            errors.append(f"target_words entries must be <= {MAX_TARGET_WORD_LEN} chars")

    cluster_type = data.get("cluster_type", "production")
    if cluster_type not in ("production", "scenario", "guided"):
        errors.append(f"invalid cluster_type: {cluster_type!r}")

    extra = data.get("extra")
    if extra is not None and not isinstance(extra, dict):
        errors.append("extra must be a dict if provided")

    return errors


def process_cluster(
    data: dict[str, Any],
    *,
    data_dir: str,
    priority: int = cluster_precompute.DEFAULT_PRIORITY,
    generator: cluster_precompute.GeneratorFn | None = None,
    cost_check: cluster_precompute.CostCheckFn | None = None,
) -> dict[str, Any]:
    """Look up or enqueue a cluster.

    Returns dict with status_code and body. 200 on hit, 202 on miss-with-job-queued.
    """
    target_words: list[str] = list(data["target_words"])
    cluster_type: str = data.get("cluster_type", "production")
    extra: dict[str, Any] | None = data.get("extra")

    cache_key = cluster_cache.compute_key(
        target_words, cluster_type=cluster_type, extra=extra
    )

    cached = cluster_cache.read(data_dir, cache_key)
    if cached is not None:
        try:
            cached = _validate_cluster(
                cached,
                cluster_type=cluster_type,
                target_words=target_words,
            )
        except ValueError as e:
            logger.warning("Invalid cluster cache %s deleted: %s", cache_key, e)
            cluster_cache.delete(data_dir, cache_key)
        else:
            body: dict[str, Any] = {
                "status": "ready",
                "cache_key": cache_key,
                "cluster": cached,
            }
            return {"status_code": 200, "body": body}

    job_payload = {
        "cache_key": cache_key,
        "target_words": target_words,
        "cluster_type": cluster_type,
        "extra": extra,
        "user_id": data["user_id"],
    }

    if generator is not None:
        if cost_check is not None and not cost_check():
            return {
                "status_code": 402,
                "body": {"status": "budget_exceeded", "cache_key": cache_key},
            }
        try:
            generated = generator(job_payload)
            generated = _validate_cluster(
                generated,
                cluster_type=cluster_type,
                target_words=target_words,
            )
            cluster_cache.write(data_dir, cache_key, generated)
            return {
                "status_code": 200,
                "body": {
                    "status": "ready",
                    "cache_key": cache_key,
                    "cluster": generated,
                },
            }
        except Exception as e:
            logger.warning("Inline cluster generation failed for %s: %s", cache_key, e)

    cluster_precompute.enqueue(data_dir, job_payload, priority=priority)

    return {
        "status_code": 202,
        "body": {
            "status": "pending",
            "cache_key": cache_key,
            "cluster": None,
        },
    }
