"""Append-only production attempts log (§1.5.3 frozen schema).

Each `/record` and `/evaluate` writes one JSONL line to
`production_attempts/YYYY-MM.jsonl`. The schema is frozen in Milestone A;
field additions are forward-compatible (default null), renames/removals
are forbidden (they are migrations).

File layout:
    data/production_attempts/2026-04.jsonl
    data/production_attempts/2026-05.jsonl
    ...
"""

from __future__ import annotations

import datetime
import json
import logging
import os
from typing import Any

logger = logging.getLogger(__name__)

REQUIRED_RECORD_FIELDS = frozenset(
    {
        "ts",
        "event",
        "user_id",
        "attempt_id",
        "session_id",
        "key",
        "prompt_id",
        "input_mode",
        "grade",
        "latency_ms",
        "utterance_ms",
        "had_scaffold",
        "attempt_number",
        "evaluation_source",
        "had_recovered_promotion",
    }
)

REQUIRED_EVALUATE_FIELDS = frozenset(
    {
        "ts",
        "event",
        "user_id",
        "attempt_id",
        "evaluation_id",
        "session_id",
        "key",
        "prompt_id",
        "input_mode",
        "grade",
        "latency_ms",
        "utterance_ms",
        "had_scaffold",
        "attempt_number",
        "evaluation_source",
        "had_recovered_promotion",
    }
)

VALID_EVENTS = frozenset({"record", "evaluate"})
VALID_INPUT_MODES = frozenset({"voice", "text"})


def _log_path(base_dir: str, ts: str | None = None) -> str:
    """Return the JSONL file path for the given timestamp's month.

    If ts is None, uses the current UTC month.
    """
    if ts:
        month_str = ts[:7]
    else:
        month_str = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m")
    return os.path.join(base_dir, f"{month_str}.jsonl")


def _previous_month_path(base_dir: str) -> str:
    """Return the JSONL file path for the previous month."""
    now = datetime.datetime.now(datetime.timezone.utc)
    first_of_month = now.replace(day=1)
    prev = first_of_month - datetime.timedelta(days=1)
    return os.path.join(base_dir, f"{prev.strftime('%Y-%m')}.jsonl")


def list_months(base_dir: str) -> list[str]:
    """Return available attempt-log months in ascending order."""
    if not os.path.isdir(base_dir):
        return []

    months: list[str] = []
    for name in os.listdir(base_dir):
        stem, ext = os.path.splitext(name)
        if ext == ".jsonl" and len(stem) == 7 and stem[4] == "-":
            months.append(stem)
    return sorted(months)


def validate_line(line: dict[str, Any]) -> list[str]:
    """Validate a single attempt line against the frozen schema.

    Returns a list of error strings (empty = valid).
    """
    errors: list[str] = []

    event = line.get("event")
    if event not in VALID_EVENTS:
        errors.append(f"invalid event: {event!r}")
        return errors

    required = REQUIRED_EVALUATE_FIELDS if event == "evaluate" else REQUIRED_RECORD_FIELDS
    missing = required - set(line.keys())
    if missing:
        errors.append(f"missing fields: {sorted(missing)}")

    if event == "evaluate" and "evaluation_id" not in line:
        errors.append("evaluate events must include evaluation_id")

    input_mode = line.get("input_mode")
    if input_mode is not None and input_mode not in VALID_INPUT_MODES:
        errors.append(f"invalid input_mode: {input_mode!r}")

    return errors


def append_line(base_dir: str, line: dict[str, Any]) -> str:
    """Append a validated line to the appropriate month's JSONL file.

    Returns the path of the file written to.
    Raises ValueError if the line fails schema validation.
    """
    errors = validate_line(line)
    if errors:
        raise ValueError(f"Invalid attempt line: {'; '.join(errors)}")

    os.makedirs(base_dir, exist_ok=True)
    path = _log_path(base_dir, line.get("ts"))

    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(line, ensure_ascii=False) + "\n")

    return path


def read_lines(
    base_dir: str,
    months: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Read all lines from the specified months (or current + previous).

    Each month is a string like "2026-04". If months is None, reads
    current and previous month.
    """
    if months is None:
        now = datetime.datetime.now(datetime.timezone.utc)
        current = now.strftime("%Y-%m")
        first_of_month = now.replace(day=1)
        prev = (first_of_month - datetime.timedelta(days=1)).strftime("%Y-%m")
        months = [prev, current]

    results: list[dict[str, Any]] = []
    for month in months:
        path = os.path.join(base_dir, f"{month}.jsonl")
        if not os.path.exists(path):
            continue
        with open(path, "r", encoding="utf-8") as f:
            for line_str in f:
                line_str = line_str.strip()
                if not line_str:
                    continue
                try:
                    results.append(json.loads(line_str))
                except json.JSONDecodeError:
                    logger.warning("Skipping malformed JSONL line in %s", path)
    return results


def read_lines_for_key(
    base_dir: str,
    key: str,
    months: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Read all attempt lines for a specific lexical unit key."""
    return [line for line in read_lines(base_dir, months) if line.get("key") == key]


def make_record_line(
    *,
    user_id: str,
    attempt_id: str,
    session_id: str,
    key: str,
    prompt_id: str,
    input_mode: str,
    grade: str | None,
    latency_ms: int | None,
    utterance_ms: int | None,
    had_scaffold: bool,
    attempt_number: int,
    evaluation_source: str,
    had_recovered_promotion: bool,
    evaluation_id: str | None = None,
    prompt_type: str | None = None,
    ts: str | None = None,
) -> dict[str, Any]:
    """Build a validated record event line."""
    line: dict[str, Any] = {
        "ts": ts or datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "event": "record",
        "user_id": user_id,
        "attempt_id": attempt_id,
        "session_id": session_id,
        "key": key,
        "prompt_id": prompt_id,
        "input_mode": input_mode,
        "grade": grade,
        "latency_ms": latency_ms,
        "utterance_ms": utterance_ms,
        "had_scaffold": had_scaffold,
        "attempt_number": attempt_number,
        "evaluation_source": evaluation_source,
        "had_recovered_promotion": had_recovered_promotion,
    }
    if evaluation_id is not None:
        line["evaluation_id"] = evaluation_id
    if prompt_type is not None:
        line["prompt_type"] = prompt_type
    return line


def make_evaluate_line(
    *,
    user_id: str,
    attempt_id: str,
    evaluation_id: str,
    session_id: str,
    key: str,
    prompt_id: str,
    input_mode: str,
    grade: str | None,
    latency_ms: int | None,
    utterance_ms: int | None,
    had_scaffold: bool,
    attempt_number: int | None,
    evaluation_source: str,
    had_recovered_promotion: bool,
    prompt_text: str | None = None,
    ts: str | None = None,
) -> dict[str, Any]:
    """Build a validated evaluate event line."""
    line = {
        "ts": ts or datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "event": "evaluate",
        "user_id": user_id,
        "attempt_id": attempt_id,
        "evaluation_id": evaluation_id,
        "session_id": session_id,
        "key": key,
        "prompt_id": prompt_id,
        "input_mode": input_mode,
        "grade": grade,
        "latency_ms": latency_ms,
        "utterance_ms": utterance_ms,
        "had_scaffold": had_scaffold,
        "attempt_number": attempt_number,
        "evaluation_source": evaluation_source,
        "had_recovered_promotion": had_recovered_promotion,
    }
    if prompt_text:
        line["prompt_text"] = prompt_text
    return line
