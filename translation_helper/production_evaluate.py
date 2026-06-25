"""Business logic for POST /review/production/evaluate (§13.5, D.3).

Wires §1.5.5 evaluate-side idempotency, per-user-day cost ledger
(D.2), §12.5 LLM evaluator response validation (D.1), and
production_attempts JSONL append.

Flow:
    1. Validate request schema.
    2. check_evaluate(evaluation_id) — return cached if dedup hit.
    3. pre_charge(user_id, projected_usd) — reserve budget, raise 402 on cap.
    4. Call LLM (injected provider).
    5. Validate LLM response via llm_evaluator.parse_llm_response.
    6. settle(charge_id, actual_usd) on success / refund on any failure.
    7. Append `event=evaluate` line to production_attempts.
    8. commit_evaluate(evaluation_id, result).
"""

from __future__ import annotations

import datetime
import logging
from typing import Any, Callable

import cost_ledger
import llm_evaluator
from idempotency import IdempotencyStore
from pydantic import ValidationError

import production_attempts

logger = logging.getLogger(__name__)

REQUIRED_FIELDS = frozenset(
    {
        "user_id",
        "session_id",
        "attempt_id",
        "evaluation_id",
        "key",
        "prompt_id",
        "attempt_number",
        "input_mode",
        "user_answer",
        "target_it",
    }
)
REQUIRED_CONTEXT_ARRAY_FIELDS = ("active_tenses", "tagged_words")
MAX_PROMPT_TEXT_CHARS = 500
MAX_TARGET_IT_CHARS = 500
MAX_USER_ANSWER_CHARS = 1000
MAX_CONTEXT_ITEMS = 20
MAX_CONTEXT_ITEM_CHARS = 80


def _validate_string_list(
    data: dict[str, Any], field: str, errors: list[str]
) -> None:
    if field not in data:
        errors.append(f"missing required field: {field}")
        return

    value = data.get(field)
    if not isinstance(value, list) or any(
        isinstance(item, bool) or not isinstance(item, str) for item in value
    ):
        errors.append(f"{field} must be a list of strings")
        return

    if len(value) > MAX_CONTEXT_ITEMS:
        errors.append(f"{field} must contain at most {MAX_CONTEXT_ITEMS} items")
    if any(len(item) > MAX_CONTEXT_ITEM_CHARS for item in value):
        errors.append(
            f"{field} items must be at most {MAX_CONTEXT_ITEM_CHARS} characters"
        )


