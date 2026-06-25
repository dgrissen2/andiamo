"""Production SRS engine (§15.2–§15.9, ADR-003).

SM-2-based spaced repetition for production drills. Separate from
the recognition SRS in srs.py — production state lives at
`production_srs.*` nested within vocab entries.
"""

from __future__ import annotations

import datetime
from typing import Any
from zoneinfo import ZoneInfo

# §15.2 — grade normalization into SRS quality (q)
Q_GRADE_MAP: dict[str, int] = {
    # Voice grades
    "fast": 5,
    "good": 4,
    "slow": 3,
    "again": 1,
    # Text grades
    "correct": 4,
    "needs_work": 3,
    # App-internal
    "recovered": 2,
}

MIN_EASE = 1.3
DEFAULT_EASE = 2.5
AGAIN_EASE_PENALTY = 0.2


def _now_utc() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def _different_calendar_days(
    ts1: str | None,
    ts2: str | None,
    user_timezone: str = "UTC",
) -> bool:
    """Check if two ISO timestamps fall on different calendar days in user tz."""
    if not ts1 or not ts2:
        return True
    try:
        tz = ZoneInfo(user_timezone)
    except (KeyError, Exception):
        tz = ZoneInfo("UTC")
    dt1 = datetime.datetime.fromisoformat(ts1).astimezone(tz).date()
    dt2 = datetime.datetime.fromisoformat(ts2).astimezone(tz).date()
    return dt1 != dt2


def _days_between(
    ts1: str | None,
    ts2: str | None,
    user_timezone: str = "UTC",
) -> int:
    """Count calendar days between two ISO timestamps in user tz."""
    if not ts1 or not ts2:
        return 0
    try:
        tz = ZoneInfo(user_timezone)
    except (KeyError, Exception):
        tz = ZoneInfo("UTC")
    d1 = datetime.datetime.fromisoformat(ts1).astimezone(tz).date()
    d2 = datetime.datetime.fromisoformat(ts2).astimezone(tz).date()
    return abs((d2 - d1).days)


def normalize_grade(grade: str) -> int:
    """Map a user-facing grade to SRS quality value."""
    q = Q_GRADE_MAP.get(grade)
    if q is None:
        raise ValueError(f"Unknown grade: {grade!r}")
    return q


def update_on_production_review(
    production_srs: dict[str, Any],
    grade: str,
    now_iso: str | None = None,
) -> dict[str, Any]:
    """Update production SRS state after a review.

    Applies SM-2 algorithm with production-specific adjustments:
    - Again → regression (status=weak, graduation reset)
    - Recovered → schedules like Slow/Needs Work (q=3)
    - Good/Fast → advances interval normally
    """
    now = now_iso or _now_utc().isoformat()
    q = normalize_grade(grade)
    ps = dict(production_srs)

    ps["review_count"] = ps.get("review_count", 0) + 1
    ps["last_grade"] = grade
    ease = ps.get("ease_factor", DEFAULT_EASE)
    interval = ps.get("interval_days", 1.0)
    consecutive = ps.get("consecutive_correct", 0)

    if q == 1:  # Again
        ps["status"] = "weak"
        ps["consecutive_correct"] = 0
        ps["interval_days"] = 1.0
        ps["ease_factor"] = max(MIN_EASE, ease - AGAIN_EASE_PENALTY)
        ps["last_again_at"] = now
        ps["graduation_eligible"] = False
    else:
        # Successful attempt — recovered resets streak to 1 explicitly
        if grade == "recovered":
            consecutive = 1
        else:
            consecutive += 1
        ps["consecutive_correct"] = consecutive

        if consecutive == 1:
            new_interval = 1.0
        elif consecutive == 2:
            new_interval = 6.0
        else:
            new_interval = interval * ease

        # Ease adjustment (SM-2 formula)
        ease_delta = 0.1 - (5 - q) * (0.08 + (5 - q) * 0.02)
        ps["ease_factor"] = max(MIN_EASE, ease + ease_delta)
        ps["interval_days"] = new_interval

        # Track first fluent success
        if q >= 4 and not ps.get("first_fluent_success_at"):
            ps["first_fluent_success_at"] = now

        # Status progression
        if consecutive >= 3:
            ps["status"] = "fast" if q == 5 else "good"
        elif consecutive >= 1:
            ps["status"] = "good" if q >= 4 else "weak"

    # Schedule next review
    ps["next_due_at"] = (
        datetime.datetime.fromisoformat(now) + datetime.timedelta(days=ps["interval_days"])
    ).isoformat()

    return ps


