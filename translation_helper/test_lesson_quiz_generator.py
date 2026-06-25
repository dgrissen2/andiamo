"""Tests for the transcript-anchored lesson quiz generator (deterministic answers)."""

from __future__ import annotations

import json

import pytest
from lesson_quiz_generator import (
    QUIZ_SCHEMA_VERSION,
    QuizGenerationError,
    generate_quiz,
    render_exercises_md,
    validate_structure,
)


def _conj(infinitive, tense, **kw):
    item = {
        "before": kw.get("before", "Lui"),
        "infinitive": infinitive,
        "after": kw.get("after", ""),
        "tense": tense,
        "person": kw.get("person", "lui"),
        "number": kw.get("number", "s"),
        "gender": kw.get("gender", "m"),
        "governed": kw.get("governed", False),
        "aux_in_sentence": kw.get("aux_in_sentence", False),
        "answer": kw.get("answer", "FALLBACK"),
    }
    return item


def _valid_quiz() -> dict:
    return {
        "comprehension": [
            {"q": "Cosa fa Giulia?", "options": ["a", "b", "c", "d"], "answer": "B"}
            for _ in range(5)
        ],
        "conjugation": [
            _conj(
                "iniziare",
                "passato prossimo",
                before="Giulia",
                after="a risparmiare",
                person="lei",
                gender="f",
            ),
            _conj("fumare", "passato prossimo", before="Marco ha smesso di", governed=True),
        ],
        "analysis": [
            {"q": "Perché?", "options": ["a", "b", "c", "d"], "answer": "C"},
            {"q": "Quando?", "options": ["a", "b", "c", "d"], "answer": "A"},
        ],
    }


def _llm_returning(quiz):
    return lambda _prompt: json.dumps(quiz)


# ─── validate_structure ───


def test_validate_structure_passes():
    assert validate_structure(_valid_quiz()) == []


def test_validate_structure_flags_bad_options_and_non_dict():
    quiz = _valid_quiz()
    quiz["comprehension"][0]["options"] = ["x", "y"]
    quiz["conjugation"][0] = "garbage"
    problems = validate_structure(quiz)
    assert any("4 options" in p for p in problems)
    assert any("must be an object" in p for p in problems)


# ─── deterministic conjugation answers (real verbecc) ───


def test_generate_quiz_computes_correct_conjugations():
    out = generate_quiz(
        "Daily Life",
        [{"speaker": "Giulia", "spoken_text": "Ciao"}],
        ["passato prossimo"],
        call_llm=_llm_returning(_valid_quiz()),
    )
    # 'iniziare' passato prossimo (avere) -> 'ha iniziato'; governed 'fumare' -> infinitive.
    assert out["schema_version"] == QUIZ_SCHEMA_VERSION
    assert "1. ha iniziato" in out["answers"]
    assert "2. fumare" in out["answers"]
    assert "smettuto" not in out["answers"]


def test_generate_quiz_fixes_the_smettuto_bug():
    quiz = _valid_quiz()
    # Main-verb passato prossimo with the auxiliary already in the sentence -> participle only.
    quiz["conjugation"] = [
        _conj(
            "smettere",
            "passato prossimo",
            before="Matteo ha",
            after="di leggere",
            person="lui",
            aux_in_sentence=True,
            answer="smettuto",
        ),
    ]
    out = generate_quiz(
        "Daily Life",
        [{"speaker": "M", "spoken_text": "x"}],
        ["passato prossimo"],
        call_llm=_llm_returning(quiz),
    )
    assert "1. smesso" in out["answers"]
    assert "smettuto" not in out["answers"]


def test_generate_quiz_overrides_mislabeled_governed_from_before():
    """Live-found bug: the model marks 'ho ___ (smettere) di fumare' as governed
    (misled by the trailing 'di fumare') and would ship the infinitive. The
    auxiliary 'ho' immediately before the blank must force the participle."""
    quiz = _valid_quiz()
    quiz["conjugation"] = [
        _conj(
            "smettere",
            "passato prossimo",
            before="Ieri ho",
            after="di fumare",
            person="lui",
            governed=True,
            aux_in_sentence=False,
            answer="smettere",
        ),
    ]
    out = generate_quiz(
        "Salute",
        [{"speaker": "M", "spoken_text": "x"}],
        ["passato prossimo"],
        call_llm=_llm_returning(quiz),
    )
    assert "1. smesso" in out["answers"]
    assert "smettere" not in out["answers"].split("Esercizio 3")[0]
    assert (
        "Hint: tense: passato prossimo · person: lui · blank: participle only" in out["exercises"]
    )
    assert "Hint: infinitive governed by the preceding verb" not in out["exercises"]


def test_generate_quiz_keeps_governed_infinitive_after_preposition():
    """The mirror case: 'ha smesso di ___ (fumare)' — 'di' before the blank
    governs an infinitive even if the model forgot to set governed."""
    quiz = _valid_quiz()
    quiz["conjugation"] = [
        _conj(
            "fumare",
            "passato prossimo",
            before="Marco ha smesso di",
            after="",
            governed=False,
            answer="ha fumato",
        ),
    ]
    out = generate_quiz(
        "Salute",
        [{"speaker": "M", "spoken_text": "x"}],
        ["passato prossimo"],
        call_llm=_llm_returning(quiz),
    )
    assert "1. fumare" in out["answers"]
    assert "Hint: infinitive governed by the preceding verb" in out["exercises"]
    assert "blank: participle only" not in out["exercises"]


