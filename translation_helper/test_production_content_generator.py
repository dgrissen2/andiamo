"""Tests for shared production content generation validation."""

import json

import production_content_generator as generator
import pytest


def _variations():
    return [
        {
            "prompt_en": "Say that you are speaking with the doctor tomorrow.",
            "target_it": "Parlo con il medico domani.",
            "tense": "presente",
            "person": "1st_person_singular",
        },
        {
            "prompt_en": "Say that she spoke with the doctor yesterday.",
            "target_it": "Ha parlato con il medico ieri.",
            "tense": "passato prossimo",
            "person": "3rd_person_singular",
        },
        {
            "prompt_en": "Say that you would speak politely with the doctor.",
            "target_it": "Parlerei con il medico.",
            "tense": "condizionale presente",
            "person": "1st_person_singular",
        },
    ]


def test_validate_production_assets_rejects_stub_marker():
    payload = {
        "anchor_sentence_it": "Io uso parlare ogni giorno.",
        "anchor_sentence_en": "I use to speak every day.",
        "schema_version": generator.PRODUCTION_CONTENT_SCHEMA_VERSION,
        "variations": [{"prompt_en": "Say 'to speak'", "target_it": "parlare"}],
    }
    with pytest.raises(ValueError, match="placeholder"):
        generator.validate_production_assets(payload)


def test_validate_production_assets_accepts_real_shape():
    payload = {
        "anchor_sentence_it": "Parlo con il medico domani.",
        "anchor_sentence_en": "I am speaking with the doctor tomorrow.",
        "schema_version": generator.PRODUCTION_CONTENT_SCHEMA_VERSION,
        "variations": _variations(),
    }
    result = generator.validate_production_assets(payload)
    assert result["difficulty"] == "medium"
    assert result["priority_score"] == 0.5


def test_validate_production_assets_rejects_vague_variation_prompt():
    payload = {
        "anchor_sentence_it": "Assaggio i tortellini domani.",
        "anchor_sentence_en": "I will taste the tortellini tomorrow.",
        "schema_version": generator.PRODUCTION_CONTENT_SCHEMA_VERSION,
        "variations": [
            {
                "prompt_en": "Describe what you will do at a restaurant tomorrow.",
                "target_it": "Assaggerò i tortellini domani.",
                "tense": "futuro semplice",
                "person": "1st_person_singular",
            },
            *_variations(),
        ],
    }
    with pytest.raises(ValueError, match="open-ended"):
        generator.validate_production_assets(payload)


def test_validate_production_assets_allows_closed_cue_with_talk_about_phrase():
    payload = {
        "anchor_sentence_it": "Non voglio parlare della riunione.",
        "anchor_sentence_en": "I do not want to talk about the meeting.",
        "schema_version": generator.PRODUCTION_CONTENT_SCHEMA_VERSION,
        "variations": [
            {
                "prompt_en": "Say that you do not want to talk about the meeting.",
                "target_it": "Non voglio parlare della riunione.",
                "tense": "presente",
                "person": "1st_person_singular",
            },
            *_variations(),
        ],
    }
    assert generator.validate_production_assets(payload)["anchor_sentence_it"]


def test_validate_production_assets_rejects_loose_say_cue():
    payload = {
        "anchor_sentence_it": "Parlo con il medico domani.",
        "anchor_sentence_en": "I am speaking with the doctor tomorrow.",
        "schema_version": generator.PRODUCTION_CONTENT_SCHEMA_VERSION,
        "variations": [
            {
                "prompt_en": "Say something about your weekend.",
                "target_it": "Parlo con il medico domani.",
                "tense": "presente",
                "person": "1st_person_singular",
            },
            *_variations(),
        ],
    }
    with pytest.raises(ValueError, match="closed"):
        generator.validate_production_assets(payload)


def test_validate_production_assets_rejects_wrapped_vague_cue():
    payload = {
        "anchor_sentence_it": "Assaggio i tortellini domani.",
        "anchor_sentence_en": "I will taste the tortellini tomorrow.",
        "schema_version": generator.PRODUCTION_CONTENT_SCHEMA_VERSION,
        "variations": [
            {
                "prompt_en": "Now say: describe what you will do at a restaurant tomorrow.",
                "target_it": "Assaggerò i tortellini domani.",
                "tense": "futuro semplice",
                "person": "1st_person_singular",
            },
            *_variations(),
        ],
    }
    with pytest.raises(ValueError, match="open-ended"):
        generator.validate_production_assets(payload)


def test_validate_production_assets_rejects_stale_schema_version():
    payload = {
        "anchor_sentence_it": "Parlo con il medico domani.",
        "anchor_sentence_en": "I am speaking with the doctor tomorrow.",
        "variations": _variations(),
    }
    with pytest.raises(ValueError, match="schema_version"):
        generator.validate_production_assets(payload)


def test_validate_cluster_payload_rejects_stub_marker():
    payload = {
        "schema_version": generator.PRODUCTION_CONTENT_SCHEMA_VERSION,
        "cluster_type": "production",
        "target_words": ["andare"],
        "prompts": [{"prompt_en": "Use these words: andare", "target_it": "Vado."}],
    }
    with pytest.raises(ValueError, match="placeholder"):
        generator.validate_cluster_payload(payload)


