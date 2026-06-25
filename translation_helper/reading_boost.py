"""Reading Boost flow (§13.7, F.2).

Renders a short reading + comprehension + production followup before a new
scenario cluster. The Reading Boost payload is cached by sha256 of
(target_words sorted, level, category, active_tenses sorted) — same key
shape as a cluster cache_key (§1.5.4) but cluster_type='reading_boost'.

The /review/reading-boost endpoint:
  - Validates request (target_words, level, category, active_tenses).
  - Computes scenario_cluster_id (used by clients to match against clusters_seen).
  - Returns cached Reading Boost on hit, or enqueues precompute and returns 202.
  - On record-completion (separate POST), client calls
    /user/<user_id>/clusters-seen to mark the cluster_id as seen.
"""

from __future__ import annotations

import logging
from typing import Any

import cluster_cache
import cluster_precompute
import production_content_generator

logger = logging.getLogger(__name__)

VALID_LEVELS = frozenset({"A1", "A2", "B1", "B2"})
MAX_TARGET_WORDS = 8
MAX_TARGET_WORD_LEN = 80
MAX_CATEGORY_LEN = 80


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

    level = data.get("level", "B1")
    if level not in VALID_LEVELS:
        errors.append(f"invalid level: {level!r}")

    category = data.get("category")
    if not isinstance(category, str) or not category:
        errors.append("category must be a non-empty string")
    elif len(category) > MAX_CATEGORY_LEN:
        errors.append(f"category must be <= {MAX_CATEGORY_LEN} chars")

    active_tenses = data.get("active_tenses", [])
    if not isinstance(active_tenses, list):
        errors.append("active_tenses must be a list")
    elif not all(isinstance(t, str) for t in active_tenses):
        errors.append("active_tenses entries must be strings")

    return errors


def compute_scenario_cluster_id(
    target_words: list[str],
    level: str,
    category: str,
    active_tenses: list[str],
) -> str:
    """Compute scenario_cluster_id used by clusters_seen + clients (F.4)."""
    return cluster_cache.compute_key(
        target_words,
        cluster_type="reading_boost",
        extra={
            "level": level,
            "category": category,
            "active_tenses": sorted(active_tenses),
        },
    )


def process_reading_boost(
    data: dict[str, Any],
    *,
    data_dir: str,
    generator: cluster_precompute.GeneratorFn | None = None,
    cost_check: cluster_precompute.CostCheckFn | None = None,
) -> dict[str, Any]:
    """Lookup or enqueue a Reading Boost payload."""
    target_words: list[str] = list(data["target_words"])
    level: str = data.get("level", "B1")
    category: str = data["category"]
    active_tenses: list[str] = list(data.get("active_tenses", []))

    cluster_id = compute_scenario_cluster_id(
        target_words, level, category, active_tenses
    )

    cached = cluster_cache.read(data_dir, cluster_id)
    if cached is not None:
        try:
            cached = production_content_generator.validate_cluster_payload_for_request(
                cached,
                cluster_type="reading_boost",
                target_words=target_words,
            )
        except ValueError as e:
            logger.warning("Invalid Reading Boost cache %s deleted: %s", cluster_id, e)
            cluster_cache.delete(data_dir, cluster_id)
        else:
            return {
                "status_code": 200,
                "body": {
                    "status": "ready",
                    "scenario_cluster_id": cluster_id,
                    "reading_boost": cached,
                },
            }

    payload = {
        "cache_key": cluster_id,
        "target_words": target_words,
        "cluster_type": "reading_boost",
        "level": level,
        "category": category,
        "active_tenses": active_tenses,
        "user_id": data["user_id"],
        "extra": {
            "category": category,
            "level": level,
            "active_tenses": active_tenses,
        },
    }

    if generator is not None:
        if cost_check is not None and not cost_check():
            return {
                "status_code": 402,
                "body": {"status": "budget_exceeded", "scenario_cluster_id": cluster_id},
            }
        try:
            generated = generator(payload)
            generated = production_content_generator.validate_cluster_payload_for_request(
                generated,
                cluster_type="reading_boost",
                target_words=target_words,
            )
            cluster_cache.write(data_dir, cluster_id, generated)
            return {
                "status_code": 200,
                "body": {
                    "status": "ready",
                    "scenario_cluster_id": cluster_id,
                    "reading_boost": generated,
                },
            }
        except Exception as e:
            logger.warning("Inline Reading Boost generation failed for %s: %s", cluster_id, e)

    cluster_precompute.enqueue(data_dir, payload, priority=2000)

    return {
        "status_code": 202,
        "body": {
            "status": "pending",
            "scenario_cluster_id": cluster_id,
            "reading_boost": None,
        },
    }