def validate_request(data: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    for field in REQUIRED_FIELDS:
        if not data.get(field):
            errors.append(f"missing required field: {field}")

    for field in REQUIRED_CONTEXT_ARRAY_FIELDS:
        _validate_string_list(data, field, errors)

    target_it = data.get("target_it")
    if target_it and not isinstance(target_it, str):
        errors.append("target_it must be a string")
    elif isinstance(target_it, str) and len(target_it) > MAX_TARGET_IT_CHARS:
        errors.append(f"target_it must be at most {MAX_TARGET_IT_CHARS} characters")

    user_answer = data.get("user_answer")
    if user_answer and not isinstance(user_answer, str):
        errors.append("user_answer must be a string")
    elif isinstance(user_answer, str) and len(user_answer) > MAX_USER_ANSWER_CHARS:
        errors.append(
            f"user_answer must be at most {MAX_USER_ANSWER_CHARS} characters"
        )

    input_mode = data.get("input_mode", "")
    if input_mode and input_mode not in ("voice", "text"):
        errors.append(f"invalid input_mode: {input_mode!r}")

    attempt_number = data.get("attempt_number")
    if attempt_number is not None and (
        isinstance(attempt_number, bool)
        or not isinstance(attempt_number, int)
        or attempt_number < 1
    ):
        errors.append("attempt_number must be a positive integer")

    prompt_text = data.get("prompt_text")
    if prompt_text is not None:
        if not isinstance(prompt_text, str):
            errors.append("prompt_text must be a string")
        elif len(prompt_text) > MAX_PROMPT_TEXT_CHARS:
            errors.append(f"prompt_text must be at most {MAX_PROMPT_TEXT_CHARS} characters")

    return errors


LLMCallable = Callable[[dict[str, Any]], tuple[dict[str, Any] | str | bytes, float]]
"""Signature: (request_payload) -> (raw_response, actual_cost_usd)."""


class _EvaluatorCostError(Exception):
    """Validation/provider failure after one or more paid provider calls."""

    def __init__(self, message: str, cost_usd: float, *, public_error: str) -> None:
        super().__init__(message)
        self.cost_usd = cost_usd
        self.public_error = public_error


def normalize_grade_for_input_mode(grade: str, input_mode: str) -> str:
    """Normalize evaluator grades into the grade family accepted by /record."""
    if input_mode == "text":
        return {
            "fast": "correct",
            "good": "correct",
            "slow": "needs_work",
        }.get(grade, grade)
    if input_mode == "voice":
        return {
            "correct": "good",
            "needs_work": "slow",
        }.get(grade, grade)
    return grade


def _normalized_text(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(value.strip().casefold().split())


def _clean_corrected_target(
    corrected_target: str | None,
    *,
    target_it: Any,
    user_answer: Any,
) -> str | None:
    if corrected_target is None:
        return None

    correction_norm = _normalized_text(corrected_target)
    if not correction_norm:
        return None

    target_norm = _normalized_text(target_it)
    user_norm = _normalized_text(user_answer)
    if target_norm and correction_norm == target_norm and correction_norm != user_norm:
        return None

    return corrected_target


def _raw_preview(raw: Any, limit: int = 1000) -> str:
    text = repr(raw)
    if len(text) <= limit:
        return text
    return f"{text[:limit]}...<truncated>"


def _call_and_parse_with_repair(
    data: dict[str, Any],
    llm_call: LLMCallable,
) -> tuple[llm_evaluator.LLMEvaluation, float]:
    raw_response, actual_cost_usd = llm_call(data)
    try:
        return llm_evaluator.parse_llm_response_resilient(raw_response), actual_cost_usd
    except (ValidationError, ValueError, KeyError, TypeError) as first_error:
        logger.warning(
            "Evaluator response invalid; retrying once: error=%s raw=%s",
            first_error,
            _raw_preview(raw_response),
        )

        repair_payload = dict(data)
        repair_payload["_repair"] = {
            "invalid_response": True,
            "error": str(first_error),
            "raw_response": _raw_preview(raw_response),
        }

        try:
            repaired_response, repair_cost_usd = llm_call(repair_payload)
        except Exception as repair_call_error:
            raise _EvaluatorCostError(
                str(repair_call_error),
                actual_cost_usd,
                public_error="llm_call_failed",
            ) from first_error

        try:
            evaluation = llm_evaluator.parse_llm_response_resilient(repaired_response)
        except (ValidationError, ValueError, KeyError, TypeError) as second_error:
            total_cost_usd = actual_cost_usd + repair_cost_usd
            logger.error(
                "Evaluator validation failed after repair: first_error=%s "
                "second_error=%s repaired_raw=%s",
                first_error,
                second_error,
                _raw_preview(repaired_response),
            )
            raise _EvaluatorCostError(
                str(second_error),
                total_cost_usd,
                public_error="evaluator_invalid_response",
            ) from first_error

        total_cost_usd = actual_cost_usd + repair_cost_usd
        logger.info("Evaluator repair succeeded; charging both provider calls")
        return evaluation, total_cost_usd


def process_evaluate(
    data: dict[str, Any],
    *,
    attempts_dir: str,
    idempotency_store: IdempotencyStore,
    ledger: cost_ledger.CostLedger,
    llm_call: LLMCallable,
    projected_cost_usd: float = 0.01,
    now_iso: str | None = None,
) -> dict[str, Any]:
    """Process a /evaluate request. Returns dict with status_code, body."""
    now = now_iso or datetime.datetime.now(datetime.timezone.utc).isoformat()

    user_id = data["user_id"]
    evaluation_id = data["evaluation_id"]
    attempt_id = data["attempt_id"]
    session_id = data["session_id"]
    key = data["key"]
    prompt_id = data["prompt_id"]
    attempt_number = data["attempt_number"]
    input_mode = data["input_mode"]
    prompt_text = data.get("prompt_text")

    # §1.5.5 idempotency on evaluation_id. Claim before any side effects so
    # concurrent duplicates cannot double-spend or double-log.
    verdict = idempotency_store.claim_evaluate(evaluation_id)
    if not verdict["accepted"]:
        cached = verdict.get("cached_result")
        if cached:
            cached_body: dict[str, Any] = dict(cached)
            cached_body["deduped"] = True
            return {"status_code": 200, "body": cached_body}
        return {
            "status_code": verdict.get("status_code", 202),
            "body": {
                "ok": False,
                "deduped": True,
                "status": verdict.get("reason", "in_progress"),
            },
        }

    # Pre-charge
    try:
        charge_id = ledger.pre_charge(
            user_id, projected_cost_usd, description=f"evaluate:{key}"
        )
    except cost_ledger.BudgetExceededError as e:
        idempotency_store.release_evaluate(evaluation_id)
        return {
            "status_code": 402,
            "body": {
                "ok": False,
                "error": "LLM_BUDGET_EXCEEDED",
                "message": str(e),
            },
        }

    # Call LLM, parse response
    try:
        evaluation, actual_cost_usd = _call_and_parse_with_repair(data, llm_call)
        normalized_grade = normalize_grade_for_input_mode(evaluation.grade, input_mode)
        corrected_target = _clean_corrected_target(
            evaluation.corrected_target,
            target_it=data.get("target_it"),
            user_answer=data.get("user_answer"),
        )
    except _EvaluatorCostError as e:
        try:
            ledger.settle(user_id, charge_id, e.cost_usd)
        except Exception as settle_error:
            logger.error("Ledger settle failed after evaluator failure: %s", settle_error)
        idempotency_store.release_evaluate(evaluation_id)
        logger.error("Evaluator failed after paid provider call(s): %s", e)
        return {
            "status_code": 502,
            "body": {"ok": False, "error": e.public_error},
        }
    except (ValidationError, ValueError, KeyError, TypeError) as e:
        ledger.refund(user_id, charge_id)
        idempotency_store.release_evaluate(evaluation_id)
        logger.error("Evaluator validation failed: %s", e)
        return {
            "status_code": 502,
            "body": {"ok": False, "error": "evaluator_invalid_response"},
        }
    except Exception as e:
        ledger.refund(user_id, charge_id)
        idempotency_store.release_evaluate(evaluation_id)
        logger.error("LLM call failed: %s", e)
        return {
            "status_code": 502,
            "body": {"ok": False, "error": "llm_call_failed"},
        }

    # Settle ledger with actual cost
    try:
        ledger.settle(user_id, charge_id, actual_cost_usd)
    except Exception as e:
        logger.error("Ledger settle failed (post-LLM): %s", e)

    # Append evaluate line to JSONL
    log_line = production_attempts.make_evaluate_line(
        user_id=user_id,
        attempt_id=attempt_id,
        evaluation_id=evaluation_id,
        session_id=session_id,
        key=key,
        prompt_id=prompt_id,
        input_mode=input_mode,
        prompt_text=prompt_text,
        grade=normalized_grade,
        latency_ms=data.get("latency_ms"),
        utterance_ms=data.get("utterance_ms"),
        had_scaffold=data.get("had_scaffold", False),
        attempt_number=attempt_number,
        evaluation_source="llm",
        had_recovered_promotion=False,
        ts=now,
    )
    production_attempts.append_line(attempts_dir, log_line)

    body: dict[str, Any] = {
        "ok": True,
        "deduped": False,
        "evaluation_id": evaluation_id,
        "evaluation_source": "llm",
        "is_valid_italian": evaluation.is_valid_italian,
        "meaning_match": evaluation.meaning_match,
        "grade": normalized_grade,
        "feedback": evaluation.feedback,
        "corrected_target": corrected_target,
        "actual_cost_usd": actual_cost_usd,
    }

    idempotency_store.commit_evaluate(evaluation_id, result=body)

    return {"status_code": 200, "body": body}
