"""Lazy production asset generation (§12.2, §17.2).

When a word first enters production, the LLM generates anchor sentences,
variations, difficulty, and priority_score. Assets are stored on the vocab
entry and reused — not regenerated every session.

Generation uses the shared OpenAI-backed production content generator. Stub
content is rejected before persistence.
"""

from __future__ import annotations

import datetime
import logging
from typing import Any

import cost_ledger as cost_mod
import production_content_generator
import production_store

logger = logging.getLogger(__name__)

ESTIMATED_COST_PER_GEN_USD = 0.002


def assets_are_ready(assets: Any) -> bool:
    """Return True only for production assets safe to show in Produce."""
    if not isinstance(assets, dict):
        return False
    if not production_content_generator.has_current_schema_version(assets):
        return False
    anchor_it = assets.get("anchor_sentence_it")
    anchor_en = assets.get("anchor_sentence_en")
    variations = assets.get("variations")
    if not isinstance(anchor_it, str) or not anchor_it.strip():
        return False
    if not isinstance(anchor_en, str) or not anchor_en.strip():
        return False
    if not isinstance(variations, list) or not variations:
        return False
    for variation in variations:
        if not isinstance(variation, dict):
            return False
        if not str(variation.get("prompt_en") or "").strip():
            return False
        if not str(variation.get("target_it") or "").strip():
            return False
    try:
        production_content_generator.validate_production_assets(assets)
    except ValueError:
        return False
    return True


def generate_if_missing(
    srs_path: str,
    key: str,
    ledger: cost_mod.CostLedger,
    settings: dict[str, Any] | None = None,
    lock_path: str | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Lazily generate production assets for a lexical unit.

    Returns a dict with:
      - "status": "complete" | "already_complete" | "budget_exceeded" | "not_found"
      - "assets": dict | None
      - "entry": dict | None (the full updated entry)

    Transitions generation_status: missing → pending → complete | failed.
    Persists priority_score (renamed from LLM's production_priority).
    """
    entry = production_store.read_entry_for_production(srs_path, key)
    if entry is None:
        return {"status": "not_found", "assets": None, "entry": None}

    gen_status = entry.get("generation_status", "missing")
    if gen_status == "complete" and assets_are_ready(entry.get("production_assets")) and not force:
        return {
            "status": "already_complete",
            "assets": entry.get("production_assets"),
            "entry": entry,
        }

    if gen_status == "pending" and not force:
        return {"status": "pending", "assets": None, "entry": entry}

    if not ledger.check_budget(ESTIMATED_COST_PER_GEN_USD):
        return {"status": "budget_exceeded", "assets": None, "entry": entry}

    production_store.update_entry_fields(
        srs_path,
        key,
        {
            "generation_status": "pending",
            "generation_requested_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        },
        lock_path=lock_path,
    )

    import analytics_metrics as _am

    metrics = _am.get_collector()
    metrics.increment("lazy_generation_total")

    try:
        assets = production_content_generator.generate_production_assets(entry, settings)
        assets["schema_version"] = (
            production_content_generator.PRODUCTION_CONTENT_SCHEMA_VERSION
        )

        priority_score = assets.pop("production_priority", None)
        if priority_score is None:
            priority_score = assets.get("priority_score")

        updates: dict[str, Any] = {
            "generation_status": "complete",
            "production_assets": assets,
        }
        if priority_score is not None:
            updates["priority_score"] = priority_score

        updated_entry = production_store.update_entry_fields(
            srs_path, key, updates, lock_path=lock_path
        )

        try:
            ledger.record_charge(
                ESTIMATED_COST_PER_GEN_USD,
                description=f"production_assets:{key}",
            )
        except cost_mod.BudgetExceededError:
            pass

        metrics.increment("lazy_generation_success")
        return {
            "status": "complete",
            "assets": assets,
            "entry": updated_entry,
        }

    except Exception:
        logger.exception("Failed to generate production assets for %s", key)
        production_store.update_entry_fields(
            srs_path, key, {"generation_status": "failed"}, lock_path=lock_path
        )
        return {"status": "failed", "assets": None, "entry": None}
