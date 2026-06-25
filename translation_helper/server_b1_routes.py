"""B1 priority route registration."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import b1_classifier
import vocab_store
from flask import jsonify, request


@dataclass(frozen=True)
class B1RouteDeps:
    srs_vocab_file: Callable[[], str]
    vocab_lock_file: Callable[[], str]
    filter_b1_words: Callable[[dict], list[dict]]
    classify_b1_priority: Callable[..., dict]
    audit_b1_batch_with_llm: Callable[[list[dict]], list[dict]]
    b1_classifier_model: Callable[[], str]
    manual_b1_metadata: Callable[[dict, str], dict]
    set_b1_second_pass_status: Callable[..., dict]
    b1_second_pass_lock: Any
    b1_second_pass_inflight: set[str]
    b1_payload: Callable[[dict | None], dict]
    internal_error_response: Callable[[str, Exception], Any]


def _priority_counts(rows: list[dict]) -> tuple[dict[str, int], dict[str, int]]:
    proposed_counts: dict[str, int] = {}
    current_counts: dict[str, int] = {}
    for row in rows:
        proposed_priority = str(row.get("proposed_priority") or "MISSING")
        current_priority = str(row.get("current_priority") or "MISSING")
        proposed_counts[proposed_priority] = proposed_counts.get(proposed_priority, 0) + 1
        current_counts[current_priority] = current_counts.get(current_priority, 0) + 1
    return proposed_counts, current_counts


def register_b1_routes(app: Any, deps: B1RouteDeps) -> None:
    """Register B1 priority review routes."""

    @app.route("/srs/b1/preview", methods=["POST"])
    def preview_b1_priority():
        """Preview B1 exam-priority metadata for selected SRS words without writing."""
        data = request.json or {}
        force_reclassify = bool(data.get("force_reclassify"))

        try:
            words = deps.filter_b1_words(data)
            classifications = [
                deps.classify_b1_priority(word, force_reclassify=force_reclassify)
                for word in words
            ]
            b1_practice_count = sum(
                1
                for item in classifications
                if item["b1_metadata"].get("priority") in {"B1_CORE", "B1_PLUS"}
            )
            b1_na_count = sum(
                1
                for item in classifications
                if item["b1_metadata"].get("priority") == "B1_NA"
            )
            return jsonify(
                {
                    "batch_id": str(uuid.uuid4()),
                    "count": len(classifications),
                    "high_priority_count": b1_practice_count,
                    "b1_practice_count": b1_practice_count,
                    "b1_na_count": b1_na_count,
                    "classifications": classifications,
                }
            )
        except Exception as e:
            return deps.internal_error_response("Error previewing B1 priority", e)

    @app.route("/srs/b1/audit", methods=["POST"])
    def audit_b1_priority():
        """Dry-run B1 audit that ignores existing labels and writes nothing."""
        data = request.json or {}

        try:
            words = deps.filter_b1_words(data)
            audit_rows = [b1_classifier.audit_word(word) for word in words]
            changed_count = sum(1 for row in audit_rows if row.get("changed"))
            proposed_counts, current_counts = _priority_counts(audit_rows)
            return jsonify(
                {
                    "batch_id": str(uuid.uuid4()),
                    "dry_run": True,
                    "classification_basis": b1_classifier.B1_CLASSIFICATION_BASIS,
                    "count": len(audit_rows),
                    "changed_count": changed_count,
                    "current_counts": current_counts,
                    "proposed_counts": proposed_counts,
                    "rows": audit_rows,
                }
            )
        except Exception as e:
            return deps.internal_error_response("Error auditing B1 priority", e)

    @app.route("/srs/b1/audit/llm", methods=["POST"])
    def audit_b1_priority_llm():
        """Dry-run B1 audit using Groq to answer the exam-likelihood question."""
        data = request.json or {}
        batch_size = int(data.get("batch_size") or 25)
        if batch_size < 1 or batch_size > 50:
            return jsonify({"error": "batch_size must be between 1 and 50"}), 400

        try:
            words = deps.filter_b1_words(data)
            audit_rows: list[dict] = []
            for start in range(0, len(words), batch_size):
                audit_rows.extend(deps.audit_b1_batch_with_llm(words[start : start + batch_size]))
            changed_count = sum(1 for row in audit_rows if row.get("changed"))
            proposed_counts, current_counts = _priority_counts(audit_rows)
            return jsonify(
                {
                    "batch_id": str(uuid.uuid4()),
                    "dry_run": True,
                    "audit_mode": "llm_exam_likelihood",
                    "provider": "groq",
                    "model": deps.b1_classifier_model(),
                    "question": (
                        "Is this likely to be useful on a B1 Italian exam, or is it too "
                        "obscure, malformed, literary, or specialized?"
                    ),
                    "classification_basis": b1_classifier.B1_CLASSIFICATION_BASIS,
                    "count": len(audit_rows),
                    "changed_count": changed_count,
                    "current_counts": current_counts,
                    "proposed_counts": proposed_counts,
                    "rows": audit_rows,
                }
            )
        except Exception as e:
            return deps.internal_error_response("Error auditing B1 priority with LLM", e)

    @app.route("/srs/b1/apply", methods=["POST"])
    def apply_b1_priority():
        """Apply reviewed B1_CORE/B1_PLUS/B1_NA metadata to existing SRS entries."""
        data = request.json or {}
        classifications = data.get("classifications", [])
        if not isinstance(classifications, list):
            return jsonify({"error": "classifications must be a list"}), 400

        try:
            result = vocab_store.apply_b1_metadata(
                deps.srs_vocab_file(),
                classifications,
                lock_path=deps.vocab_lock_file(),
            )
            return jsonify(
                {
                    "applied_count": len(result["applied"]),
                    "skipped_count": len(result["skipped"]),
                    **result,
                }
            )
        except Exception as e:
            return deps.internal_error_response("Error applying B1 priority", e)

    @app.route("/srs/b1/mark", methods=["POST"])
    def mark_b1_priority():
        """Apply one manual B1_CORE/B1_PLUS/B1_NA override from the capture webapp."""
        data = request.json or {}
        canonical_key = (data.get("canonical_key") or "").strip()
        priority = (data.get("priority") or "").strip().upper()
        if not canonical_key:
            return jsonify({"error": "canonical_key required"}), 400
        if priority not in {"B1_CORE", "B1_PLUS", "B1_NA"}:
            return jsonify({"error": "priority must be B1_CORE, B1_PLUS, or B1_NA"}), 400

        try:
            store = vocab_store._read_srs_file(deps.srs_vocab_file())
            entry = store.get(canonical_key)
            if entry is None:
                return jsonify({"error": "Word not found"}), 404

            metadata = deps.manual_b1_metadata(entry, priority)
            result = vocab_store.apply_b1_metadata(
                deps.srs_vocab_file(),
                [{"canonical_key": canonical_key, "b1_metadata": metadata}],
                lock_path=deps.vocab_lock_file(),
            )
            if not result["applied"]:
                return jsonify({"error": "Word not found"}), 404

            deps.set_b1_second_pass_status(canonical_key, "manual_override")
            with deps.b1_second_pass_lock:
                deps.b1_second_pass_inflight.discard(canonical_key)
            updated = vocab_store._read_srs_file(deps.srs_vocab_file()).get(canonical_key, {})
            return jsonify(
                {
                    "status": "updated",
                    "canonical_key": canonical_key,
                    "priority": updated.get("priority"),
                    "b1_metadata": deps.b1_payload(updated),
                }
            )
        except Exception as e:
            return deps.internal_error_response("Error marking B1 priority", e)
