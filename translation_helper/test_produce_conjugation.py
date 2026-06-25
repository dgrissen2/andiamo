"""Deterministic unit tests for produce_conjugation (no LLM, no SRS)."""

from __future__ import annotations

import random

import produce_conjugation as pc


def _rng(seed: int = 42) -> random.Random:
    return random.Random(seed)


# ── Legal cells ───────────────────────────────────────────────────────────────
def test_imperativo_has_no_io_cell():
    assert pc.is_legal_cell("imperativo", "io") is False
    assert pc.is_legal_cell("imperativo", "tu") is True
    assert pc.is_legal_cell("presente", "io") is True


def test_assign_cells_one_per_tense_distinct_and_legal():
    tenses = ["presente", "imperfetto", "passato prossimo", "futuro semplice"]
    cells = pc.assign_person_cells(tenses, rng=_rng())
    assert [c["tense"] for c in cells] == tenses
    # 4 cells, 6 persons available -> all distinct
    persons = [c["person"] for c in cells]
    assert len(set(persons)) == len(persons)
    for c in cells:
        assert pc.is_legal_cell(c["tense"], c["person"])


def test_assign_cells_never_assigns_io_to_imperativo():
    for seed in range(30):
        cells = pc.assign_person_cells(["imperativo", "imperativo"], rng=_rng(seed))
        assert all(c["person"] != "io" for c in cells)


def test_assign_cells_is_deterministic_given_rng():
    tenses = ["presente", "imperfetto", "futuro semplice"]
    a = pc.assign_person_cells(tenses, rng=_rng(7))
    b = pc.assign_person_cells(tenses, rng=_rng(7))
    assert a == b


# ── subject -> person + tense validation ──────────────────────────────────────
KNOWN = ["presente", "passato prossimo", "imperfetto", "futuro semplice",
         "condizionale presente", "congiuntivo presente", "imperativo"]


def test_validate_tenses_happy_path():
    tenses, rejected, err = pc.validate_produce_tenses(["presente", "imperfetto"], KNOWN)
    assert err is None and tenses == ["presente", "imperfetto"] and rejected == []


def test_validate_tenses_rejects_under_two():
    tenses, _, err = pc.validate_produce_tenses(["presente"], KNOWN)
    assert err is not None and tenses == []


def test_validate_tenses_dedupes_and_flags_unknown():
    tenses, rejected, err = pc.validate_produce_tenses(
        ["presente", "presente", "bogus", "imperfetto"], KNOWN
    )
    assert err is None and tenses == ["presente", "imperfetto"] and rejected == ["bogus"]


def test_validate_tenses_clamps_over_five():
    many = ["presente", "passato prossimo", "imperfetto", "futuro semplice",
            "condizionale presente", "congiuntivo presente"]
    tenses, _, err = pc.validate_produce_tenses(many, KNOWN)
    assert err is None and len(tenses) == 5


def test_validate_tenses_non_list_errors():
    tenses, _, err = pc.validate_produce_tenses("presente", KNOWN)
    assert err is not None and tenses == []


# ── accepted_forms ────────────────────────────────────────────────────────────
def test_accepted_forms_simple_present():
    forms = pc.build_accepted_forms("parlo", person="io")
    assert forms == ["parlo"]


def test_accepted_forms_reflexive_elision():
    forms = pc.build_accepted_forms("mi alzo", person="io")
    assert "mi alzo" in forms
    assert "m'alzo" in forms


def test_accepted_forms_reflexive_compound_both_genders():
    # 1sg reflexive passato prossimo: both gender agreements accepted.
    forms = pc.build_accepted_forms("mi sono affacciato", person="io")
    assert "mi sono affacciato" in forms
    assert "mi sono affacciata" in forms


def test_accepted_forms_plural_compound_genders():
    forms = pc.build_accepted_forms("ci siamo alzati", person="noi")
    assert "ci siamo alzati" in forms
    assert "ci siamo alzate" in forms


def test_accepted_forms_third_person_pins_gender():
    # A fixed masculine 'lui' must NOT accept the feminine participle.
    forms = pc.build_accepted_forms("è andato", person="lui/lei", subject_gender="m")
    assert "è andato" in forms
    assert "è andata" not in forms


def test_accepted_forms_pinned_excludes_other_gender():
    # When a gender is pinned, the other gender's participle is excluded.
    forms = pc.build_accepted_forms("sono andati", person="loro", subject_gender="m")
    assert "sono andati" in forms
    assert "sono andate" not in forms


