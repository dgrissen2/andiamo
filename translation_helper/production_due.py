"""Business logic for GET /review/production/due and GET /card (§13.2, §13.3, A.10).

Due endpoint returns words eligible and due for production review.
Card endpoint returns production-ready payload with lazy generation.
"""

from __future__ import annotations

import datetime
from typing import Any

import production_assets
import production_eligibility
import vocab_store


def _now_utc() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def get_due_words(
    srs_path: str,
    now_iso: str | None = None,
    b1_priorities: list[str] | None = None,
) -> dict[str, Any]:
    """Return words due for production review (§13.2).

    Returns dict with:
      - due: list of due word summaries
      - counts: {new, review, again}
    """
    now = now_iso or _now_utc().isoformat()
    store = vocab_store._read_srs_file(srs_path)
    priority_filter = vocab_store.normalize_b1_priority_filter(b1_priorities)

    due: list[dict[str, Any]] = []
    counts = {"new": 0, "review": 0, "again": 0}

    for key, entry in store.items():
        if not isinstance(entry, dict):
            continue
        if not vocab_store.matches_b1_priority_filter(entry, priority_filter):
            continue
        if not production_eligibility.is_eligible(entry):
            continue

        ps = entry.get("production_srs", {})
        status = ps.get("status", "new")
        next_due_at = ps.get("next_due_at")

        if status == "new":
            counts["new"] += 1
            due.append(_make_due_item(key, entry, status, "new eligible word"))
        elif status == "weak":
            counts["again"] += 1
            due.append(_make_due_item(key, entry, status, "needs review (weak)"))
        elif next_due_at and next_due_at <= now:
            counts["review"] += 1
            due.append(_make_due_item(key, entry, status, "scheduled review"))
        elif status == "mastered":
            pass
        elif status == "deferred":
            pass

    due.sort(key=_due_sort_key)
    return {"due": due, "counts": counts}


def _make_due_item(
    key: str,
    entry: dict[str, Any],
    status: str,
    due_reason: str,
) -> dict[str, Any]:
    ps = entry.get("production_srs") or {}
    return {
        "key": key,
        "translation": entry.get("translation", ""),
        "priority": vocab_store.entry_b1_priority(entry),
        "production_status": status,
        "due_reason": due_reason,
        # Fields consumed by app/services/sessionPriority.js (E.7 fix).
        "next_due_at": ps.get("next_due_at"),
        "production_srs": {
            "consecutive_correct": ps.get("consecutive_correct", 0),
            "interval_days": ps.get("interval_days"),
            "last_grade": ps.get("last_grade"),
        },
        "b1_category": entry.get("b1_category"),
        "cluster_id": entry.get("cluster_id") or entry.get("b1_category"),
    }


_STATUS_ORDER = {"weak": 0, "new": 1, "good": 2, "fast": 3}
_PENDING_STALE_SECONDS = 10 * 60


def _due_sort_key(item: dict[str, Any]) -> tuple[int, str]:
    return (_STATUS_ORDER.get(item["production_status"], 9), item["key"])


def _pending_is_stale(entry: dict[str, Any]) -> bool:
    requested_at = entry.get("generation_requested_at")
    if not requested_at:
        return True
    try:
        requested_dt = datetime.datetime.fromisoformat(requested_at)
    except ValueError:
        return True
    if requested_dt.tzinfo is None:
        requested_dt = requested_dt.replace(tzinfo=datetime.timezone.utc)
    age = _now_utc() - requested_dt
    return age.total_seconds() > _PENDING_STALE_SECONDS


def get_card(
    srs_path: str,
    key: str,
    lock_path: str,
    ledger: Any,
    settings: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return production card payload (§13.3).

    If generation_status is "missing", triggers lazy generation.
    Returns 202-style response while generation is pending.
    """
    entry = vocab_store._read_srs_file(srs_path).get(key)
    if entry is None:
        return {
            "status_code": 404,
            "body": {"error": "word not found"},
        }

    gen_status = entry.get("generation_status", "missing")
    assets = entry.get("production_assets", {})
    assets_ready = production_assets.assets_are_ready(assets)

    should_generate = (
        gen_status in ("missing", "failed")
        or (gen_status == "complete" and not assets_ready)
        or (gen_status == "pending" and not assets_ready and _pending_is_stale(entry))
    )

    if should_generate:
        gen_result = production_assets.generate_if_missing(
            srs_path=srs_path,
            key=key,
            ledger=ledger,
            settings=settings,
            lock_path=lock_path,
            force=gen_status in ("failed", "complete", "pending"),
        )
        if gen_result["status"] == "complete":
            entry = vocab_store._read_srs_file(srs_path).get(key, entry)
            gen_status = "complete"
            assets = entry.get("production_assets", {})
            assets_ready = production_assets.assets_are_ready(assets)
        elif gen_result["status"] == "budget_exceeded":
            return {
                "status_code": 402,
                "body": {"error": "LLM_BUDGET_EXCEEDED", "generation_status": "missing"},
            }
        else:
            gen_status = gen_result["status"]

    body = {
        "key": key,
        "translation": entry.get("translation", ""),
        "anchor_sentence": assets.get("anchor_sentence_it"),
        "anchor_sentence_en": assets.get("anchor_sentence_en"),
        "production_prompts": assets.get("variations", []),
        "generation_status": gen_status,
        "ready": assets_ready and gen_status == "complete",
    }

    if gen_status in ("pending", "missing", "failed") or not body["ready"]:
        return {"status_code": 202, "body": body}

    return {"status_code": 200, "body": body}
