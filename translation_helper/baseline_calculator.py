"""Latency baseline calculator for production fatigue detection (§15.3).

Computes 30-day rolling-mean latency per input_mode from production_attempts JSONL.
Used by the client's session fatigue logic to detect degraded performance vs.
the user's personal baseline.

Until a user has accumulated >=20 valid latency measurements for a given input_mode,
the calculator returns a global default baseline so early-session fatigue detection
remains stable. Null/zero/negative latencies are filtered.
"""

from __future__ import annotations

import datetime
import logging
from typing import Any

import production_attempts

logger = logging.getLogger(__name__)

DEFAULT_BASELINE_VOICE_MS = 3000
DEFAULT_BASELINE_TEXT_MS = 5000
MIN_MEASUREMENTS = 20
WINDOW_DAYS = 30


def _months_for_window(now: datetime.datetime, days: int) -> list[str]:
    """Return list of YYYY-MM strings covering the lookback window."""
    earliest = now - datetime.timedelta(days=days)
    months: list[str] = []
    cursor = earliest.replace(day=1)
    while cursor <= now:
        months.append(cursor.strftime("%Y-%m"))
        if cursor.month == 12:
            cursor = cursor.replace(year=cursor.year + 1, month=1)
        else:
            cursor = cursor.replace(month=cursor.month + 1)
    return months


def _parse_ts(ts: Any) -> datetime.datetime | None:
    if not isinstance(ts, str):
        return None
    try:
        return datetime.datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None


def _is_valid_latency(value: Any) -> bool:
    if not isinstance(value, (int, float)):
        return False
    if isinstance(value, bool):
        return False
    if value <= 0:
        return False
    return True


def _default_for(input_mode: str) -> int:
    if input_mode == "voice":
        return DEFAULT_BASELINE_VOICE_MS
    return DEFAULT_BASELINE_TEXT_MS


def compute_baseline(
    attempts_dir: str,
    user_id: str,
    input_mode: str,
    *,
    now: datetime.datetime | None = None,
) -> dict[str, Any]:
    """Compute baseline latency for a user/input_mode pair.

    Returns dict with keys:
        baseline_ms: int — rolling mean (or global default)
        sample_size: int — number of valid measurements used
        is_default: bool — True if the global default was returned
        input_mode: str
        window_days: int

    Args:
        attempts_dir: Directory containing YYYY-MM.jsonl files.
        user_id: User identifier to filter attempts.
        input_mode: Either "voice" or "text".
        now: Override for current time (testing). Defaults to UTC now.
    """
    if input_mode not in ("voice", "text"):
        raise ValueError(f"invalid input_mode: {input_mode!r}")

    if now is None:
        now = datetime.datetime.now(datetime.timezone.utc)

    months = _months_for_window(now, WINDOW_DAYS)
    lines = production_attempts.read_lines(attempts_dir, months=months)

    cutoff = now - datetime.timedelta(days=WINDOW_DAYS)
    latencies: list[int] = []
    for line in lines:
        if line.get("user_id") != user_id:
            continue
        if line.get("input_mode") != input_mode:
            continue
        latency = line.get("latency_ms")
        if not _is_valid_latency(latency):
            continue
        ts = _parse_ts(line.get("ts"))
        if ts is None or ts < cutoff:
            continue
        assert isinstance(latency, (int, float)) and not isinstance(latency, bool)
        latencies.append(int(latency))

    sample_size = len(latencies)
    if sample_size < MIN_MEASUREMENTS:
        return {
            "baseline_ms": _default_for(input_mode),
            "sample_size": sample_size,
            "is_default": True,
            "input_mode": input_mode,
            "window_days": WINDOW_DAYS,
        }

    mean_ms = sum(latencies) / sample_size
    return {
        "baseline_ms": int(round(mean_ms)),
        "sample_size": sample_size,
        "is_default": False,
        "input_mode": input_mode,
        "window_days": WINDOW_DAYS,
    }