def test_accepted_forms_loro_ambiguous_without_pin():
    # 'loro' is gender-ambiguous -> without a pin, both plural agreements accepted.
    forms = pc.build_accepted_forms("sono andati", person="loro")
    assert "sono andati" in forms
    assert "sono andate" in forms


def test_accepted_forms_first_person_stays_ambiguous():
    # io/tu/noi/voi leave gender open (subject_gender=None) -> both accepted.
    forms = pc.build_accepted_forms("sono andato", person="io")
    assert "sono andato" in forms
    assert "sono andata" in forms


def test_trapassato_essere_gender_recognized():
    # Imperfect essere aux ('ero') must be recognized as an essere-compound so the
    # feminine agreement is accepted for an ambiguous-gender subject.
    forms = pc.build_accepted_forms("ero andato", person="io")
    assert "ero andato" in forms
    assert "ero andata" in forms


def test_frame_leaks_any_form_exact_short_stem():
    # Exact match against the actual forms — catches short-stem irregulars (va, è).
    assert pc.frame_leaks_any_form("{SUBJ} {VERB} mentre va a casa", ["va"]) is True
    assert pc.frame_leaks_any_form("{SUBJ} {VERB} con il medico", ["è andato"]) is False
    assert pc.frame_leaks_any_form("{SUBJ} {VERB} ed è felice", ["è andato"]) is False
    # participle leaked -> caught (last token of a compound is the distinctive one)
    assert pc.frame_leaks_any_form("{SUBJ} {VERB} già andato via", ["è andato"]) is True
    assert pc.frame_leaks_any_form("{SUBJ} {VERB} con calma", ["parlo"]) is False
    # elided reflexive leak ("m'alzo") caught against canonical "mi alzo"
    assert pc.frame_leaks_any_form("{SUBJ} {VERB} ma m'alzo presto", ["mi alzo"]) is True


def test_tense_neutral_rejects_multiword_anchors():
    assert pc.frame_is_tense_neutral("{SUBJ} {VERB} con calma") is True
    assert pc.frame_is_tense_neutral("{SUBJ} {VERB} tra poco con Marco") is False
    assert pc.frame_is_tense_neutral("{SUBJ} {VERB} più tardi a casa") is False
    assert pc.frame_is_tense_neutral("{SUBJ} {VERB} nei mesi scorsi") is False


def test_prep_follows_verb():
    assert pc.prep_follows_verb("{SUBJ} {VERB} di calcio con gli amici", "di") is True
    assert pc.prep_follows_verb("{SUBJ} {VERB} alla famiglia", "alla") is True
    # 'di' here belongs to the genitive 'di famiglia', not the verb
    assert pc.prep_follows_verb("{SUBJ} {VERB} con il medico di famiglia", "di") is False
    assert pc.prep_follows_verb("{SUBJ} {VERB} con calma", "") is False


def test_accepted_forms_avere_compound_no_gender_agreement():
    # Avere-compounds keep invariant -o; the feminine form is NOT accepted.
    forms = pc.build_accepted_forms("ho mangiato", person="io")
    assert forms == ["ho mangiato"]
    assert "ho mangiata" not in forms


def test_accepted_forms_avere_compound_plural_no_gender():
    forms = pc.build_accepted_forms("abbiamo comprato", person="noi")
    assert forms == ["abbiamo comprato"]


# ── classify_attempt (hybrid grader reference) ────────────────────────────────
def test_classify_exact_correct():
    af = pc.build_accepted_forms("ho mangiato", person="io")
    assert pc.classify_attempt("ho mangiato", af)["grade"] == "correct"


def test_classify_accepted_gender_variant_correct():
    af = pc.build_accepted_forms("mi sono affacciato", person="io")
    assert pc.classify_attempt("mi sono affacciata", af)["grade"] == "correct"


def test_classify_elision_correct():
    af = pc.build_accepted_forms("mi alzo", person="io")
    assert pc.classify_attempt("m'alzo", af)["grade"] == "correct"


def test_classify_accent_is_near_miss_not_correct():
    # 'parlò' (passato remoto 3sg) vs 'parlo' (presente 1sg): accent is significant.
    af = pc.build_accepted_forms("parlò", person="lui/lei")
    res = pc.classify_attempt("parlo", af, expected="parlò")
    assert res["grade"] == "needs_work"
    assert res["reason"] == "accent"


