"""Tests for production_evaluate.py — POST /review/production/evaluate (D.3)."""

import json
import os
import threading

import cost_ledger
import production_evaluate
import pytest
from idempotency import IdempotencyStore

import production_attempts


@pytest.fixture(autouse=True)
def reset_env(monkeypatch):
    monkeypatch.setenv("USER_DAILY_CAP_USD", "0.10")


@pytest.fixture
def data_dir(tmp_path):
    d = tmp_path / "data"
    d.mkdir()
    return str(d)


@pytest.fixture
def attempts_dir(data_dir):
    d = os.path.join(data_dir, "production_attempts")
    os.makedirs(d, exist_ok=True)
    return d


@pytest.fixture
def idemp(data_dir, attempts_dir):
    store = IdempotencyStore(data_dir)
    store.attempts_dir = attempts_dir
    return store


@pytest.fixture
def ledger(data_dir):
    return cost_ledger.CostLedger(data_dir)


def _request(**overrides):
    base = {
        "user_id": "u1",
        "session_id": "s-1",
        "attempt_id": "a-1",
        "evaluation_id": "e-1",
        "key": "parlare",
        "prompt_id": "p-1",
        "attempt_number": 1,
        "input_mode": "text",
        "user_answer": "Vado al mercato.",
        "target_it": "Vado al mercato.",
        "active_tenses": ["presente"],
        "tagged_words": ["andare"],
    }
    base.update(overrides)
    return base


def _ok_llm(_payload):
    return (
        {
            "is_valid_italian": True,
            "meaning_match": "same",
            "grade": "correct",
            "feedback": "Perfect.",
            "corrected_target": None,
        },
        0.005,
    )


def test_validate_request_valid():
    assert production_evaluate.validate_request(_request()) == []


def test_validate_request_missing_evaluation_id():
    body = _request()
    del body["evaluation_id"]
    errors = production_evaluate.validate_request(body)
    assert any("evaluation_id" in e for e in errors)


def test_validate_request_missing_target_it():
    body = _request()
    del body["target_it"]
    errors = production_evaluate.validate_request(body)
    assert any("target_it" in e for e in errors)


def test_validate_request_rejects_non_string_target_it():
    errors = production_evaluate.validate_request(_request(target_it=["Vado"]))
    assert any("target_it" in e for e in errors)


def test_validate_request_rejects_oversized_target_it():
    errors = production_evaluate.validate_request(
        _request(target_it="x" * (production_evaluate.MAX_TARGET_IT_CHARS + 1))
    )
    assert any("target_it" in e for e in errors)


def test_validate_request_rejects_non_string_user_answer():
    errors = production_evaluate.validate_request(_request(user_answer=["Vado"]))
    assert any("user_answer" in e for e in errors)


def test_validate_request_rejects_oversized_user_answer():
    errors = production_evaluate.validate_request(
        _request(user_answer="x" * (production_evaluate.MAX_USER_ANSWER_CHARS + 1))
    )
    assert any("user_answer" in e for e in errors)


def test_validate_request_missing_active_tenses():
    body = _request()
    del body["active_tenses"]
    errors = production_evaluate.validate_request(body)
    assert any("active_tenses" in e for e in errors)


def test_validate_request_rejects_invalid_active_tenses():
    errors = production_evaluate.validate_request(_request(active_tenses="presente"))
    assert any("active_tenses" in e for e in errors)


def test_validate_request_rejects_too_many_active_tenses():
    errors = production_evaluate.validate_request(
        _request(active_tenses=["presente"] * (production_evaluate.MAX_CONTEXT_ITEMS + 1))
    )
    assert any("active_tenses" in e for e in errors)


def test_validate_request_rejects_invalid_tagged_words():
    errors = production_evaluate.validate_request(_request(tagged_words=["andare", 3]))
    assert any("tagged_words" in e for e in errors)


def test_validate_request_rejects_oversized_tagged_word():
    errors = production_evaluate.validate_request(
        _request(tagged_words=["x" * (production_evaluate.MAX_CONTEXT_ITEM_CHARS + 1)])
    )
    assert any("tagged_words" in e for e in errors)


def test_validate_request_invalid_input_mode():
    errors = production_evaluate.validate_request(_request(input_mode="image"))
    assert any("input_mode" in e for e in errors)


def test_validate_request_invalid_attempt_number():
    errors = production_evaluate.validate_request(_request(attempt_number=0))
    assert any("attempt_number" in e for e in errors)


def test_validate_request_rejects_non_string_prompt_text():
    errors = production_evaluate.validate_request(_request(prompt_text={"bad": "shape"}))
    assert any("prompt_text" in e for e in errors)


