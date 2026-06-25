"""Tests for production_eligibility.py — §15.1 eligibility predicate."""

import production_eligibility


def _entry(**overrides):
    base = {
        "canonical_key": "parlare",
        "priority": None,
        "lookup_count": 0,
        "consecutive_correct": 0,
        "tags": [],
        "lesson_ids": [],
        "production_srs": {"status": "new"},
    }
    base.update(overrides)
    return base


# ─── is_eligible: individual rules ───


def test_not_eligible_by_default():
    assert production_eligibility.is_eligible(_entry()) is False


def test_eligible_b1_core():
    assert production_eligibility.is_eligible(_entry(priority="B1_CORE")) is True


def test_not_eligible_b1_plus():
    assert production_eligibility.is_eligible(_entry(priority="B1_PLUS")) is False


def test_not_eligible_b1_na_even_with_lookup_history():
    assert (
        production_eligibility.is_eligible(
            _entry(priority="B1_NA", lookup_count=5, consecutive_correct=5)
        )
        is False
    )


def test_eligible_repeated_lookups():
    assert production_eligibility.is_eligible(_entry(lookup_count=2)) is True


def test_not_eligible_single_lookup():
    assert production_eligibility.is_eligible(_entry(lookup_count=1)) is False


def test_eligible_recognition_stability():
    assert production_eligibility.is_eligible(_entry(consecutive_correct=2)) is True


def test_not_eligible_one_correct():
    assert production_eligibility.is_eligible(_entry(consecutive_correct=1)) is False


def test_eligible_manual_mark():
    assert production_eligibility.is_eligible(_entry(tags=["practice speaking"])) is True


def test_not_eligible_unrelated_tag():
    assert production_eligibility.is_eligible(_entry(tags=["food"])) is False


def test_eligible_lesson_appearance():
    assert production_eligibility.is_eligible(_entry(lesson_ids=["lesson-001"])) is True


def test_not_eligible_empty_lesson_ids():
    assert production_eligibility.is_eligible(_entry(lesson_ids=[])) is False


# ─── multiple rules stacking ───


def test_multiple_rules_still_eligible():
    e = _entry(priority="B1_CORE", lookup_count=5, consecutive_correct=3)
    assert production_eligibility.is_eligible(e) is True


# ─── explain_eligibility ───


def test_explain_default_entry():
    result = production_eligibility.explain_eligibility(_entry())
    assert result["eligible"] is False
    assert all(v is False for v in result["rules"].values())


def test_explain_b1_core():
    result = production_eligibility.explain_eligibility(_entry(priority="B1_CORE"))
    assert result["eligible"] is True
    assert result["rules"]["b1_core"] is True
    assert result["rules"]["repeated_lookups"] is False


def test_explain_multiple_rules():
    e = _entry(lookup_count=3, tags=["practice speaking"])
    result = production_eligibility.explain_eligibility(e)
    assert result["eligible"] is True
    assert result["rules"]["repeated_lookups"] is True
    assert result["rules"]["manual_mark"] is True
    assert result["rules"]["b1_core"] is False


# ─── edge cases ───


def test_missing_fields_safe():
    assert production_eligibility.is_eligible({}) is False


def test_none_tags_safe():
    assert production_eligibility.is_eligible(_entry(tags=None)) is False


def test_none_lesson_ids_safe():
    assert production_eligibility.is_eligible(_entry(lesson_ids=None)) is False


def test_none_lookup_count_safe():
    assert production_eligibility.is_eligible(_entry(lookup_count=None)) is False
