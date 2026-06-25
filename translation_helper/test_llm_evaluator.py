"""Tests for llm_evaluator.py — §12.5 strict response validator."""

import json

import llm_evaluator
import pytest
from pydantic import ValidationError


def _ok_response(**overrides):
    base = {
        "is_valid_italian": True,
        "meaning_match": "same",
        "grade": "correct",
        "feedback": "Great paraphrase.",
        "corrected_target": None,
    }
    base.update(overrides)
    return base


def test_happy_path_dict():
    result = llm_evaluator.parse_llm_response(_ok_response())
    assert result.is_valid_italian is True
    assert result.grade == "correct"
    assert result.meaning_match == "same"


def test_happy_path_json_string():
    raw = json.dumps(_ok_response())
    result = llm_evaluator.parse_llm_response(raw)
    assert result.grade == "correct"


def test_happy_path_bytes():
    raw = json.dumps(_ok_response()).encode("utf-8")
    result = llm_evaluator.parse_llm_response(raw)
    assert result.grade == "correct"


def test_malformed_json_raises():
    with pytest.raises(json.JSONDecodeError):
        llm_evaluator.parse_llm_response("{not valid")


def test_resilient_parser_extracts_wrapped_json():
    raw = f"Here is the result:\n```json\n{json.dumps(_ok_response())}\n```"
    result = llm_evaluator.parse_llm_response_resilient(raw)
    assert result.grade == "correct"


def test_resilient_parser_normalizes_grade_separator():
    raw = json.dumps(_ok_response(grade="Needs Work"))
    result = llm_evaluator.parse_llm_response_resilient(raw)
    assert result.grade == "needs_work"


def test_missing_field_rejected():
    body = _ok_response()
    del body["grade"]
    with pytest.raises(ValidationError):
        llm_evaluator.parse_llm_response(body)


def test_recovered_grade_rejected():
    with pytest.raises(ValidationError):
        llm_evaluator.parse_llm_response(_ok_response(grade="recovered"))


def test_invalid_grade_rejected():
    with pytest.raises(ValidationError):
        llm_evaluator.parse_llm_response(_ok_response(grade="excellent"))


def test_string_bool_coercion_rejected():
    with pytest.raises(ValidationError):
        llm_evaluator.parse_llm_response(_ok_response(is_valid_italian="true"))


def test_int_bool_coercion_rejected():
    with pytest.raises(ValidationError):
        llm_evaluator.parse_llm_response(_ok_response(is_valid_italian=1))


def test_invalid_meaning_match_rejected():
    with pytest.raises(ValidationError):
        llm_evaluator.parse_llm_response(_ok_response(meaning_match="kinda"))


def test_extra_field_rejected():
    body = _ok_response()
    body["sneaky"] = "value"
    with pytest.raises(ValidationError):
        llm_evaluator.parse_llm_response(body)


def test_nan_rejected_via_dict():
    body = _ok_response()
    body["confidence"] = float("nan")  # extra field, but NaN check runs first
    with pytest.raises(ValidationError):
        llm_evaluator.parse_llm_response(body)


def test_inf_rejected_via_dict():
    body = _ok_response()
    body["latency"] = float("inf")
    with pytest.raises(ValidationError):
        llm_evaluator.parse_llm_response(body)


def test_corrected_target_optional():
    result = llm_evaluator.parse_llm_response(
        _ok_response(grade="needs_work", corrected_target="Vado al mercato.")
    )
    assert result.corrected_target == "Vado al mercato."


def test_feedback_max_length_enforced():
    long_text = "x" * 2001
    with pytest.raises(ValidationError):
        llm_evaluator.parse_llm_response(_ok_response(feedback=long_text))


def test_again_grade_accepted():
    result = llm_evaluator.parse_llm_response(_ok_response(grade="again"))
    assert result.grade == "again"


def test_voice_and_text_grades_accepted():
    for g in ["fast", "good", "slow", "correct", "needs_work", "again"]:
        result = llm_evaluator.parse_llm_response(_ok_response(grade=g))
        assert result.grade == g
