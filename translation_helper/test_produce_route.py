"""M2 hardening tests for POST /review/production/conjugation.

Covers auth, body validation, verb_count cap, and the global daily cost cap.
verbecc runs for real (local); only the Groq frame call is mocked.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import cost_ledger
import pytest
import server
from server import app

API_KEY = "test-key"
HEADERS = {"X-API-Key": API_KEY, "X-User-Id": "u1"}


def _verb_entry(key="parlare"):
    return {
        "canonical_key": key,
        "priority": "B1_CORE",
        "b1_category": "communication",
        "translation": f"to {key}",
        "verb_analysis": {"is_verb": True, "infinitive": key},
    }


def _mock_frame(monkeypatch):
    class FC:
        def create(self, **kwargs):
            payload = json.loads(kwargs["messages"][1]["content"])
            frames = [
                {
                    "verb": v["verb"],
                    "frame_it": "{SUBJ} {VERB} con il medico di famiglia",
                    "frame_en": "to speak with the family doctor",
                    "governed_prep": None,
                    "scenario": "health",
                }
                for v in payload.get("verbs", [])
            ]
            body = json.dumps({"frames": frames})
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=body))]
            )

    monkeypatch.setattr(
        server, "_get_groq_client",
        lambda: SimpleNamespace(chat=SimpleNamespace(completions=FC())),
    )


@pytest.fixture
def configured(tmp_path, monkeypatch):
    """App with API key + a real cost ledger; SRS seeded with many verbs."""
    srs = {k: _verb_entry(k) for k in (
        "parlare", "mangiare", "lavorare", "pensare", "guardare", "ascoltare",
        "studiare", "abitare", "comprare", "telefonare", "cucinare", "viaggiare",
        "camminare", "nuotare",
    )}
    srs_path = tmp_path / "srs_vocab.json"
    srs_path.write_text(json.dumps(srs), encoding="utf-8")
    monkeypatch.setattr(server, "SRS_VOCAB_FILE", str(srs_path))
    monkeypatch.setattr(server, "MISTAKES_FILE", str(tmp_path / "mistakes.jsonl"))
    monkeypatch.setattr(server, "SERVER_PASSCODE", API_KEY)
    monkeypatch.setattr(server, "LESSON_API_KEY", API_KEY)

    old = {
        k: app.config.get(k)
        for k in ("ANDIAMO_SERVER_PASSCODE", "LESSON_API_KEY", "COST_LEDGER")
    }
    app.config["ANDIAMO_SERVER_PASSCODE"] = API_KEY
    app.config["LESSON_API_KEY"] = API_KEY
    app.config["COST_LEDGER"] = cost_ledger.CostLedger(str(tmp_path))
    try:
        yield tmp_path
    finally:
        for k, v in old.items():
            if v is None:
                app.config.pop(k, None)
            else:
                app.config[k] = v


def _post(payload, headers=HEADERS):
    return app.test_client().post(
        "/review/production/conjugation", json=payload, headers=headers
    )


def test_requires_api_key(configured):
    r = _post({"tenses": ["presente", "imperfetto"]}, headers={"X-User-Id": "u1"})
    assert r.status_code == 401


def test_requires_user_id(configured):
    r = _post({"tenses": ["presente", "imperfetto"]}, headers={"X-API-Key": API_KEY})
    assert r.status_code == 400


def test_non_dict_body_returns_400(configured):
    r = app.test_client().post(
        "/review/production/conjugation", json=[1, 2, 3], headers=HEADERS
    )
    assert r.status_code == 400


def test_too_few_tenses_returns_400(configured):
    r = _post({"tenses": ["presente"], "canonical_keys": ["parlare"]})
    assert r.status_code == 400


def test_fast_mode_uses_deterministic_frames_without_llm(configured, monkeypatch):
    def fail_if_called(*args, **kwargs):
        raise AssertionError("fast mode must not call the frame LLM")

    monkeypatch.setattr(server, "_call_produce_frames_batch", fail_if_called)
    tenses = [
        "presente",
        "passato prossimo",
        "imperfetto",
        "futuro semplice",
        "condizionale presente",
        "trapassato prossimo",
    ]
    r = _post({
        "tenses": tenses,
        "canonical_keys": ["parlare"],
        "frame_mode": "deterministic",
    })
    assert r.status_code == 200
    body = r.get_json()
    assert body["frame_mode"] == "deterministic"
    assert body["tenses"] == tenses
    assert body["llm_calls"] == 0
    assert body["llm_cost_usd"] == 0.0
    assert body["verbs"]
    for verb in body["verbs"]:
        for card in verb["cards"]:
            assert card["expected"]
            assert card.get("preps") == {}
            assert not any(chip.startswith("<prep:") for chip in card.get("scrambled", []))


def test_fast_mode_rejects_answer_leaking_frame(configured, monkeypatch):
    monkeypatch.setattr(
        server,
        "_fast_produce_frame_for_verb",
        lambda _fold: ("{SUBJ} {VERB} parla ogni settimana", "to speak every week"),
    )

    r = _post({
        "tenses": ["presente"],
        "canonical_keys": ["parlare"],
        "frame_mode": "deterministic",
        "persons": ["lui/lei"],
    })

    assert r.status_code == 200
    body = r.get_json()
    assert body["verbs"] == []
    assert any(
        item.get("canonical_key") == "parlare"
        and item.get("reason_code") == "fast_frame_leaks_verb"
        for item in body["skipped"]
    )


def test_fast_mode_accepts_comma_string_persons(configured):
    r = _post({
        "tenses": ["presente"],
        "canonical_keys": ["parlare"],
        "frame_mode": "deterministic",
        "persons": "lui/lei",
    })

    assert r.status_code == 200
    cards = r.get_json()["verbs"][0]["cards"]
    assert {card["person"] for card in cards} == {"lui/lei"}


def test_verb_count_clamped_to_12(configured, monkeypatch):
    _mock_frame(monkeypatch)
    keys = ["parlare", "mangiare", "lavorare", "pensare", "guardare", "ascoltare",
            "studiare", "abitare", "comprare", "telefonare", "cucinare", "viaggiare",
            "camminare", "nuotare"]
    r = _post({"tenses": ["presente", "imperfetto"], "verb_count": 50, "canonical_keys": keys})
    assert r.status_code == 200
    body = r.get_json()
    assert body["requested_verb_count"] == 12
    assert body["requested_count"] <= 12  # at most 12 verbs processed
    assert body["llm_calls"] <= 12        # one frame call per verb, bounded


def test_oversized_canonical_keys_returns_400(configured):
    r = _post({"tenses": ["presente", "imperfetto"], "canonical_keys": ["x"] * 1001})
    assert r.status_code == 400


def test_unsupported_only_tenses_not_charged(configured, monkeypatch):
    # Only produce-unsupported tenses -> zero LLM calls -> no pre-charge, so even a
    # tiny cap must NOT 402; returns 200 with llm_calls == 0.
    _mock_frame(monkeypatch)
    monkeypatch.setenv("GLOBAL_DAILY_CAP_USD", "0.0001")
    r = _post({
        "tenses": ["congiuntivo presente", "imperativo"],
        "canonical_keys": ["parlare"],
    })
    assert r.status_code == 200
    assert r.get_json()["llm_calls"] == 0


def test_over_global_cap_returns_402(configured, monkeypatch):
    _mock_frame(monkeypatch)
    monkeypatch.setenv("GLOBAL_DAILY_CAP_USD", "0.001")  # below the flat batch reservation (0.02)
    r = _post({"tenses": ["presente", "imperfetto"], "canonical_keys": ["parlare"]})
    assert r.status_code == 402
    assert r.get_json()["error"] == "LLM_BUDGET_EXCEEDED"


def test_all_ineligible_keys_not_charged(configured, monkeypatch):
    # All keys are non-verbs -> generator makes no LLM call -> must NOT pre-charge,
    # so even a tiny cap returns 200 (no false 402), with no verbs.
    _mock_frame(monkeypatch)
    monkeypatch.setenv("GLOBAL_DAILY_CAP_USD", "0.0001")
    r = _post({"tenses": ["presente", "imperfetto"], "canonical_keys": ["casa", "bello"]})
    assert r.status_code == 200
    body = r.get_json()
    assert body["verbs"] == [] and body["llm_calls"] == 0


def test_happy_path_settles_ledger(configured, monkeypatch):
    _mock_frame(monkeypatch)
    r = _post({"tenses": ["presente", "imperfetto"], "canonical_keys": ["parlare", "mangiare"]})
    assert r.status_code == 200
    body = r.get_json()
    assert body["verbs"] and body["llm_calls"] == 1  # ONE batched call for both verbs
    assert "llm_cost_usd" in body
    # ledger settled to the actual batch cost; the up-front reservation is refunded down
    # so no charge dangles (mock has no usage -> cost 0).
    ledger = app.config["COST_LEDGER"]
    if hasattr(ledger, "get_today_spend"):
        assert ledger.get_today_spend() == pytest.approx(body["llm_cost_usd"], abs=1e-9)