def test_classify_auxiliary_swap_near_miss():
    af = pc.build_accepted_forms("sono andato", person="io")
    res = pc.classify_attempt("ho andato", af, expected="sono andato")
    assert res["grade"] == "needs_work"
    assert res["reason"] == "auxiliary"


def test_classify_dropped_clitic_near_miss():
    af = pc.build_accepted_forms("mi alzo", person="io")
    res = pc.classify_attempt("alzo", af, expected="mi alzo")
    assert res["grade"] == "needs_work"
    assert res["reason"] == "clitic"


def test_classify_wrong_agreement_on_avere_is_agreement_not_typo():
    # ho mangiata (avere, wrong feminine) is a near-miss labeled 'agreement'.
    af = pc.build_accepted_forms("ho mangiato", person="io")
    res = pc.classify_attempt("ho mangiata", af, expected="ho mangiato")
    assert res["grade"] == "needs_work"
    assert res["reason"] == "agreement"


def test_classify_typo_near_miss():
    af = pc.build_accepted_forms("mangiavo", person="io")
    res = pc.classify_attempt("mangavo", af, expected="mangiavo")
    assert res["grade"] == "needs_work"
    assert res["reason"] == "typo"


def test_classify_far_off_is_again():
    af = pc.build_accepted_forms("mangiavo", person="io")
    res = pc.classify_attempt("dormire", af, expected="mangiavo")
    assert res["grade"] == "again"


def test_classify_empty_is_again():
    af = pc.build_accepted_forms("parlo", person="io")
    assert pc.classify_attempt("", af, expected="parlo")["grade"] == "again"


# ── per-cell English cue + impersonal person restriction ──────────────────────
_EN = {"base": "speak", "third": "speaks", "pastpart": "spoken", "rest": "with the family doctor"}


def test_english_for_cell_tense_person_matrix():
    f = pc.english_for_cell
    assert f(_EN, "presente", "loro") == "They speak with the family doctor"
    assert f(_EN, "presente", "lui/lei") == "He speaks with the family doctor"
    assert f(_EN, "condizionale presente", "loro") == "They would speak with the family doctor"
    assert f(_EN, "futuro semplice", "noi") == "We will speak with the family doctor"
    assert f(_EN, "imperfetto", "io") == "I used to speak with the family doctor"
    assert f(_EN, "passato prossimo", "lui/lei") == "He has spoken with the family doctor"
    assert f(_EN, "passato prossimo", "loro") == "They have spoken with the family doctor"
    assert f(_EN, "trapassato prossimo", "voi") == "You had spoken with the family doctor"


def test_english_for_cell_malformed_returns_none():
    assert pc.english_for_cell(None, "presente", "io") is None
    assert pc.english_for_cell({}, "presente", "io") is None
    assert pc.english_for_cell({"base": ""}, "presente", "io") is None
    # unmapped tense -> None (caller falls back)
    assert pc.english_for_cell(_EN, "congiuntivo presente", "io") is None


def test_english_for_cell_defaults_third_and_pastpart():
    en = {"base": "rush", "rest": "to help"}
    assert pc.english_for_cell(en, "presente", "lui/lei") == "He rushs to help"  # naive default
    assert pc.english_for_cell(en, "passato prossimo", "io") == "I have rushed to help"


def test_fast_produce_translation_uses_verb_gloss_for_generic_frame():
    cue = pc.fast_produce_translation(
        "accorrere",
        "passato prossimo",
        "loro",
        translation="to hurry, to rush",
    )

    assert cue == "They have hurried well every week"


def test_persons_for_verb_impersonal_third_person():
    assert pc.persons_for_verb("accadere") == ["lui/lei", "loro"]
    assert pc.persons_for_verb("SUCCEDERE") == ["lui/lei", "loro"]
    assert pc.persons_for_verb("parlare") is None


def test_thing_subject_frame_avoids_personal_pronoun_subjects():
    singular = pc.thing_subject_frame("accadere", "lui/lei")
    plural = pc.thing_subject_frame("accadere", "loro")

    assert singular["subject_it"] == "un evento inaspettato"
    assert plural["subject_it"] == "alcuni eventi inaspettati"
    assert pc.thing_subject_frame("parlare", "loro") is None
    assert (
        pc.english_for_thing_subject_cell(
            plural,
            "condizionale presente",
            "loro",
        )
        == "Some unexpected events would happen during the meeting"
    )