def test_validate_reading_boost_payload_accepts_real_shape():
    payload = {
        "schema_version": generator.PRODUCTION_CONTENT_SCHEMA_VERSION,
        "cluster_type": "reading_boost",
        "target_words": ["andare"],
        "reading": "Domani vado in questura per chiedere informazioni.",
        "gloss": [{"it": "andare", "en": "to go"}],
        "comprehension": [
            {"q": "Where is the person going?", "choices": ["Questura", "Bar"], "answer_index": 0}
        ],
        "production_followup": {
            "prompt_en": "Say that you are going to the police office tomorrow.",
            "target_it": "Domani vado in questura.",
        },
    }
    assert generator.validate_cluster_payload(payload)["cluster_type"] == "reading_boost"


def test_validate_reading_boost_payload_rejects_non_object_followup():
    payload = {
        "schema_version": generator.PRODUCTION_CONTENT_SCHEMA_VERSION,
        "cluster_type": "reading_boost",
        "target_words": ["andare"],
        "reading": "Domani vado in questura per chiedere informazioni.",
        "gloss": [{"it": "andare", "en": "to go"}],
        "comprehension": [
            {"q": "Where is the person going?", "choices": ["Questura", "Bar"], "answer_index": 0}
        ],
        "production_followup": "Say that you are going tomorrow.",
    }
    with pytest.raises(ValueError, match="followup"):
        generator.validate_cluster_payload(payload)


def test_validate_cluster_payload_requires_target_it():
    payload = {
        "schema_version": generator.PRODUCTION_CONTENT_SCHEMA_VERSION,
        "cluster_type": "production",
        "target_words": ["andare"],
        "prompts": [{"prompt_en": "Say that you are going to the office."}],
    }
    with pytest.raises(ValueError, match="target_it"):
        generator.validate_cluster_payload(payload)


def test_validate_scenario_cluster_requires_scenario_context():
    payload = {
        "schema_version": generator.PRODUCTION_CONTENT_SCHEMA_VERSION,
        "cluster_type": "scenario",
        "target_words": ["documento"],
        "prompts": [
            {
                "prompt_en": "Say that you have an appointment.",
                "target_it": "Ho un appuntamento.",
            }
        ],
    }
    with pytest.raises(ValueError, match="scenario context"):
        generator.validate_cluster_payload(payload)


def test_validate_scenario_cluster_accepts_real_shape():
    payload = {
        "schema_version": generator.PRODUCTION_CONTENT_SCHEMA_VERSION,
        "cluster_type": "scenario",
        "target_words": ["documento"],
        "prompts": [
            {
                "type": "scenario_production",
                "scenario": "At the comune office",
                "prompt_en": "Say that you need to renew your document.",
                "target_it": "Devo rinnovare il documento.",
            }
        ],
    }
    assert generator.validate_cluster_payload(payload)["prompts"][0]["scenario"]


def test_generate_production_assets_passes_b1_category_context(monkeypatch):
    captured = {}

    def _fake_call(_instructions, prompt):
        captured["prompt"] = json.loads(prompt)
        return {
            "anchor_sentence_it": "Devo spostare l'appuntamento a domani.",
            "anchor_sentence_en": "I need to move the appointment to tomorrow.",
            "variations": _variations(),
            "b1_category": "making_plans",
        }

    monkeypatch.setattr(generator, "_call_openai_json", _fake_call)

    result = generator.generate_production_assets(
        {
            "canonical_key": "spostare",
            "translation": "to move/reschedule",
            "b1_category": "making_plans",
        },
        settings={"active_tenses": ["presente", "passato prossimo"]},
    )

    assert result["anchor_sentence_it"]
    assert result["schema_version"] == generator.PRODUCTION_CONTENT_SCHEMA_VERSION
    assert "json" in captured["prompt"]["output_contract"].lower()
    assert captured["prompt"]["b1_category_context"]["category_id"] == "making_plans"
    assert captured["prompt"]["active_tenses"] == [
        "presente",
        "passato prossimo",
    ]
    assert "tense" in captured["prompt"]["required_schema"]["variations"][0]
    assert (
        "Ask a friend to postpone dinner"
        in captured["prompt"]["b1_category_context"]["common_scenarios"]
    )


def test_generate_cluster_payload_passes_b1_category_context(monkeypatch):
    captured = {}

    def _fake_call(_instructions, prompt):
        captured["prompt"] = json.loads(prompt)
        return {
            "cluster_type": "scenario",
            "schema_version": generator.PRODUCTION_CONTENT_SCHEMA_VERSION,
            "target_words": ["spostare", "appuntamento"],
            "prompts": [
                {
                    "type": "scenario_production",
                    "scenario": "Ask a friend to postpone dinner",
                    "prompt_en": "Say that you need to move the appointment.",
                    "target_it": "Devo spostare l'appuntamento.",
                    "target_words": ["spostare", "appuntamento"],
                }
            ],
        }

    monkeypatch.setattr(generator, "_call_openai_json", _fake_call)

    result = generator.generate_cluster_payload(
        {
            "cluster_type": "scenario",
            "target_words": ["spostare", "appuntamento"],
            "extra": {
                "category": "making_plans",
                "active_tenses": ["passato prossimo", "imperfetto"],
            },
        }
    )

    assert result["prompts"][0]["target_it"]
    assert result["schema_version"] == generator.PRODUCTION_CONTENT_SCHEMA_VERSION
    assert captured["prompt"]["b1_category_context"]["category_id"] == "making_plans"
    assert captured["prompt"]["active_tenses"] == [
        "passato prossimo",
        "imperfetto",
    ]
