"""Route-level hardening tests for v2 production surfaces."""

from __future__ import annotations

import sys
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any

import pytest
import production_content_generator
import production_evaluate
import server_auth
import server_production
import users_store
from flask import Flask
from server import app


API_KEY = "test-key"
HEADERS = {"X-API-Key": API_KEY, "X-User-Id": "u1"}
AUTH_ERROR_BODY = {"error": "Invalid server passcode", "code": "invalid_server_passcode"}
AUTH_MISSING_BODY = {
    "error": "ANDIAMO_SERVER_PASSCODE not configured on server",
    "code": "server_passcode_not_configured",
}


class LedgerStub:
    def __init__(self, *, check_raises: bool = False, charge_raises: bool = False):
        self.check_raises = check_raises
        self.charge_raises = charge_raises
        self.check_calls = 0
        self.charge_calls = 0

    def check_budget(self, _amount: float) -> bool:
        self.check_calls += 1
        if self.check_raises:
            raise RuntimeError("/tmp/private-ledger-path")
        return True

    def record_charge(self, _amount: float, *, description: str) -> None:
        self.charge_calls += 1
        if self.charge_raises:
            raise RuntimeError(f"/tmp/private-ledger-path:{description}")


@pytest.fixture
def configured_app(tmp_path) -> Iterator[None]:
    old_config = {
        "ANDIAMO_SERVER_PASSCODE": app.config.get("ANDIAMO_SERVER_PASSCODE"),
        "LESSON_API_KEY": app.config.get("LESSON_API_KEY"),
        "DATA_DIR": app.config.get("DATA_DIR"),
        "COST_LEDGER": app.config.get("COST_LEDGER"),
        "CLUSTER_GENERATOR": app.config.get("CLUSTER_GENERATOR"),
        "PRODUCTION_ATTEMPTS_DIR": app.config.get("PRODUCTION_ATTEMPTS_DIR"),
        "IDEMPOTENCY_STORE": app.config.get("IDEMPOTENCY_STORE"),
    }
    app.config["ANDIAMO_SERVER_PASSCODE"] = API_KEY
    app.config["LESSON_API_KEY"] = API_KEY
    app.config["DATA_DIR"] = str(tmp_path)
    app.config["PRODUCTION_ATTEMPTS_DIR"] = str(tmp_path / "attempts")
    app.config["IDEMPOTENCY_STORE"] = object()
    app.config["COST_LEDGER"] = LedgerStub()
    try:
        yield
    finally:
        for key, value in old_config.items():
            if value is None:
                app.config.pop(key, None)
            else:
                app.config[key] = value


def _cluster_request() -> dict[str, Any]:
    return {
        "user_id": "u1",
        "target_words": ["rimandare", "comunque"],
        "cluster_type": "scenario",
        "sync": True,
    }


def _reading_boost_request() -> dict[str, Any]:
    return {
        "user_id": "u1",
        "target_words": ["rimandare", "comunque"],
        "level": "B1",
        "category": "making_plans",
        "active_tenses": ["presente", "passato prossimo"],
        "sync": True,
    }


def test_production_auth_helper_returns_canonical_401(configured_app):
    with app.test_request_context(
        "/review/production/due",
        headers={"X-API-Key": "wrong-key", "X-User-Id": "u1"},
    ):
        response = server_auth.require_api_key(app.config, {"X-API-Key": "wrong-key"})

    assert response is not None
    payload, status = response
    assert status == 401
    assert payload.get_json() == AUTH_ERROR_BODY


def test_server_auth_accepts_legacy_lesson_api_key_alias(configured_app):
    app.config.pop("ANDIAMO_SERVER_PASSCODE", None)
    app.config["LESSON_API_KEY"] = API_KEY

    with app.test_request_context("/review/production/due"):
        assert server_auth.require_api_key(app.config, {"X-API-Key": API_KEY}) is None


