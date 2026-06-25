"""Tests for lesson_generator._build_production_followups (E.7)."""

import lesson_generator


def test_empty_content_returns_empty_list():
    assert lesson_generator._build_production_followups({}) == []


def test_missing_answers_returns_empty():
    content = {"exercises": [{"prompt_en": "Say hello"}]}
    assert lesson_generator._build_production_followups(content) == []


def test_basic_paraphrase_followup_extraction():
    content = {
        "exercises": [
            {"prompt_en": "How do you order a coffee?", "tenses": ["presente"]},
        ],
        "answers": [
            {"italian": "Vorrei un caffè, per favore."},
        ],
    }
    out = lesson_generator._build_production_followups(content)
    assert len(out) == 1
    assert out[0]["type"] == "paraphrase"
    assert out[0]["prompt_en"] == "How do you order a coffee?"
    assert out[0]["target_it"] == "Vorrei un caffè, per favore."
    assert out[0]["active_tenses"] == ["presente"]


def test_skips_exercises_without_any_prompt_field():
    content = {
        "exercises": [
            {"unrelated": "no prompt fields at all"},
            {"prompt_en": "Real prompt"},
        ],
        "answers": [{"italian": "x"}, {"italian": "Vado al bar."}],
    }
    out = lesson_generator._build_production_followups(content)
    assert len(out) == 1
    assert out[0]["prompt_en"] == "Real prompt"


def test_skips_exercises_without_target_it():
    content = {
        "exercises": [{"prompt_en": "Missing answer"}],
        "answers": [{}],
    }
    assert lesson_generator._build_production_followups(content) == []


def test_handles_non_dict_exercises_gracefully():
    content = {"exercises": ["just a string"], "answers": [{"italian": "x"}]}
    assert lesson_generator._build_production_followups(content) == []


def test_handles_non_list_input():
    assert lesson_generator._build_production_followups({"exercises": None}) == []
    assert lesson_generator._build_production_followups({"exercises": "x", "answers": []}) == []


def test_tagged_words_propagated():
    content = {
        "exercises": [
            {"prompt_en": "x", "tagged_words": ["andare", "venire"]},
        ],
        "answers": [{"italian": "y"}],
    }
    out = lesson_generator._build_production_followups(content)
    assert out[0]["tagged_words"] == ["andare", "venire"]


def test_uses_question_as_fallback_for_prompt():
    content = {
        "exercises": [{"question": "Old field name"}],
        "answers": [{"italian": "y"}],
    }
    out = lesson_generator._build_production_followups(content)
    assert out[0]["prompt_en"] == "Old field name"


def test_uses_answer_field_as_fallback_for_target():
    content = {
        "exercises": [{"prompt_en": "x"}],
        "answers": [{"answer": "Risposta italiana."}],
    }
    out = lesson_generator._build_production_followups(content)
    assert out[0]["target_it"] == "Risposta italiana."
