"""Business logic for POST /review/production/record (§13.4, A.9).

Wires idempotency (§1.5.5), Recovered validation (§1.5.6),
production_attempts logging (§1.5.3), and SRS advancement (§15.2).
"""

from __future__ import annotations

import datetime
import logging
from typing import Any

import production_srs
import production_store
import vocab_store
from idempotency import IdempotencyStore

import production_attempts

logger = logging.getLogger(__name__)

VALID_VOICE_GRADES = {"fast", "good", "slow", "again"}
VALID_TEXT_GRADES = {"correct", "needs_work", "again"}
ALL_VALID_GRADES = VALID_VOICE_GRADES | VALID_TEXT_GRADES | {"recovered"}

REQUIRED_FIELDS = frozenset(
    {
        "attempt_id",
        "session_id",
        "key",
        "prompt_id",
        "grade",
        "input_mode",
        "attempt_number",
    }
)


def validate_request(data: dict[str, Any]) -> list[str]:
    """Validate the /record request payload. Returns list of errors."""
    errors: list[str] = []
    for field in REQUIRED_FIELDS:
        if not data.get(field):
            errors.append(f"missing required field: {field}")

    grade = data.get("grade", "")
    if grade and grade not in ALL_VALID_GRADES:
        errors.append(f"invalid grade: {grade!r}")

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

    return errors


def normalize_grade_for_input_mode(grade: str, input_mode: str) -> str:
    """Map cross-family evaluator grades into the grade family for input_mode."""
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


def _months_for_recovered_lookup(now: datetime.datetime) -> list[str]:
    """Return current and previous month YYYY-MM strings for cross-boundary lookup."""
    current = now.strftime("%Y-%m")
    first_of_month = now.replace(day=1)
    prev = (first_of_month - datetime.timedelta(days=1)).strftime("%Y-%m")
    return [prev, current]


def validate_recovered(
    grade: str,
    attempt_number: int,
    user_id: str,
    key: str,
    session_id: str,
    prompt_id: str,
    attempts_dir: str,
    now_iso: str | None = None,
) -> dict[str, Any] | None:
    """Validate Recovered grade per §1.5.6.

    Returns None if valid, or an error dict if invalid.

    `now_iso`: optional ISO timestamp used to compute the months scanned
    for the prior failed attempt. Defaults to current UTC time. Pass an
    explicit value when testing cross-month boundaries.
    """
    if grade != "recovered":
        return None

    if attempt_number != 2:
        return {
            "error": "RECOVERED_INVALID",
            "reason": "wrong_attempt_number",
        }

    if now_iso:
        now_dt = datetime.datetime.fromisoformat(now_iso.replace("Z", "+00:00"))
    else:
        now_dt = datetime.datetime.now(datetime.timezone.utc)
    months = _months_for_recovered_lookup(now_dt)
    lines = production_attempts.read_lines(attempts_dir, months=months)
    prior_fail = any(
        line.get("event") == "record"
        and line.get("user_id") == user_id
        and line.get("key") == key
        and line.get("session_id") == session_id
        and line.get("prompt_id") == prompt_id
        and line.get("attempt_number") == 1
        and line.get("grade") == "again"
        for line in lines
    )

    if not prior_fail:
        return {
            "error": "RECOVERED_INVALID",
            "reason": "no_matching_first_attempt_fail",
        }

    return None