def test_validate_request_rejects_oversized_prompt_text():
    errors = production_evaluate.validate_request(
        _request(prompt_text="x" * (production_evaluate.MAX_PROMPT_TEXT_CHARS + 1))
    )
    assert any("prompt_text" in e for e in errors)


def test_happy_path(attempts_dir, idemp, ledger):
    r = production_evaluate.process_evaluate(
        _request(),
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        ledger=ledger,
        llm_call=_ok_llm,
    )
    assert r["status_code"] == 200
    assert r["body"]["ok"] is True
    assert r["body"]["evaluation_source"] == "llm"
    assert r["body"]["grade"] == "correct"
    # JSONL written
    lines = production_attempts.read_lines(attempts_dir)
    evaluates = [line for line in lines if line.get("event") == "evaluate"]
    assert len(evaluates) == 1


def test_corrected_target_matching_reference_is_nulled_when_user_answer_differs(
    attempts_dir, idemp, ledger
):
    def _sample_copy_llm(_payload):
        payload, cost = _ok_llm(_payload)
        payload["corrected_target"] = "Vado al mercato."
        return payload, cost

    r = production_evaluate.process_evaluate(
        _request(user_answer="Io andare al mercato."),
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        ledger=ledger,
        llm_call=_sample_copy_llm,
    )

    assert r["status_code"] == 200
    assert r["body"]["corrected_target"] is None


def test_corrected_target_preserves_user_answer_correction(attempts_dir, idemp, ledger):
    def _minimal_correction_llm(_payload):
        payload, cost = _ok_llm(_payload)
        payload["corrected_target"] = "Io vado al mercato."
        return payload, cost

    r = production_evaluate.process_evaluate(
        _request(user_answer="Io andare al mercato."),
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        ledger=ledger,
        llm_call=_minimal_correction_llm,
    )

    assert r["status_code"] == 200
    assert r["body"]["corrected_target"] == "Io vado al mercato."


def test_dedupe_returns_cached(attempts_dir, idemp, ledger):
    r1 = production_evaluate.process_evaluate(
        _request(),
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        ledger=ledger,
        llm_call=_ok_llm,
    )
    assert r1["body"]["deduped"] is False

    r2 = production_evaluate.process_evaluate(
        _request(),
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        ledger=ledger,
        llm_call=_ok_llm,
    )
    assert r2["status_code"] == 200
    assert r2["body"]["deduped"] is True


def test_concurrent_duplicate_claim_does_not_double_call_llm(attempts_dir, idemp, ledger):
    started = threading.Event()
    release = threading.Event()
    call_count = 0

    def _blocking_llm(_payload):
        nonlocal call_count
        call_count += 1
        started.set()
        release.wait(timeout=2)
        return _ok_llm(_payload)

    results = []

    def _run_first():
        results.append(
            production_evaluate.process_evaluate(
                _request(),
                attempts_dir=attempts_dir,
                idempotency_store=idemp,
                ledger=ledger,
                llm_call=_blocking_llm,
            )
        )

    thread = threading.Thread(target=_run_first)
    thread.start()
    assert started.wait(timeout=2)

    duplicate = production_evaluate.process_evaluate(
        _request(),
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        ledger=ledger,
        llm_call=_blocking_llm,
    )
    release.set()
    thread.join(timeout=2)

    assert duplicate["status_code"] == 202
    assert duplicate["body"]["deduped"] is True
    assert duplicate["body"]["status"] == "in_progress"
    assert results[0]["status_code"] == 200
    assert call_count == 1
    assert ledger.get_user_today_spend("u1") == pytest.approx(0.005)
    lines = production_attempts.read_lines(attempts_dir)
    assert len([line for line in lines if line.get("event") == "evaluate"]) == 1


def test_budget_exceeded_returns_402(attempts_dir, idemp, monkeypatch, data_dir):
    monkeypatch.setenv("USER_DAILY_CAP_USD", "0.001")
    ledger = cost_ledger.CostLedger(data_dir)

    r = production_evaluate.process_evaluate(
        _request(),
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        ledger=ledger,
        llm_call=_ok_llm,
    )
    assert r["status_code"] == 402
    assert r["body"]["error"] == "LLM_BUDGET_EXCEEDED"

    retry = production_evaluate.process_evaluate(
        _request(),
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        ledger=ledger,
        llm_call=_ok_llm,
    )
    assert retry["status_code"] == 402


def test_invalid_llm_response_refunds_and_502(attempts_dir, idemp, ledger):
    def _bad_llm(_payload):
        return (
            {
                "is_valid_italian": "true",  # string-bool — must be rejected
                "meaning_match": "same",
                "grade": "correct",
                "feedback": "x",
            },
            0.004,
        )

    r = production_evaluate.process_evaluate(
        _request(),
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        ledger=ledger,
        llm_call=_bad_llm,
    )
    assert r["status_code"] == 502
    # Provider returned malformed responses twice; budget should still count paid calls.
    assert ledger.get_user_today_spend("u1") == pytest.approx(0.008)

    retry = production_evaluate.process_evaluate(
        _request(),
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        ledger=ledger,
        llm_call=_ok_llm,
    )
    assert retry["status_code"] == 200


