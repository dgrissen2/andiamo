"""Tests for production_srs.py — production SRS state machine."""

import production_srs
import pytest


def _default_ps(**overrides):
    ps = {
        "status": "new",
        "interval_days": 1.0,
        "ease_factor": 2.5,
        "next_due_at": None,
        "consecutive_correct": 0,
        "first_fluent_success_at": None,
        "last_again_at": None,
        "graduation_eligible": False,
        "review_count": 0,
    }
    ps.update(overrides)
    return ps


NOW = "2026-04-27T10:00:00+00:00"


# ─── q-grade map (§15.2) ───


def test_grade_map_voice():
    assert production_srs.normalize_grade("fast") == 5
    assert production_srs.normalize_grade("good") == 4
    assert production_srs.normalize_grade("slow") == 3
    assert production_srs.normalize_grade("again") == 1


def test_grade_map_text():
    assert production_srs.normalize_grade("correct") == 4
    assert production_srs.normalize_grade("needs_work") == 3


def test_grade_map_recovered():
    assert production_srs.normalize_grade("recovered") == 2


def test_grade_map_invalid():
    with pytest.raises(ValueError, match="Unknown grade"):
        production_srs.normalize_grade("bogus")


# ─── update_on_production_review ───


def test_first_good_review():
    ps = _default_ps()
    result = production_srs.update_on_production_review(ps, "good", NOW)
    assert result["consecutive_correct"] == 1
    assert result["interval_days"] == 1.0
    assert result["review_count"] == 1
    assert result["next_due_at"] is not None
    assert result["first_fluent_success_at"] == NOW


def test_second_good_review():
    ps = _default_ps(consecutive_correct=1, first_fluent_success_at=NOW)
    result = production_srs.update_on_production_review(ps, "good", NOW)
    assert result["consecutive_correct"] == 2
    assert result["interval_days"] == 6.0


def test_third_good_review_uses_ease():
    ps = _default_ps(
        consecutive_correct=2,
        interval_days=6.0,
        ease_factor=2.5,
        first_fluent_success_at=NOW,
    )
    result = production_srs.update_on_production_review(ps, "good", NOW)
    assert result["consecutive_correct"] == 3
    assert result["interval_days"] == 6.0 * 2.5
    assert result["status"] == "good"


def test_again_resets(self=None):
    ps = _default_ps(
        status="good",
        consecutive_correct=3,
        interval_days=15.0,
        graduation_eligible=True,
    )
    result = production_srs.update_on_production_review(ps, "again", NOW)
    assert result["status"] == "weak"
    assert result["consecutive_correct"] == 0
    assert result["interval_days"] == 1.0
    assert result["graduation_eligible"] is False
    assert result["last_again_at"] == NOW


def test_fast_grade_sets_first_fluent():
    ps = _default_ps()
    result = production_srs.update_on_production_review(ps, "fast", NOW)
    assert result["first_fluent_success_at"] == NOW


def test_slow_does_not_set_first_fluent():
    ps = _default_ps()
    result = production_srs.update_on_production_review(ps, "slow", NOW)
    assert result["first_fluent_success_at"] is None


def test_recovered_schedules_like_slow():
    ps = _default_ps()
    result_recovered = production_srs.update_on_production_review(ps, "recovered", NOW)
    ps2 = _default_ps()
    result_slow = production_srs.update_on_production_review(ps2, "slow", NOW)
    assert result_recovered["interval_days"] == result_slow["interval_days"]


def test_ease_never_below_minimum():
    ps = _default_ps(ease_factor=1.3)
    for _ in range(5):
        ps = production_srs.update_on_production_review(ps, "again", NOW)
    assert ps["ease_factor"] >= production_srs.MIN_EASE


# ─── check_graduation (§15.5) ───


def _make_attempt(**overrides):
    defaults = {
        "ts": "2026-04-10T10:00:00+00:00",
        "grade": "good",
        "attempt_number": 1,
        "evaluation_source": "local",
        "had_scaffold": False,
        "prompt_type": "anchor_recall",
    }
    defaults.update(overrides)
    return defaults