def process_record(
    data: dict[str, Any],
    *,
    srs_path: str,
    lock_path: str,
    attempts_dir: str,
    idempotency_store: IdempotencyStore,
    user_id: str,
    now_iso: str | None = None,
    metrics_data_dir: str | None = None,
) -> dict[str, Any]:
    """Process a production record request.

    The entire check → SRS advance → commit sequence runs under a single
    idempotency flock to prevent TOCTOU races (ADR-004).

    Returns a dict with:
      - status_code: int
      - body: dict (JSON response)
    """
    now = now_iso or datetime.datetime.now(datetime.timezone.utc).isoformat()

    attempt_id = data["attempt_id"]
    session_id = data["session_id"]
    key = data["key"]
    prompt_id = data["prompt_id"]
    grade = normalize_grade_for_input_mode(data["grade"], data["input_mode"])
    input_mode = data["input_mode"]
    attempt_number = data["attempt_number"]
    latency_ms = data.get("latency_ms")
    utterance_ms = data.get("utterance_ms")
    had_scaffold = data.get("had_scaffold", False)
    evaluation_id = data.get("evaluation_id")
    prompt_type = data.get("prompt_type")

    with idempotency_store.hold_lock():
        # §1.5.5 idempotency check (raw — lock already held)
        verdict = idempotency_store.check_record_raw(
            attempt_id=attempt_id,
            user_id=user_id,
            key=key,
            session_id=session_id,
            attempt_number=attempt_number,
        )

        if not verdict["accepted"]:
            if verdict.get("cached_result"):
                body = dict(verdict["cached_result"])
                body["deduped"] = True
                return {"status_code": 200, "body": body}
            return {
                "status_code": verdict.get("status_code", 409),
                "body": {
                    "ok": False,
                    "deduped": True,
                    "reason": verdict.get("reason", "unknown"),
                },
            }

        # §1.5.6 Recovered validation
        recovered_err = validate_recovered(
            grade=grade,
            attempt_number=attempt_number,
            user_id=user_id,
            key=key,
            session_id=session_id,
            prompt_id=prompt_id,
            attempts_dir=attempts_dir,
            now_iso=now,
        )
        if recovered_err:
            if metrics_data_dir:
                try:
                    import analytics_metrics

                    analytics_metrics.increment_gate_c(
                        metrics_data_dir, "recovered_invalid_count"
                    )
                except Exception:
                    pass
            return {"status_code": 400, "body": recovered_err}

        # Look up the entry
        entry = production_store.read_entry_for_production(srs_path, key)
        if entry is None:
            return {
                "status_code": 404,
                "body": {"ok": False, "error": "word not found"},
            }

        # Advance production SRS
        ps = entry.get("production_srs", dict(vocab_store._DEFAULT_PRODUCTION_SRS))
        had_recovered_promotion = grade == "recovered"
        updated_ps = production_srs.update_on_production_review(ps, grade, now)

        # Persist SRS state (acquires vocab_store lock — different lock file, safe)
        production_store.write_production_state(srs_path, key, updated_ps, lock_path=lock_path)

        # G.1 §15.9: extend recognition SRS on production success.
        # Re-read the entry post-write to pick up updated_ps.status, then
        # write back the recognition fields if the trigger fires.
        try:
            entry_after = production_store.read_entry_for_production(srs_path, key)
            if entry_after is not None:
                before_interval = entry_after.get("interval_days")
                before_cc = entry_after.get("consecutive_correct")
                vocab_store.maybe_extend_recognition_on_production_success(
                    entry_after, grade, now
                )
                if (
                    entry_after.get("interval_days") != before_interval
                    or entry_after.get("consecutive_correct") != before_cc
                ):
                    vocab_store.update_recognition_fields(
                        srs_path,
                        key,
                        {
                            "interval_days": entry_after.get("interval_days"),
                            "consecutive_correct": entry_after.get("consecutive_correct"),
                            "next_review_at": entry_after.get("next_review_at"),
                        },
                        lock_path=lock_path,
                    )
        except Exception as e:
            logger.warning("§15.9 recognition extension failed for %s: %s", key, e)

        # Determine evaluation_source for strict drills
        evaluation_source = data.get("evaluation_source", "local")

        # Append to production_attempts log
        log_line = production_attempts.make_record_line(
            user_id=user_id,
            attempt_id=attempt_id,
            session_id=session_id,
            key=key,
            prompt_id=prompt_id,
            input_mode=input_mode,
            grade=grade,
            latency_ms=latency_ms,
            utterance_ms=utterance_ms,
            had_scaffold=had_scaffold,
            attempt_number=attempt_number,
            evaluation_source=evaluation_source,
            had_recovered_promotion=had_recovered_promotion,
            evaluation_id=evaluation_id,
            prompt_type=prompt_type,
            ts=now,
        )
        production_attempts.append_line(attempts_dir, log_line)

        # Build response
        result = {
            "ok": True,
            "deduped": False,
            "next_due_at": updated_ps.get("next_due_at"),
            "production_status": updated_ps.get("status"),
            "graduation_eligible": updated_ps.get("graduation_eligible", False),
        }

        # Commit to idempotency store (raw — lock already held)
        idempotency_store.commit_record_raw(
            attempt_id=attempt_id,
            user_id=user_id,
            key=key,
            session_id=session_id,
            attempt_number=attempt_number,
            result=result,
        )

    return {"status_code": 200, "body": result}