def test_generate_quiz_conditional_modal_governs_infinitive():
    """Review-found 'Vorrei correrò': 'vorrei' before the blank governs an
    infinitive, so the answer must be 'correre', not a conjugated future."""
    quiz = _valid_quiz()
    quiz["conjugation"] = [
        _conj(
            "correre",
            "futuro semplice",
            before="Domani vorrei",
            after="al parco",
            governed=False,
            answer="correrò",
        ),
    ]
    out = generate_quiz(
        "Salute",
        [{"speaker": "M", "spoken_text": "x"}],
        ["futuro semplice"],
        call_llm=_llm_returning(quiz),
    )
    assert "1. correre" in out["answers"]


def test_generate_quiz_rejects_subjunctive_context_without_congiuntivo():
    """Review-found 'Penso che andrò': a subjunctive trigger with a
    non-congiuntivo tense must be rejected rather than ship wrong Italian."""
    quiz = _valid_quiz()
    quiz["conjugation"] = [
        _conj(
            "andare",
            "futuro semplice",
            before="Penso che",
            after="dal medico",
            person="io",
            governed=False,
            answer="andrò",
        ),
    ]
    with pytest.raises(QuizGenerationError, match="congiuntivo"):
        generate_quiz(
            "Salute",
            [{"speaker": "M", "spoken_text": "x"}],
            ["futuro semplice"],
            call_llm=_llm_returning(quiz),
            max_attempts=2,
        )


def test_generate_quiz_essere_agreement():
    quiz = _valid_quiz()
    quiz["conjugation"] = [
        _conj(
            "andare",
            "passato prossimo",
            before="Genevra",
            after="al lago",
            person="lei",
            gender="f",
        ),
    ]
    out = generate_quiz(
        "Daily Life",
        [{"speaker": "G", "spoken_text": "x"}],
        ["passato prossimo"],
        call_llm=_llm_returning(quiz),
    )
    assert "1. è andata" in out["answers"]


def test_generate_quiz_rejects_off_tense_answers_no_fallback():
    quiz = _valid_quiz()
    # 'presente' is not in the selected tenses -> must NOT ship the model's guess.
    quiz["conjugation"] = [
        _conj("parlare", "presente", person="io", answer="parlo"),
    ]
    with pytest.raises(QuizGenerationError, match="not in selected tenses"):
        generate_quiz(
            "Daily Life",
            [{"speaker": "G", "spoken_text": "x"}],
            ["passato prossimo"],
            call_llm=_llm_returning(quiz),
            max_attempts=2,
        )


def test_render_exercises_md_includes_conjugation_hints():
    md = render_exercises_md("Daily Life", _valid_quiz())
    lines = md.splitlines()
    assert "## Esercizio 1: Comprensione" in md
    assert "## Esercizio 2: Vocabolario e Grammatica" in md
    assert "_____ (iniziare)" in md
    assert "   Hint: tense: passato prossimo · person: lei" in lines
    assert "   Hint: infinitive governed by the preceding verb" in lines
    assert "   A) a" in md


def test_render_exercises_md_keeps_hint_values_on_one_line():
    quiz = _valid_quiz()
    quiz["conjugation"] = [
        _conj("parlare", "Passato\nProssimo", person="Lui\nLei"),
    ]

    md = render_exercises_md("Daily Life", quiz)

    assert "Hint: tense: passato prossimo · person: lui lei" in md


def test_render_exercises_md_derives_hint_slot_flags_from_sentence():
    quiz = _valid_quiz()
    quiz["conjugation"] = [
        _conj(
            "smettere",
            "passato prossimo",
            before="Ieri ho",
            after="di fumare",
            governed=True,
            aux_in_sentence=False,
        ),
    ]

    md = render_exercises_md("Daily Life", quiz)

    assert "Hint: tense: passato prossimo · person: lui · blank: participle only" in md
    assert "Hint: infinitive governed by the preceding verb" not in md


def test_render_exercises_md_omits_empty_hints():
    quiz = _valid_quiz()
    quiz["conjugation"] = [
        _conj("parlare", "", person="", governed=False, aux_in_sentence=False),
    ]

    md = render_exercises_md("Daily Life", quiz)

    assert "Hint:" not in md


def test_render_exercises_md_uses_model_aux_flag_when_sentence_is_neutral():
    quiz = _valid_quiz()
    quiz["conjugation"] = [
        _conj("andare", "passato prossimo", before="Lei", person="lei", aux_in_sentence=True),
    ]

    md = render_exercises_md("Daily Life", quiz)

    assert "Hint: tense: passato prossimo · person: lei · blank: participle only" in md


def test_generate_quiz_raises_after_structural_failures():
    bad = _valid_quiz()
    bad["conjugation"] = []
    with pytest.raises(QuizGenerationError):
        generate_quiz(
            "Daily Life",
            [{"speaker": "G", "spoken_text": "x"}],
            ["passato prossimo"],
            call_llm=_llm_returning(bad),
            max_attempts=2,
        )