def test_wrapped_json_response_is_extracted(attempts_dir, idemp, ledger):
    def _wrapped_llm(_payload):
        body, cost = _ok_llm(_payload)
        return (f"Sure, here is the JSON:\n{json.dumps(body)}", cost)

    r = production_evaluate.process_evaluate(
        _request(),
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        ledger=ledger,
        llm_call=_wrapped_llm,
    )
    assert r["status_code"] == 200
    assert r["body"]["grade"] == "correct"


def test_invalid_llm_response_retries_once(attempts_dir, idemp, ledger):
    calls = []

    def _repairing_llm(payload):
        calls.append(payload)
        if payload.get("_repair", {}).get("invalid_response"):
            body, cost = _ok_llm(payload)
            body["grade"] = "Needs Work"
            return body, cost
        return "not json", 0.004

    r = production_evaluate.process_evaluate(
        _request(),
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        ledger=ledger,
        llm_call=_repairing_llm,
    )
    assert r["status_code"] == 200
    assert r["body"]["grade"] == "needs_work"
    assert r["body"]["actual_cost_usd"] == pytest.approx(0.009)
    assert len(calls) == 2
    assert calls[1]["_repair"]["invalid_response"] is True
    assert ledger.get_user_today_spend("u1") == pytest.approx(0.009)


def test_text_mode_normalizes_voice_grade(attempts_dir, idemp, ledger):
    def _voice_grade_for_text(_payload):
        payload, cost = _ok_llm(_payload)
        payload["grade"] = "good"
        return payload, cost

    r = production_evaluate.process_evaluate(
        _request(input_mode="text"),
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        ledger=ledger,
        llm_call=_voice_grade_for_text,
    )
    assert r["status_code"] == 200
    assert r["body"]["grade"] == "correct"


def test_voice_mode_normalizes_text_grade(attempts_dir, idemp, ledger):
    r = production_evaluate.process_evaluate(
        _request(input_mode="voice"),
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        ledger=ledger,
        llm_call=_ok_llm,
    )
    assert r["status_code"] == 200
    assert r["body"]["grade"] == "good"


def test_recovered_grade_from_llm_rejected(attempts_dir, idemp, ledger):
    def _llm_recovered(_payload):
        return (
            {
                "is_valid_italian": True,
                "meaning_match": "same",
                "grade": "recovered",
                "feedback": "x",
            },
            0.004,
        )

    r = production_evaluate.process_evaluate(
        _request(),
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        ledger=ledger,
        llm_call=_llm_recovered,
    )
    assert r["status_code"] == 502


def test_llm_exception_refunds_and_502(attempts_dir, idemp, ledger):
    def _broken_llm(_payload):
        raise RuntimeError("provider down")

    r = production_evaluate.process_evaluate(
        _request(),
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        ledger=ledger,
        llm_call=_broken_llm,
    )
    assert r["status_code"] == 502
    assert ledger.get_user_today_spend("u1") == pytest.approx(0.0)


def test_settle_with_lower_actual_refunds_diff(attempts_dir, idemp, ledger):
    def _cheap_llm(_payload):
        return (_ok_llm(_payload)[0], 0.001)

    r = production_evaluate.process_evaluate(
        _request(),
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        ledger=ledger,
        llm_call=_cheap_llm,
        projected_cost_usd=0.01,
    )
    assert r["status_code"] == 200
    assert ledger.get_user_today_spend("u1") == pytest.approx(0.001)


def test_evaluate_writes_correct_event_type(attempts_dir, idemp, ledger):
    production_evaluate.process_evaluate(
        _request(),
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        ledger=ledger,
        llm_call=_ok_llm,
    )
    lines = production_attempts.read_lines(attempts_dir)
    assert all(line.get("event") == "evaluate" for line in lines)
    assert all(line.get("evaluation_source") == "llm" for line in lines)
    assert all(line.get("had_recovered_promotion") is False for line in lines)


def test_evaluate_logs_prompt_text_when_present(attempts_dir, idemp, ledger):
    production_evaluate.process_evaluate(
        _request(prompt_text="Express a past scenario where you tried a dish."),
        attempts_dir=attempts_dir,
        idempotency_store=idemp,
        ledger=ledger,
        llm_call=_ok_llm,
    )

    lines = production_attempts.read_lines(attempts_dir)
    assert lines[0]["prompt_text"] == "Express a past scenario where you tried a dish."