def test_server_auth_prefers_andiamo_passcode_over_legacy_alias(configured_app):
    app.config["ANDIAMO_SERVER_PASSCODE"] = "primary-key"
    app.config["LESSON_API_KEY"] = "legacy-key"

    with app.test_request_context("/review/production/due"):
        assert server_auth.require_api_key(app.config, {"X-API-Key": "primary-key"}) is None
        response = server_auth.require_api_key(app.config, {"X-API-Key": "legacy-key"})

    assert response is not None
    payload, status = response
    assert status == 401
    assert payload.get_json() == AUTH_ERROR_BODY


def test_server_auth_returns_canonical_500_when_unconfigured(configured_app):
    app.config.pop("ANDIAMO_SERVER_PASSCODE", None)
    app.config.pop("LESSON_API_KEY", None)

    with app.test_request_context("/review/production/due"):
        response = server_auth.require_api_key(app.config, {"X-API-Key": API_KEY})

    assert response is not None
    payload, status = response
    assert status == 500
    assert payload.get_json() == AUTH_MISSING_BODY


def test_production_blueprint_is_auth_gated_when_mounted_standalone():
    standalone = Flask(__name__)
    standalone.config["ANDIAMO_SERVER_PASSCODE"] = API_KEY
    standalone.register_blueprint(server_production.production_bp)
    client = standalone.test_client()

    rejected = client.get("/review/production/due")
    assert rejected.status_code == 401
    assert rejected.get_json() == AUTH_ERROR_BODY

    accepted = client.get("/review/production/due", headers={"X-API-Key": API_KEY})
    assert accepted.status_code == 400
    assert accepted.get_json() == {"error": "X-User-Id header is required"}


def _evaluate_request() -> dict[str, Any]:
    return {
        "user_id": "u1",
        "session_id": "s-1",
        "attempt_id": "a-1",
        "evaluation_id": "e-1",
        "key": "parlare",
        "prompt_id": "p-1",
        "attempt_number": 1,
        "input_mode": "text",
        "user_answer": "Ho parlato con il medico ieri.",
        "target_it": "Ho parlato con il medico ieri.",
        "active_tenses": ["passato prossimo"],
        "tagged_words": ["parlare"],
    }


def _valid_cluster(payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema_version": production_content_generator.PRODUCTION_CONTENT_SCHEMA_VERSION,
        "cluster_type": payload["cluster_type"],
        "target_words": payload["target_words"],
        "scenario": "Making plans in Torino",
        "prompts": [
            {
                "type": "scenario_production",
                "scenario": "Making plans in Torino",
                "prompt_en": "Say that you postponed the appointment anyway.",
                "target_it": "Ho rimandato comunque l'appuntamento.",
                "tagged_words": ["rimandare", "comunque"],
            }
        ],
    }


def _valid_reading_boost(payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema_version": production_content_generator.PRODUCTION_CONTENT_SCHEMA_VERSION,
        "cluster_type": "reading_boost",
        "target_words": payload["target_words"],
        "title": "Cambiare programma",
        "reading": "Marco ha rimandato comunque l'appuntamento in comune.",
        "gloss": [{"it": "rimandare", "en": "to postpone"}],
        "comprehension": [
            {
                "q": "Che cosa ha fatto Marco?",
                "choices": ["Ha rimandato l'appuntamento", "Ha perso il documento"],
                "answer_index": 0,
            }
        ],
        "production_followup": {
            "prompt_en": "Say that you postponed the appointment anyway.",
            "target_it": "Ho rimandato comunque l'appuntamento.",
        },
    }


