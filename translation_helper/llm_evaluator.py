"""Pydantic-strict LLM evaluator response validator (§12.5).

The flexible-drill LLM evaluator must return a structured response. This
module validates the raw JSON string from the LLM against a strict
Pydantic v2 model. Rejected cases:

  * malformed JSON
  * missing required fields
  * grade == "recovered" (LLM evaluator MUST NOT emit Recovered; that grade
    is server-side only — see §12.5)
  * NaN / Inf values
  * coerced types (string "true" / "1" / numeric strings as bool)

Server callers should treat ValidationError as a 502 evaluator-error and
trigger the self-grade fallback.
"""

from __future__ import annotations

import json
import math
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

VALID_VOICE_GRADES = frozenset({"fast", "good", "slow", "again"})
VALID_TEXT_GRADES = frozenset({"correct", "needs_work", "again"})
VALID_LLM_GRADES = VALID_VOICE_GRADES | VALID_TEXT_GRADES

MeaningMatch = Literal["same", "partial", "different"]


class LLMEvaluation(BaseModel):
    """§12.5 evaluator response contract."""

    model_config = ConfigDict(strict=True, extra="forbid")

    is_valid_italian: bool
    meaning_match: MeaningMatch
    grade: str
    feedback: str = Field(min_length=0, max_length=2000)
    corrected_target: str | None = None

    @field_validator("grade")
    @classmethod
    def _grade_must_be_valid(cls, v: str) -> str:
        if v == "recovered":
            raise ValueError("LLM evaluator must not emit 'recovered' (server-only grade)")
        if v not in VALID_LLM_GRADES:
            raise ValueError(f"invalid grade {v!r}")
        return v


def parse_llm_response(raw: str | bytes | dict[str, Any]) -> LLMEvaluation:
    """Parse and validate an LLM evaluator response.

    Accepts a JSON string, bytes, or already-decoded dict. Raises
    ValidationError on contract violations or json.JSONDecodeError on
    malformed input.
    """
    if isinstance(raw, dict):
        data = raw
    else:
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8")
        data = json.loads(raw)

    # Reject NaN/Inf early — Pydantic strict mode rejects bool/int coercion
    # but does not always reject NaN/Inf in arbitrary dicts.
    _reject_non_finite(data)

    return LLMEvaluation.model_validate(data)


def parse_llm_response_resilient(raw: str | bytes | dict[str, Any]) -> LLMEvaluation:
    """Parse evaluator output with production-safe cleanup.

    The strict parser above remains the contract. This wrapper handles common
    transport/model formatting mistakes before validating against that contract:
    prose wrapped around the JSON object and harmless grade casing/separators.
    """
    data = _load_json_object(raw)
    _normalize_grade_field(data)
    _reject_non_finite(data)
    return LLMEvaluation.model_validate(data)


def _load_json_object(raw: str | bytes | dict[str, Any]) -> dict[str, Any]:
    if isinstance(raw, dict):
        return dict(raw)
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8")

    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        data = json.loads(_extract_first_json_object(raw))

    if not isinstance(data, dict):
        raise ValueError("LLM evaluator response must be a JSON object")
    return data


def _extract_first_json_object(text: str) -> str:
    start = text.find("{")
    if start == -1:
        raise ValueError("LLM evaluator response did not contain a JSON object")

    depth = 0
    in_string = False
    escape_next = False
    for index in range(start, len(text)):
        char = text[index]
        if escape_next:
            escape_next = False
            continue
        if char == "\\" and in_string:
            escape_next = True
            continue
        if char == '"':
            in_string = not in_string
            continue
        if in_string:
            continue
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[start : index + 1]

    raise ValueError("LLM evaluator response contained incomplete JSON")


def _normalize_grade_field(data: dict[str, Any]) -> None:
    grade = data.get("grade")
    if not isinstance(grade, str):
        return
    normalized = grade.strip().lower().replace("-", "_").replace(" ", "_")
    if normalized in VALID_LLM_GRADES:
        data["grade"] = normalized


def _reject_non_finite(value: Any) -> None:
    if isinstance(value, dict):
        for v in value.values():
            _reject_non_finite(v)
    elif isinstance(value, list):
        for v in value:
            _reject_non_finite(v)
    elif isinstance(value, float):
        if not math.isfinite(value):
            raise ValidationError.from_exception_data(
                "LLMEvaluation",
                [
                    {
                        "type": "value_error",
                        "loc": (),
                        "input": value,
                        "ctx": {"error": ValueError("non-finite numeric value")},
                    }
                ],
            )


__all__ = [
    "LLMEvaluation",
    "MeaningMatch",
    "parse_llm_response",
    "parse_llm_response_resilient",
    "ValidationError",
    "VALID_LLM_GRADES",
]
