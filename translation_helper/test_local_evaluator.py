"""Tests for local_evaluator.py — strict drill evaluation."""

import local_evaluator

# ─── anchor recall ───


def test_anchor_exact_match():
    result = local_evaluator.evaluate_anchor("parlare", "parlare")
    assert result["verdict"] == "correct"
    assert result["confidence"] == 1.0
    assert result["evaluation_source"] == "local"


def test_anchor_case_insensitive():
    result = local_evaluator.evaluate_anchor("Parlare", "parlare")
    assert result["verdict"] == "correct"


def test_anchor_with_punctuation():
    result = local_evaluator.evaluate_anchor("parlare!", "parlare")
    assert result["verdict"] == "correct"


def test_anchor_with_leading_trailing_space():
    result = local_evaluator.evaluate_anchor("  parlare  ", "parlare")
    assert result["verdict"] == "correct"


def test_anchor_accent_exact():
    result = local_evaluator.evaluate_anchor("perché", "perché")
    assert result["verdict"] == "correct"
    assert result["confidence"] == 1.0


def test_anchor_accent_fuzzy():
    result = local_evaluator.evaluate_anchor("perche", "perché")
    assert result["verdict"] == "correct"
    assert result["confidence"] >= 0.85


def test_anchor_wrong_answer():
    result = local_evaluator.evaluate_anchor("mangiare", "parlare")
    assert result["verdict"] == "incorrect"


def test_anchor_close_typo():
    result = local_evaluator.evaluate_anchor("parlre", "parlare")
    assert result["verdict"] == "correct"
    assert result["confidence"] >= 0.85


def test_anchor_distant_answer():
    result = local_evaluator.evaluate_anchor("xyz", "parlare")
    assert result["verdict"] == "incorrect"


# ─── cloze ───


def test_cloze_exact_match():
    result = local_evaluator.evaluate_cloze("mangiare", "mangiare")
    assert result["verdict"] == "correct"
    assert result["confidence"] == 1.0


def test_cloze_wrong_word():
    result = local_evaluator.evaluate_cloze("dormire", "mangiare")
    assert result["verdict"] == "incorrect"


def test_cloze_accent_tolerance():
    result = local_evaluator.evaluate_cloze("citta", "città")
    assert result["verdict"] == "correct"


def test_cloze_case_insensitive():
    result = local_evaluator.evaluate_cloze("Mangiare", "mangiare")
    assert result["verdict"] == "correct"


# ─── fast phrase ───


def test_fast_phrase_exact():
    result = local_evaluator.evaluate_fast_phrase("mi piace molto", "mi piace molto")
    assert result["verdict"] == "correct"
    assert result["confidence"] == 1.0


def test_fast_phrase_minor_typo():
    result = local_evaluator.evaluate_fast_phrase("mi piace molt", "mi piace molto")
    assert result["verdict"] == "correct"
    assert result["confidence"] >= 0.85


def test_fast_phrase_wrong():
    result = local_evaluator.evaluate_fast_phrase("buongiorno", "mi piace molto")
    assert result["verdict"] == "incorrect"


def test_fast_phrase_accent_tolerance():
    result = local_evaluator.evaluate_fast_phrase("non e possibile", "non è possibile")
    assert result["verdict"] == "correct"


# ─── evaluation_source always "local" ───


def test_all_evaluators_return_local_source():
    for fn, args in [
        (local_evaluator.evaluate_anchor, ("test", "test")),
        (local_evaluator.evaluate_cloze, ("test", "test")),
        (local_evaluator.evaluate_fast_phrase, ("test", "test")),
    ]:
        result = fn(*args)
        assert result["evaluation_source"] == "local"


# ─── unicode normalization ───


def test_nfc_normalization():
    composed = "café"
    decomposed = "café"
    result = local_evaluator.evaluate_anchor(decomposed, composed)
    assert result["verdict"] == "correct"


# ─── empty / edge cases ───


def test_empty_answer():
    result = local_evaluator.evaluate_anchor("", "parlare")
    assert result["verdict"] == "incorrect"


def test_empty_target():
    result = local_evaluator.evaluate_anchor("parlare", "")
    assert result["verdict"] == "incorrect"
