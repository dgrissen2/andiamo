"""Tests for the deterministic Italian conjugator (verbecc-backed).

Combines the lesson-quiz gold-form tests with the produce-mode coverage. The
conjugator is shared: the lesson quiz uses the 8 app tenses, and produce mode
additionally uses ``presente`` (added to ``_TENSE_MAP``). Adding ``presente`` does
NOT change quiz behavior — the quiz gates conjugation on its own ``enabled_tenses``
set and never calls ``supported_tenses()``.
"""

from __future__ import annotations

import conjugator as C
import pytest
from conjugator import conjugate_answer, normalize_person, supported_tenses

# The app tenses produce can select. All must be conjugable by verbecc.
PRODUCE_TENSES = [
    "presente",
    "passato prossimo",
    "imperfetto",
    "futuro semplice",
    "condizionale presente",
    "trapassato prossimo",
    "imperativo",
    "congiuntivo presente",
    "congiuntivo imperfetto",
]


def test_supported_tenses_match_app_settings():
    # The 8 quiz tenses + 'presente' (produce mode). 'presente' is conjugable but is
    # never offered to the lesson quiz (which gates on its own enabled_tenses).
    assert supported_tenses() == {
        "presente",
        "passato prossimo",
        "imperfetto",
        "futuro semplice",
        "condizionale presente",
        "trapassato prossimo",
        "imperativo",
        "congiuntivo presente",
        "congiuntivo imperfetto",
    }


def test_normalize_person():
    assert normalize_person("io") == ("1", "s")
    assert normalize_person("loro") == ("3", "p")
    assert normalize_person("3p") == ("3", "p")
    assert normalize_person(None) is None


@pytest.mark.parametrize(
    "inf, tense, kw, expected",
    [
        # The original bug: irregular participle, never "smettuto".
        ("smettere", "passato prossimo", {"person": "io"}, "ho smesso"),
        ("smettere", "passato prossimo", {"person": "lui", "aux_in_sentence": True}, "smesso"),
        # essere auxiliary + participle agreement ("the helpers").
        ("andare", "passato prossimo", {"person": "lei", "gender": "f"}, "è andata"),
        ("andare", "passato prossimo", {"person": "io", "gender": "f"}, "sono andata"),
        ("andare", "passato prossimo", {"person": "loro", "gender": "f", "aux_in_sentence": True}, "andate"),
        # irregular simple tenses (where a hand table would struggle).
        ("fare", "imperfetto", {"person": "io"}, "facevo"),
        ("fare", "congiuntivo presente", {"person": "io"}, "faccia"),
        ("fare", "congiuntivo imperfetto", {"person": "io"}, "facessi"),
        ("essere", "congiuntivo presente", {"person": "io"}, "sia"),
        ("parlare", "futuro semplice", {"person": "io"}, "parlerò"),
        ("parlare", "condizionale presente", {"person": "io"}, "parlerei"),
        # governed infinitive slot -> the infinitive itself.
        ("fumare", "passato prossimo", {"governed": True}, "fumare"),
    ],
)
def test_conjugate_answer_gold_forms(inf, tense, kw, expected):
    got = conjugate_answer(inf, tense, **kw)
    assert got == expected, f"{inf} {tense} {kw}: got {got!r}, want {expected!r}"


def test_no_pronoun_or_che_leakage():
    for t in ("imperfetto", "congiuntivo presente", "condizionale presente"):
        form = conjugate_answer("parlare", t, person="io")
        assert form is not None
        assert not form.lower().startswith(("io ", "che "))


# ── produce-mode coverage ─────────────────────────────────────────────────────
def test_presente_now_mapped():
    # presente was previously absent from _TENSE_MAP (returned None); produce added it.
    assert "presente" in C.supported_tenses()
    assert C.conjugate_answer("parlare", "presente", person="io") == "parlo"
    assert C.conjugate_answer("parlare", "presente", person="tu") == "parli"


def test_produce_tenses_subset_of_supported():
    missing = [t for t in PRODUCE_TENSES if t not in C.supported_tenses()]
    assert missing == [], f"produce tenses not supported by conjugator: {missing}"


def test_cells_the_llms_got_wrong_are_correct():
    # congiuntivo (8b gave indicative 'finisce')
    assert C.conjugate_answer("finire", "congiuntivo presente", person="lui") == "finisca"
    # reflexive compound (scout dropped the clitic)
    assert C.conjugate_answer("alzarsi", "presente", person="io") == "mi alzo"
    assert C.conjugate_answer("alzarsi", "passato prossimo", person="noi") == "ci siamo alzati"
    assert C.conjugate_answer("alzarsi", "passato prossimo", person="io", gender="f") == "mi sono alzata"
    # irregular participle
    assert C.conjugate_answer("smettere", "passato prossimo", person="io") == "ho smesso"


def test_essere_compound_gender_agreement():
    assert C.conjugate_answer("andare", "passato prossimo", person="io", gender="m") == "sono andato"
    assert C.conjugate_answer("andare", "passato prossimo", person="io", gender="f") == "sono andata"


def test_simple_tenses_strip_subject_pronoun():
    assert C.conjugate_answer("parlare", "imperfetto", person="voi") == "parlavate"
    assert C.conjugate_answer("parlare", "futuro semplice", person="loro") == "parleranno"
    assert C.conjugate_answer("finire", "presente", person="tu") == "finisci"


def test_governed_returns_infinitive():
    assert C.conjugate_answer("parlare", "presente", governed=True) == "parlare"


def test_unconjugable_returns_none():
    # Unmapped tense -> None (skip path); garbage verb -> None or empty.
    assert C.conjugate_answer("parlare", "passato remoto", person="io") is None
    assert C.conjugate_answer("", "presente", person="io") is None