def test_default_llm_call_corrects_user_answer_not_reference(monkeypatch):
    captured: dict[str, Any] = {}

    class FakeCompletions:
        def create(self, **kwargs: Any) -> Any:
            captured.update(kwargs)
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content=(
                                '{"is_valid_italian": true, "meaning_match": "same", '
                                '"grade": "correct", "feedback": "ok", '
                                '"corrected_target": null}'
                            )
                        )
                    )
                ]
            )

    class FakeClient:
        def __init__(self, api_key: str) -> None:
            self.api_key = api_key
            self.chat = SimpleNamespace(completions=FakeCompletions())

    monkeypatch.setitem(
        sys.modules,
        "groq",
        SimpleNamespace(Groq=lambda api_key: FakeClient(api_key)),
    )

    server_production._default_llm_call(
        {
            "target_it": "Ho parlato con il medico ieri.",
            "user_answer": "Ieri parlo con il medico.",
            "prompt_text": "Say that you spoke with the doctor yesterday.",
            "active_tenses": ["passato prossimo"],
            "tagged_words": ["parlare"],
        }
    )

    system_prompt = captured["messages"][0]["content"]
    assert captured["model"] == "llama-3.3-70b-versatile"
    assert "target Italian is one reference answer" in system_prompt
    assert "corrected_target must be a minimally corrected version" in system_prompt
    assert "Do not copy the reference target into corrected_target" in system_prompt
    assert "set corrected_target to null" in system_prompt


def test_default_llm_call_bounds_prompt_context(monkeypatch):
    captured: dict[str, Any] = {}

    class FakeCompletions:
        def create(self, **kwargs: Any) -> Any:
            captured.update(kwargs)
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content=(
                                '{"is_valid_italian": true, "meaning_match": "same", '
                                '"grade": "correct", "feedback": "ok", '
                                '"corrected_target": null}'
                            )
                        )
                    )
                ]
            )

    class FakeClient:
        def __init__(self, api_key: str) -> None:
            self.api_key = api_key
            self.chat = SimpleNamespace(completions=FakeCompletions())

    monkeypatch.setitem(
        sys.modules,
        "groq",
        SimpleNamespace(Groq=lambda api_key: FakeClient(api_key)),
    )

    server_production._default_llm_call(
        {
            "target_it": "t" * (production_evaluate.MAX_TARGET_IT_CHARS + 5),
            "user_answer": "u" * (production_evaluate.MAX_USER_ANSWER_CHARS + 5),
            "prompt_text": "p" * (production_evaluate.MAX_PROMPT_TEXT_CHARS + 5),
            "active_tenses": ["x" * 120] * (production_evaluate.MAX_CONTEXT_ITEMS + 3),
            "tagged_words": ["y" * 120] * (production_evaluate.MAX_CONTEXT_ITEMS + 3),
        }
    )

    user_prompt = captured["messages"][1]["content"]
    assert "t" * (production_evaluate.MAX_TARGET_IT_CHARS + 1) not in user_prompt
    assert "u" * (production_evaluate.MAX_USER_ANSWER_CHARS + 1) not in user_prompt
    assert "p" * (production_evaluate.MAX_PROMPT_TEXT_CHARS + 1) not in user_prompt
    assert user_prompt.count("x" * production_evaluate.MAX_CONTEXT_ITEM_CHARS) == (
        production_evaluate.MAX_CONTEXT_ITEMS
    )
    assert user_prompt.count("y" * production_evaluate.MAX_CONTEXT_ITEM_CHARS) == (
        production_evaluate.MAX_CONTEXT_ITEMS
    )


def test_default_llm_call_uses_groq_model_override(monkeypatch):
    captured: dict[str, Any] = {}

    class FakeCompletions:
        def create(self, **kwargs: Any) -> Any:
            captured.update(kwargs)
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content=(
                                '{"is_valid_italian": true, "meaning_match": "same", '
                                '"grade": "correct", "feedback": "ok", '
                                '"corrected_target": null}'
                            )
                        )
                    )
                ]
            )

    class FakeClient:
        def __init__(self, api_key: str) -> None:
            self.api_key = api_key
            self.chat = SimpleNamespace(completions=FakeCompletions())

    monkeypatch.setenv("GROQ_MODEL", "custom-model")
    monkeypatch.setitem(
        sys.modules,
        "groq",
        SimpleNamespace(Groq=lambda api_key: FakeClient(api_key)),
    )

    server_production._default_llm_call(
        {
            "target_it": "Vado.",
            "user_answer": "Vado.",
            "active_tenses": ["presente"],
            "tagged_words": ["andare"],
        }
    )

    assert captured["model"] == "custom-model"