def test_graduation_all_met():
    ps = _default_ps(first_fluent_success_at="2026-04-01T00:00:00+00:00")
    attempts = [
        _make_attempt(ts="2026-04-05T10:00:00+00:00"),
        _make_attempt(ts="2026-04-10T10:00:00+00:00"),
        _make_attempt(ts="2026-04-15T10:00:00+00:00"),
        _make_attempt(
            ts="2026-04-16T10:00:00+00:00",
            prompt_type="variation",
            attempt_number=1,
        ),
        _make_attempt(
            ts="2026-04-17T10:00:00+00:00",
            prompt_type="scenario_production",
            had_scaffold=False,
        ),
    ]
    result = production_srs.check_graduation(ps, attempts, now_iso="2026-04-27T10:00:00+00:00")
    assert result["eligible"] is True


def test_graduation_too_few_days():
    ps = _default_ps(first_fluent_success_at="2026-04-20T00:00:00+00:00")
    attempts = [
        _make_attempt(ts="2026-04-20T10:00:00+00:00"),
        _make_attempt(ts="2026-04-21T10:00:00+00:00"),
        _make_attempt(ts="2026-04-22T10:00:00+00:00"),
        _make_attempt(prompt_type="variation", attempt_number=1),
        _make_attempt(prompt_type="scenario_production", had_scaffold=False),
    ]
    result = production_srs.check_graduation(ps, attempts, now_iso="2026-04-27T10:00:00+00:00")
    assert result["eligible"] is False
    assert result["criteria"]["days_since_first_fluent"]["met"] is False


def test_graduation_self_grade_excluded():
    """Self-graded attempts don't count toward criteria #3/#4."""
    ps = _default_ps(first_fluent_success_at="2026-04-01T00:00:00+00:00")
    attempts = [
        _make_attempt(ts="2026-04-05T10:00:00+00:00"),
        _make_attempt(ts="2026-04-10T10:00:00+00:00"),
        _make_attempt(ts="2026-04-15T10:00:00+00:00"),
        _make_attempt(
            prompt_type="variation",
            attempt_number=1,
            evaluation_source="self_grade",
        ),
        _make_attempt(
            prompt_type="scenario_production",
            had_scaffold=False,
            evaluation_source="self_grade",
        ),
    ]
    result = production_srs.check_graduation(ps, attempts, now_iso="2026-04-27T10:00:00+00:00")
    assert result["criteria"]["variation_first_attempt"]["met"] is False
    assert result["criteria"]["scenario_no_scaffold"]["met"] is False


def test_graduation_recent_again_fails():
    ps = _default_ps(first_fluent_success_at="2026-04-01T00:00:00+00:00")
    attempts = [
        _make_attempt(ts="2026-04-05T10:00:00+00:00"),
        _make_attempt(ts="2026-04-10T10:00:00+00:00"),
        _make_attempt(ts="2026-04-15T10:00:00+00:00"),
        _make_attempt(prompt_type="variation", attempt_number=1),
        _make_attempt(prompt_type="scenario_production", had_scaffold=False),
        _make_attempt(ts="2026-04-26T10:00:00+00:00", grade="again"),
    ]
    result = production_srs.check_graduation(ps, attempts, now_iso="2026-04-27T10:00:00+00:00")
    assert result["criteria"]["no_recent_again"]["met"] is False


# ─── apply_regression (§15.8) ───


def test_regression_resets_state():
    ps = _default_ps(
        status="mastered",
        consecutive_correct=5,
        interval_days=30.0,
        graduation_eligible=True,
    )
    result = production_srs.apply_regression(ps, NOW)
    assert result["status"] == "weak"
    assert result["consecutive_correct"] == 0
    assert result["interval_days"] == 1.0
    assert result["graduation_eligible"] is False
    assert result["last_again_at"] == NOW


# ─── timezone-aware different days (§15.7) ───


def test_different_days_same_day_utc():
    assert (
        production_srs._different_calendar_days(
            "2026-04-27T23:00:00+00:00",
            "2026-04-27T01:00:00+00:00",
            "UTC",
        )
        is False
    )


def test_different_days_cross_midnight_rome():
    assert (
        production_srs._different_calendar_days(
            "2026-04-27T21:30:00+00:00",
            "2026-04-27T22:30:00+00:00",
            "Europe/Rome",
        )
        is True
    )


def test_different_days_same_day_rome():
    assert (
        production_srs._different_calendar_days(
            "2026-04-27T20:00:00+00:00",
            "2026-04-27T21:00:00+00:00",
            "Europe/Rome",
        )
        is False
    )