def check_graduation(
    production_srs: dict[str, Any],
    attempts: list[dict[str, Any]],
    user_timezone: str = "UTC",
    now_iso: str | None = None,
) -> dict[str, Any]:
    """Check all 6 graduation criteria (§15.5).

    Returns dict with:
      - eligible: bool
      - criteria: dict of criterion_name -> {met: bool, detail: str}
    """
    now = now_iso or _now_utc().isoformat()
    ps = production_srs
    criteria: dict[str, dict[str, Any]] = {}

    # Filter out recovered and self-graded attempts for criteria #3 and #4
    qualifying_attempts = [
        a
        for a in attempts
        if a.get("evaluation_source") not in ("self_grade", "pending")
        and a.get("grade") != "recovered"
    ]

    # 1. ≥14 calendar days since first_fluent_success_at
    first_fluent = ps.get("first_fluent_success_at")
    days_since = _days_between(first_fluent, now, user_timezone) if first_fluent else 0
    criteria["days_since_first_fluent"] = {
        "met": days_since >= 14,
        "detail": f"{days_since}/14 days",
    }

    # 2. ≥3 successful events on different calendar days
    success_dates: set[str] = set()
    try:
        tz = ZoneInfo(user_timezone)
    except (KeyError, Exception):
        tz = ZoneInfo("UTC")
    for a in qualifying_attempts:
        if a.get("grade") not in ("again", None):
            ts = a.get("ts", "")
            if ts:
                d = datetime.datetime.fromisoformat(ts).astimezone(tz).date()
                success_dates.add(d.isoformat())
    criteria["different_day_successes"] = {
        "met": len(success_dates) >= 3,
        "detail": f"{len(success_dates)}/3 days",
    }

    # 3. ≥1 pragmatic/register variation passed on first attempt
    variation_passed = any(
        int(a.get("attempt_number", 0)) == 1
        and a.get("grade") not in ("again", None)
        and a.get("prompt_type") in ("paraphrase", "variation")
        for a in qualifying_attempts
    )
    criteria["variation_first_attempt"] = {
        "met": variation_passed,
        "detail": "passed" if variation_passed else "not yet",
    }

    # 4. ≥1 scenario/guided-cluster passed without scaffold
    scenario_passed = any(
        a.get("grade") not in ("again", None)
        and not a.get("had_scaffold", True)
        and a.get("prompt_type") in ("guided_cluster_production", "scenario_production")
        for a in qualifying_attempts
    )
    criteria["scenario_no_scaffold"] = {
        "met": scenario_passed,
        "detail": "passed" if scenario_passed else "not yet",
    }

    # 5. No "Again" in the most recent 3 attempts
    recent_3 = sorted(attempts, key=lambda a: a.get("ts", ""))[-3:]
    no_recent_again = all(a.get("grade") != "again" for a in recent_3)
    criteria["no_recent_again"] = {
        "met": no_recent_again,
        "detail": "clean" if no_recent_again else "has again",
    }

    # 6. Recovered events do not count (already filtered above)
    criteria["recovered_excluded"] = {
        "met": True,
        "detail": "filtered",
    }

    eligible = all(c["met"] for c in criteria.values())
    return {"eligible": eligible, "criteria": criteria}


def apply_regression(
    production_srs: dict[str, Any],
    now_iso: str | None = None,
) -> dict[str, Any]:
    """Apply regression when a mastered word is failed (§15.8)."""
    now = now_iso or _now_utc().isoformat()
    ps = dict(production_srs)
    ps["status"] = "weak"
    ps["last_again_at"] = now
    ps["graduation_eligible"] = False
    ps["interval_days"] = 1.0
    ps["consecutive_correct"] = 0
    ps["next_due_at"] = (
        datetime.datetime.fromisoformat(now) + datetime.timedelta(days=1)
    ).isoformat()
    return ps