def test_evaluate_requires_target_it(configured_app):
    body = _evaluate_request()
    del body["target_it"]

    response = app.test_client().post(
        "/review/production/evaluate", json=body, headers=HEADERS
    )

    assert response.status_code == 400
    payload = response.get_json()
    assert payload["error"] == "validation_failed"
    assert any("target_it" in detail for detail in payload["details"])


def test_evaluate_rejects_non_object_json(configured_app):
    response = app.test_client().post(
        "/review/production/evaluate", json=[1], headers=HEADERS
    )

    assert response.status_code == 400
    assert response.get_json() == {
        "error": "validation_failed",
        "details": ["request body must be a JSON object"],
    }


def test_evaluate_internal_errors_are_redacted(configured_app, monkeypatch):
    def _raise(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        raise RuntimeError("/tmp/private-evaluator-path")

    monkeypatch.setattr(production_evaluate, "process_evaluate", _raise)

    response = app.test_client().post(
        "/review/production/evaluate", json=_evaluate_request(), headers=HEADERS
    )

    assert response.status_code == 500
    assert response.get_json() == {"error": "internal_error"}


def test_cluster_budget_check_error_fails_closed(configured_app):
    ledger = LedgerStub(check_raises=True)
    app.config["COST_LEDGER"] = ledger
    app.config["CLUSTER_GENERATOR"] = _valid_cluster

    response = app.test_client().post(
        "/review/production/cluster", json=_cluster_request(), headers=HEADERS
    )

    assert response.status_code == 402
    assert response.get_json()["status"] == "budget_exceeded"
    assert ledger.charge_calls == 0


def test_cluster_charge_error_does_not_return_ready(configured_app):
    ledger = LedgerStub(charge_raises=True)
    app.config["COST_LEDGER"] = ledger
    app.config["CLUSTER_GENERATOR"] = _valid_cluster

    response = app.test_client().post(
        "/review/production/cluster", json=_cluster_request(), headers=HEADERS
    )

    assert response.status_code == 202
    payload = response.get_json()
    assert payload["status"] == "pending"
    assert payload["cluster"] is None
    assert ledger.charge_calls == 1


def test_reading_boost_budget_check_error_fails_closed(configured_app):
    ledger = LedgerStub(check_raises=True)
    app.config["COST_LEDGER"] = ledger
    app.config["CLUSTER_GENERATOR"] = _valid_reading_boost

    response = app.test_client().post(
        "/review/reading-boost", json=_reading_boost_request(), headers=HEADERS
    )

    assert response.status_code == 402
    assert response.get_json()["status"] == "budget_exceeded"
    assert ledger.charge_calls == 0


def test_reading_boost_charge_error_does_not_return_ready(configured_app):
    ledger = LedgerStub(charge_raises=True)
    app.config["COST_LEDGER"] = ledger
    app.config["CLUSTER_GENERATOR"] = _valid_reading_boost

    response = app.test_client().post(
        "/review/reading-boost", json=_reading_boost_request(), headers=HEADERS
    )

    assert response.status_code == 202
    payload = response.get_json()
    assert payload["status"] == "pending"
    assert payload["reading_boost"] is None
    assert ledger.charge_calls == 1


def test_clusters_seen_internal_errors_are_redacted(configured_app, monkeypatch):
    def _raise(*_args: Any, **_kwargs: Any) -> list[str]:
        raise RuntimeError("/tmp/private-user-store-path")

    monkeypatch.setattr(users_store, "read_clusters_seen", _raise)

    response = app.test_client().get("/user/u1/clusters-seen", headers=HEADERS)

    assert response.status_code == 500
    assert response.get_json() == {"error": "internal_error"}
