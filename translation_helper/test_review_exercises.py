"""Tests for /review/exercises post-processing (B0.2 extraction + later bug fixes).

These tests pin the behavior of `_postprocess_sentence` in `server.py`.
A deterministic `random.Random(seed)` is passed so shuffles are reproducible.
"""

import json
import random
from types import SimpleNamespace

import pytest
import server
from server import (
    _build_review_word_entry,
    _postprocess_sentence,
    _scenario_guard_rejection_reason,
)

AUTH_HEADERS = {"X-API-Key": "test-key"}


@pytest.fixture(autouse=True)
def _server_passcode(monkeypatch):
    monkeypatch.setattr(server, "LESSON_API_KEY", "test-key")


# ─── B0.2 regression tests (pin current behavior) ───


def _rng():
    return random.Random(42)


def test_basic_shape_simple_sentence():
    s = {
        "word": "concorso",
        "tense": "presente",
        "sentence": "Vado al concorso oggi pomeriggio.",
        "translation": "I am going to the contest this afternoon.",
        # andare governs "a" → the server blanks the governed "al" (Signal 1).
        "conjugated_verb": "vado",
        "infinitive": "andare",
        "subject": "io",
        "prepositions": [],
    }
    ex = _postprocess_sentence(s, "concorso", None, False, rng=_rng())
    assert ex is not None
    assert set(ex.keys()) == {
        "canonical_key",
        "word",
        "tense",
        "scrambled",
        "answer",
        "answer_translation",
        "translation",
        "verb_form_hint",
        "preps",
        "scenario_id",
        "scenario_label",
        "communicative_function",
        "tense_policy",
        "selected_tense",
        "fallback_reason",
    }
    assert ex["canonical_key"] == "concorso"
    assert ex["answer"] == "Vado al concorso oggi pomeriggio."
    assert ex["translation"] == "I am going to the contest this afternoon."
    assert ex["answer_translation"] == ex["translation"]
    assert ex["verb_form_hint"] is None
    assert sorted(ex["scrambled"]) == sorted(["vado", "<prep:0>", "concorso", "oggi", "pomeriggio"])
    assert ex["preps"]["0"]["correct"] == "al"


def test_drop_too_few_words():
    s = {"word": "ciao", "sentence": "Ciao Marco."}
    assert _postprocess_sentence(s, "ciao", None, False, rng=_rng()) is None


def test_drop_too_many_words():
    s = {
        "word": "x",
        "sentence": " ".join(["parola"] * 11) + ".",
    }
    assert _postprocess_sentence(s, "x", None, False, rng=_rng()) is None


def test_verb_substitution_contiguous_compound():
    """Pin the existing contiguous span match — 'ho mangiato' → 'mangiare'."""
    s = {
        "word": "mangiare",
        "tense": "passato prossimo",
        "sentence": "Ieri ho mangiato la pizza.",
        "translation": "Yesterday I ate the pizza.",
        "conjugated_verb": "ho mangiato",
        "infinitive": "mangiare",
        "subject": "io",
        "prepositions": [],
    }
    ex = _postprocess_sentence(s, "mangiare", None, True, rng=_rng())
    assert ex is not None
    chips = ex["scrambled"]
    assert "mangiare" in chips
    assert "mangiato" not in chips
    assert "ho" not in chips
    assert ex["verb_form_hint"] == "(passato prossimo, io)"


def test_verb_substitution_single_token():
    """Single-token verb that exactly matches a chip is replaced."""
    s = {
        "word": "mangiare",
        "tense": "presente",
        "sentence": "Mangio sempre la pasta fresca.",
        "translation": "I always eat the pasta.",
        "conjugated_verb": "mangio",
        "infinitive": "mangiare",
        "subject": "io",
        "prepositions": [],
    }
    ex = _postprocess_sentence(s, "mangiare", None, True, rng=_rng())
    assert ex is not None
    assert "mangiare" in ex["scrambled"]
    assert "mangio" not in ex["scrambled"]


def test_prep_tagging_replaces_chip_with_placeholder():
    s = {
        "word": "casa",
        "tense": "presente",
        "sentence": "Sono nella casa di Marco.",
        "translation": "I am in Marco's house.",
        "conjugated_verb": "sono",
        "infinitive": "essere",
        "subject": "io",
        "prepositions": [
            {"token": "nella", "distractors": ["alla", "dalla"]},
            {"token": "di", "distractors": ["a", "da"]},
        ],
    }
    ex = _postprocess_sentence(s, "casa", None, False, rng=_rng())
    assert ex is not None
    placeholders = [c for c in ex["scrambled"] if c.startswith("<prep:")]
    assert len(placeholders) == 2
    assert "0" in ex["preps"] and ex["preps"]["0"]["correct"] == "nella"
    assert "1" in ex["preps"] and ex["preps"]["1"]["correct"] == "di"
    assert ex["preps"]["0"]["distractors"] == ["alla", "dalla", "sulla"]


def test_prep_distractor_dedup_and_exclude_correct():
    s = {
        "word": "casa",
        "tense": "presente",
        "sentence": "Vado alla casa oggi pomeriggio.",
        "translation": "I go to the house today.",
        "conjugated_verb": None,
        "infinitive": None,
        "prepositions": [
            {"token": "alla", "distractors": ["alla", "dalla", "Dalla", "nella", "sulla"]},
        ],
    }
    ex = _postprocess_sentence(s, "casa", None, False, rng=_rng())
    assert ex is not None
    pd = ex["preps"]["0"]
    assert pd["correct"] == "alla"
    # 'alla' (correct) excluded; 'dalla' deduped (case-insensitive); cap at 3
    assert pd["distractors"] == ["dalla", "nella", "sulla"]


def test_returns_dict_not_jsonresponse():
    """The helper returns plain dicts; route handler wraps with jsonify."""
    s = {"word": "x", "sentence": "x una due tre quattro."}
    ex = _postprocess_sentence(s, "x", None, False, rng=_rng())
    assert isinstance(ex, dict)


# ─── Bug 3 (T3.3.*): verb matcher + scrub + strict-drop ───


def test_T3_3_b_non_contiguous_compound():
    """`Aveva già partecipato al concorso` + conj `aveva partecipato` →
    matcher spans positions 0 and 2 within max_span=3."""
    s = {
        "word": "partecipare",
        "tense": "trapassato prossimo",
        "sentence": "Aveva già partecipato al concorso.",
        "translation": "He had already participated in the contest.",
        "conjugated_verb": "aveva partecipato",
        "infinitive": "partecipare",
        "subject": "lui",
        "prepositions": [],
    }
    ex = _postprocess_sentence(s, "partecipare", None, True, rng=_rng())
    assert ex is not None
    chips = [c.lower() for c in ex["scrambled"]]
    assert "partecipare" in chips
    assert "già" in chips
    assert "aveva" not in chips
    assert "partecipato" not in chips


def test_T3_3_d_reflexive_compound_hides_proclitic_with_verb():
    """Reflexive conjugation: the proclitic is part of the verb form and is hidden
    WITH it (regression: reflexives like svegliarsi used to be dropped entirely).
    The reflexive infinitive becomes the single verb chip; no stray mi/sono chips."""
    target_entry = {"verb_analysis": {"is_verb": True, "past_participle": "svegliato"}}
    s = {
        "word": "svegliarsi",
        "tense": "passato prossimo",
        "sentence": "Ieri mi sono svegliato molto presto.",
        "translation": "Yesterday I woke up very early.",
        "conjugated_verb": "mi sono svegliato",
        "infinitive": "svegliarsi",
        "subject": "io",
        "prepositions": [],
    }
    ex = _postprocess_sentence(s, "svegliarsi", target_entry, True, rng=_rng())
    assert ex is not None
    assert "svegliarsi" in ex["scrambled"]
    # The conjugated form (mi/sono/svegliato) must not survive as separate chips.
    for stray in ("mi", "sono", "svegliato"):
        assert stray not in ex["scrambled"], ex["scrambled"]
    assert ex["verb_form_hint"] == "(passato prossimo, io)"


def test_T3_3_e_auxiliary_only_compound_drops():
    """Compound tense + only auxiliary in conj_tokens → strict drop."""
    s = {
        "word": "mangiare",
        "tense": "trapassato prossimo",
        "sentence": "Aveva mangiato molto bene.",
        "translation": "He had eaten very well.",
        "conjugated_verb": "aveva",  # missing past participle!
        "infinitive": "mangiare",
        "subject": "lui",
        "prepositions": [],
    }
    assert _postprocess_sentence(s, "mangiare", None, True, rng=_rng()) is None


def test_T3_3_g_no_match_drops():
    """Conj_tokens that don't appear in the sentence → drop."""
    s = {
        "word": "andare",
        "tense": "passato prossimo",
        "sentence": "Vado al mercato oggi.",
        "translation": "I am going to the market today.",
        "conjugated_verb": "sono andato",  # not in sentence
        "infinitive": "andare",
        "subject": "io",
        "prepositions": [],
    }
    assert _postprocess_sentence(s, "andare", None, True, rng=_rng()) is None


def test_T3_3_h_missing_infinitive_drops():
    """Verb target with conj but no infinitive → drop."""
    s = {
        "word": "mangiare",
        "tense": "passato prossimo",
        "sentence": "Ho mangiato la pizza.",
        "translation": "I ate the pizza.",
        "conjugated_verb": "ho mangiato",
        "infinitive": None,
        "subject": "io",
        "prepositions": [],
    }
    assert _postprocess_sentence(s, "mangiare", None, True, rng=_rng()) is None


def test_T3_3_i_non_verb_target_skips_verb_subst():
    """Noun target → support verbs are NOT replaced; verb_form_hint stays None."""
    s = {
        "word": "libro",
        "tense": "presente",
        "sentence": "Ho comprato un libro nuovo.",
        "translation": "I bought a new book.",
        "conjugated_verb": "ho comprato",
        "infinitive": "comprare",
        "subject": "io",
        "prepositions": [],
    }
    ex = _postprocess_sentence(s, "libro", None, False, rng=_rng())
    assert ex is not None
    chips = [c.lower() for c in ex["scrambled"]]
    assert "ho" in chips
    assert "comprato" in chips
    assert "comprare" not in chips
    assert ex["verb_form_hint"] is None


def test_non_verb_target_must_remain_visible():
    s = {
        "word": "inaspettato",
        "tense": "passato prossimo",
        "sentence": "È successo un imprevisto oggi.",
        "translation": "Something unexpected happened today.",
        "conjugated_verb": "è successo",
        "infinitive": "succedere",
        "subject": "esso",
        "prepositions": [],
    }
    assert _postprocess_sentence(s, "inaspettato", None, False, rng=_rng()) is None


def test_elided_article_keeps_single_token_target_visible():
    """A noun target hidden behind an elided article (l'attesa) is still visible.

    Regression: the tokenizer reads "l'attesa" as one token, so an exact-token
    visibility check for "attesa" wrongly dropped valid B1 Italian.
    """
    from server import _target_visible_in_sentence

    assert _target_visible_in_sentence("attesa", "L'attesa alla stazione è stata lunga.")
    assert _target_visible_in_sentence("idea", "Un'idea geniale mi è venuta ieri.")
    assert _target_visible_in_sentence("angolo", "Il bar è all'angolo della piazza.")
    assert _target_visible_in_sentence("oro", "Ho comprato un anello d'oro ieri.")
    assert _target_visible_in_sentence("anno", "Quest'anno studio molto di più.")
    # Bare token still works.
    assert _target_visible_in_sentence("attesa", "L'attesa era attesa da tutti.")
    # Unrelated word stays invisible (no spurious elision match).
    assert not _target_visible_in_sentence("treno", "L'attesa alla stazione è lunga.")
    assert not _target_visible_in_sentence("scuola", "Vado all'ufficio ogni mattina.")
    # Red-team Finding 2: short auxiliary stems behind l'/c' must NOT count as a
    # visible noun target (the learner sees the whole chip, e.g. "l'ho").
    assert not _target_visible_in_sentence("ho", "L'ho mangiato ieri sera.")
    assert not _target_visible_in_sentence("ha", "L'ha preso stamattina presto.")
    assert not _target_visible_in_sentence("è", "C'è un problema alla stazione.")


def test_elided_article_target_passes_word_order_validation():
    """End-to-end: l'attesa candidate survives the full candidate validator."""
    spec = server.ExerciseSpec(
        canonical_key="attesa",
        target_text="attesa",
        target_shape=server.TARGET_SHAPE_SINGLE_TOKEN,
        exercise_kind=server.EXERCISE_KIND_WORD_ORDER,
        visibility_rule=server.VISIBILITY_EXACT_TOKEN,
        required_tense=None,
        tense_enforced=False,
        target_entry={},
        b1_priority="B1_CORE",
        b1_category="daily_routine",
        scenario_id="daily_routine",
    )
    row = {
        "word": "attesa",
        "sentence": "L'attesa alla stazione è stata lunga.",
        "translation": "The wait at the station was long.",
        "tense": "passato prossimo",
        "conjugated_verb": None,
        "infinitive": None,
        "subject": "essa",
        "scenario_id": "daily_routine",
        "scenario_label": "everyday life",
        "communicative_function": "describing",
        "prepositions": [],
    }
    errors = server._candidate_validation_errors(
        spec, dict(row), enabled_tenses=["passato prossimo", "imperfetto"]
    )
    assert not any(e["reason_code"] == "target_not_visible" for e in errors), errors


def _spec(key, *, kind, shape, vis, required_tense=None, tense_enforced=False, entry=None):
    return server.ExerciseSpec(
        canonical_key=key, target_text=key, target_shape=shape, exercise_kind=kind,
        visibility_rule=vis, required_tense=required_tense, tense_enforced=tense_enforced,
        target_entry=entry or {}, b1_priority="B1_CORE", b1_category="daily_routine",
        scenario_id="daily_routine",
    )


def test_phrase_visibility_tolerates_elision_on_phrase_token():
    """Pattern A: a phrase target whose word is hidden behind an elided article
    (nell'angolino) is still visible; a truly absent phrase is not."""
    assert server._target_phrase_visibility_rejection_reason(
        "angolino nascosto", "Il gatto ama dormire nell'angolino nascosto."
    ) is None
    assert server._target_phrase_visibility_rejection_reason(
        "anno scorso", "Ci siamo trasferiti dell'anno scorso a Roma."
    ) is None
    assert server._target_phrase_visibility_rejection_reason(
        "casa vecchia", "Vivo in una grande villa moderna."
    ) == "target_not_visible"


def test_reflexive_infinitive_routes_to_conjugation():
    """Pattern B1: a reflexive infinitive is a conjugation drill, not an exact
    fixed-phrase match, so 'mi affaccio' satisfies target 'affacciarsi'."""
    curriculum = server._load_review_b1_curriculum()
    # Real Fly store holds the BASE infinitive while the model returns the
    # reflexive spelling — both must be accepted (regression caught on Fly).
    entry = {
        "canonical_key": "affacciarsi", "priority": "B1_CORE",
        "b1_category": "daily_routine",
        "verb_analysis": {"is_verb": True, "infinitive": "affacciare"},
    }
    spec, skip = server._compile_exercise_spec(
        "affacciarsi", entry, curriculum, ["B1_CORE"], None
    )
    assert skip is None
    assert spec.target_shape == server.TARGET_SHAPE_CLEAN_VERB
    assert spec.exercise_kind == server.EXERCISE_KIND_CONJUGATION
    spec.required_tense = "presente"
    spec.tense_enforced = True
    row = {
        "word": "affacciarsi", "sentence": "Mi affaccio alla finestra ogni mattina.",
        "translation": "I look out the window every morning.", "tense": "presente",
        "conjugated_verb": "mi affaccio", "infinitive": "affacciarsi", "subject": "io",
        "scenario_id": "daily_routine", "scenario_label": "morning routine",
        "communicative_function": "describing", "prepositions": [],
    }
    ex, errors = server._validate_candidate(
        spec, dict(row), requested_keys={"affacciarsi"},
        enabled_tenses=["presente"], rng=random.Random(7),
    )
    assert ex is not None, errors
    assert "affacciarsi" in ex["scrambled"]
    assert "affaccio" not in ex["scrambled"]


def test_non_reflexive_verb_still_rejects_object_clitic_in_chip():
    """B1 must stay scoped: a plain (non-reflexive) verb still drops when an object
    clitic would be hidden with the verb (mangiare / 'lo mangio')."""
    assert server._verb_match_hides_non_auxiliary(
        ["lo", "mangio"], [0, 1], ["lo", "mangio"], "presente",
        allow_leading_proclitic=False,
    )


def test_word_order_conditional_declarative_not_rejected_as_abstract():
    """Mode-aware content guard: a grammatical declarative conditional is fine for
    word_order recognition even without a polite-request marker (regression: mensa)."""
    spec = _spec(
        "mensa", kind=server.EXERCISE_KIND_WORD_ORDER,
        shape=server.TARGET_SHAPE_SINGLE_TOKEN, vis=server.VISIBILITY_EXACT_TOKEN,
    )
    row = {
        "sentence": "La mensa universitaria offrirebbe pasti a prezzi ragionevoli.",
        "tense": "condizionale presente", "communicative_function": "describing",
        "conjugated_verb": "offrirebbe",
    }
    assert server._scenario_content_guard_rejection_reason_for_spec(spec, row) is None


def test_word_order_adjective_copula_not_rejected_as_thin():
    """Mode-aware: a bare '[noun] è [adjective]' recognition sentence is valid for an
    adjective target even with a vague subject; conjugation drills stay strict."""
    wo = _spec(
        "imbarazzante", kind=server.EXERCISE_KIND_WORD_ORDER,
        shape=server.TARGET_SHAPE_SINGLE_TOKEN, vis=server.VISIBILITY_EXACT_TOKEN,
    )
    for sent in (
        "La situazione è imbarazzante.",
        "Il suo stile è inimitabile.",
        "Il mio pensiero è libero.",
    ):
        row = {"sentence": sent, "tense": "presente", "communicative_function": "describing",
               "conjugated_verb": "è"}
        assert server._scenario_content_guard_rejection_reason_for_spec(wo, row) is None, sent
    # A clean-verb conjugation drill still rejects the thin vague-subject copula.
    conj = _spec(
        "essere", kind=server.EXERCISE_KIND_CONJUGATION,
        shape=server.TARGET_SHAPE_CLEAN_VERB, vis=server.VISIBILITY_CONJUGATED_TARGET,
    )
    row = {"sentence": "La situazione è imbarazzante.", "tense": "presente",
           "communicative_function": "describing", "conjugated_verb": "è"}
    assert server._scenario_content_guard_rejection_reason_for_spec(conj, row) is not None


def test_conjugation_still_enforces_tense_shape_naturalness():
    """Same conditional shape is still rejected for a conjugation drill, where the
    tense itself is the lesson — proving the relaxation is mode-aware, not blanket."""
    spec = _spec(
        "offrire", kind=server.EXERCISE_KIND_CONJUGATION,
        shape=server.TARGET_SHAPE_CLEAN_VERB, vis=server.VISIBILITY_CONJUGATED_TARGET,
        required_tense="condizionale presente", tense_enforced=True,
        entry={"verb_analysis": {"is_verb": True, "infinitive": "offrire"}},
    )
    row = {
        "sentence": "La mensa universitaria offrirebbe pasti a prezzi ragionevoli.",
        "tense": "condizionale presente", "communicative_function": "describing",
        "conjugated_verb": "offrirebbe",
    }
    assert (
        server._scenario_content_guard_rejection_reason_for_spec(spec, row)
        == "abstract condizionale without polite request or concrete condition"
    )


def test_verb_target_rejects_invented_free_reflexive_clitic():
    s = {
        "word": "allenare",
        "tense": "presente",
        "sentence": "Mi alleno ogni giorno.",
        "translation": "I train every day.",
        "conjugated_verb": "alleno",
        "infinitive": "allenare",
        "subject": "io",
        "prepositions": [],
    }
    assert (
        _postprocess_sentence(
            s,
            "allenare",
            {"verb_analysis": {"is_verb": True}},
            True,
            rng=_rng(),
        )
        is None
    )


def test_phrase_target_must_remain_visible_as_phrase():
    s = {
        "word": "a lungo termine",
        "tense": "presente",
        "sentence": "Pianifico il futuro a lungo.",
        "translation": "I plan the future long-term.",
        "conjugated_verb": "pianifico",
        "infinitive": "pianificare",
        "subject": "io",
        "prepositions": [],
    }
    assert _postprocess_sentence(s, "a lungo termine", None, False, rng=_rng()) is None


def test_T3_3_k_backtracking_picks_correct_anchor():
    """First `aveva` is too far from `mangiato`; matcher backtracks to second."""
    s = {
        "word": "mangiare",
        "tense": "trapassato prossimo",
        "sentence": "Aveva fame perché non aveva ancora mangiato.",
        "translation": "He was hungry because he had not yet eaten.",
        "conjugated_verb": "aveva mangiato",
        "infinitive": "mangiare",
        "subject": "lui",
        "prepositions": [],
    }
    ex = _postprocess_sentence(s, "mangiare", None, True, rng=_rng())
    assert ex is not None
    chips = [c.lower() for c in ex["scrambled"]]
    assert "mangiare" in chips
    assert "mangiato" not in chips
    # First `aveva` (idx 0) stays; second (idx 4) is consumed
    assert chips.count("aveva") == 1
    assert "ancora" in chips


def test_T3_3_l_strict_clitic_fallback_no_substring():
    """Chip `l'hotel` must NOT match target `ho` (was the v3 substring bug)."""
    from server import _find_verb_match_indices

    chips = ["l'hotel", "è", "moderno"]
    assert _find_verb_match_indices(chips, ["ho"]) == []


def test_T3_3_m_clitic_prefix_match():
    """Chip `l'ho` matches target `ho` via clitic-prefix fallback."""
    from server import _find_verb_match_indices

    chips = ["ieri", "l'ho", "fatto"]
    assert _find_verb_match_indices(chips, ["ho"]) == [1]


def test_T3_3_m2_multi_chip_clitic_deferred_fallback():
    """[ce, l'ho, fatto] + conj=[ho] → fallback would match l'ho but stranded ce → []."""
    from server import _find_verb_match_indices

    chips = ["ce", "l'ho", "fatto"]
    assert _find_verb_match_indices(chips, ["ho"]) == []


def test_clitic_compound_anchor_match():
    """Cliticized auxiliary in compound: chip `l'ho` + conj `[ho, visto]`
    should match (clitic attaches to the auxiliary)."""
    from server import _find_verb_match_indices

    chips = ["ieri", "l'ho", "visto", "bene"]
    assert _find_verb_match_indices(chips, ["ho", "visto"]) == [1, 2]


def test_clitic_compound_anchor_drops_hidden_object_pronoun():
    """Matcher can locate `l'ho`, but post-processing rejects hidden clitics."""
    s = {
        "word": "vedere",
        "tense": "passato prossimo",
        "sentence": "Ieri l'ho visto molto bene.",
        "translation": "Yesterday I saw him very well.",
        "conjugated_verb": "ho visto",
        "infinitive": "vedere",
        "subject": "io",
        "prepositions": [],
    }
    assert _postprocess_sentence(s, "vedere", None, True, rng=_rng()) is None


def test_modal_scaffold_drops_when_target_infinitive_is_separate():
    """Target `ottenere` must be conjugated itself, not hidden behind `potrei`."""
    s = {
        "word": "ottenere",
        "tense": "condizionale presente",
        "sentence": "Potrei ottenere un buon lavoro.",
        "translation": "I could get a good job.",
        "conjugated_verb": "potrei",
        "infinitive": "ottenere",
        "subject": "io",
        "prepositions": [],
    }
    assert _postprocess_sentence(s, "ottenere", None, True, rng=_rng()) is None


def test_bare_infinitive_is_not_valid_conjugated_verb():
    s = {
        "word": "raggiungere",
        "tense": "presente",
        "sentence": "Come posso raggiungere l'aeroporto?",
        "translation": "How can I reach the airport?",
        "conjugated_verb": "raggiungere",
        "infinitive": "raggiungere",
        "subject": "io",
        "prepositions": [],
    }
    assert _postprocess_sentence(s, "raggiungere", None, True, rng=_rng()) is None


def test_multi_token_simple_conjugation_drops_hidden_clitic():
    s = {
        "word": "allenare",
        "tense": "condizionale presente",
        "sentence": "Mi allenerei ogni giorno.",
        "translation": "I would train every day.",
        "conjugated_verb": "mi allenerei",
        "infinitive": "allenare",
        "subject": "io",
        "prepositions": [],
    }
    assert _postprocess_sentence(s, "allenare", None, True, rng=_rng()) is None


def test_phrase_like_target_keeps_required_words_visible_as_word_order():
    s = {
        "word": "fammi vedere",
        "tense": "imperativo",
        "sentence": "Fammi vedere il tuo progetto.",
        "translation": "Let me see your project.",
        "conjugated_verb": "fammi vedere",
        "infinitive": "vedere",
        "subject": "tu",
        "prepositions": [],
    }
    ex = _postprocess_sentence(s, "fammi vedere", None, False, rng=_rng())
    assert ex is not None
    chips = [c.lower().rstrip(".!?,") for c in ex["scrambled"]]
    assert "fammi" in chips
    assert "vedere" in chips


def test_T3_3_m3_multi_chip_clitic_deferred_contiguous():
    """[ce, l'ho, fatto] + conj=[l'ho, fatto] → contiguous match would yield [1,2]
    but the leftmost is a clitic-prefix preceded by free clitic `ce` → []."""
    from server import _find_verb_match_indices

    chips = ["ce", "l'ho", "fatto"]
    assert _find_verb_match_indices(chips, ["l'ho", "fatto"]) == []


def test_field_type_guard_non_string_word():
    """word=int → required-field guard drops cleanly."""
    s = {
        "word": 123,  # not a string
        "sentence": "una due tre.",
    }
    assert _postprocess_sentence(s, "", None, False, rng=_rng()) is None


def test_field_type_guard_non_string_optional_field():
    """conjugated_verb=int → optional-field guard drops cleanly."""
    s = {
        "word": "mangiare",
        "sentence": "Ho mangiato la pizza.",
        "conjugated_verb": 42,  # not a string
        "infinitive": "mangiare",
    }
    assert _postprocess_sentence(s, "mangiare", None, True, rng=_rng()) is None


def test_requested_keys_rejects_off_list_word():
    """LLM returns a word not in the requested set → drop."""
    s = {
        "word": "fantasma",  # not requested
        "tense": "presente",
        "sentence": "Vedo il fantasma blu.",
        "translation": "I see the blue ghost.",
        "conjugated_verb": None,
        "infinitive": None,
        "prepositions": [],
    }
    ex = _postprocess_sentence(
        s,
        "fantasma",
        None,
        False,
        requested_keys={"casa", "treno"},
        rng=_rng(),
    )
    assert ex is None


def test_requested_keys_accepts_in_list_word():
    s = {
        "word": "casa",
        "tense": "presente",
        "sentence": "Vado alla casa nuova oggi.",
        "translation": "I go to the new house.",
        "conjugated_verb": None,
        "infinitive": None,
        "prepositions": [],
    }
    ex = _postprocess_sentence(
        s,
        "casa",
        None,
        False,
        requested_keys={"casa", "treno"},
        rng=_rng(),
    )
    assert ex is not None


def test_T3_3_f_gendered_participle_full_compound():
    """`È andata a casa` + conj `è andata` (matcher cleanly replaces both)."""
    target_entry = {"verb_analysis": {"is_verb": True, "past_participle": "andato"}}
    s = {
        "word": "andare",
        "tense": "passato prossimo",
        "sentence": "È andata a casa molto tardi.",
        "translation": "She went home very late.",
        "conjugated_verb": "è andata",
        "infinitive": "andare",
        "subject": "lei",
        "prepositions": [],
    }
    ex = _postprocess_sentence(s, "andare", target_entry, True, rng=_rng())
    assert ex is not None
    chips = [c.lower() for c in ex["scrambled"]]
    assert "andare" in chips
    assert "è" not in chips
    assert "andata" not in chips


# ─── Bug 1 (T1.2.*): preposition whitelist ───


def _make_prep_sentence(prep_token, sentence_text, word="casa"):
    return {
        "word": word,
        "tense": "presente",
        "sentence": sentence_text,
        "translation": "(test)",
        "conjugated_verb": None,
        "infinitive": None,
        "prepositions": [{"token": prep_token, "distractors": ["di", "da"]}],
    }


def test_T1_2_a_complex_prep_attraverso_stays_visible():
    """`attraverso` is a complex prep — must NOT become <prep:N>."""
    s = _make_prep_sentence("attraverso", "Passavo attraverso il parco oggi.", "parco")
    ex = _postprocess_sentence(s, "parco", None, False, rng=_rng())
    assert ex is not None
    chips = ex["scrambled"]
    assert "attraverso" in [c.lower() for c in chips]
    assert not any(c.startswith("<prep:") for c in chips)
    assert ex["preps"] == {}


def test_T1_2_b_articolata_nella_becomes_placeholder():
    """`nella` is a preposizione articolata — should become <prep:0>."""
    s = _make_prep_sentence("nella", "Sono nella casa nuova oggi.")
    ex = _postprocess_sentence(s, "casa", None, False, rng=_rng())
    assert ex is not None
    placeholders = [c for c in ex["scrambled"] if c.startswith("<prep:")]
    assert len(placeholders) == 1
    assert ex["preps"]["0"]["correct"] == "nella"


def test_T1_2_c_off_target_noun_rejected():
    """LLM tags a non-prep token; server still detects the verb-governed prep slot."""
    s = _make_prep_sentence("concorso", "Vado al concorso domani mattina.", "concorso")
    # The junk tag is ignored; andare→a governance (Signal 1) produces the "al" slot.
    s["conjugated_verb"] = "vado"
    s["infinitive"] = "andare"
    ex = _postprocess_sentence(s, "concorso", None, False, rng=_rng())
    assert ex is not None
    assert ex["preps"]["0"]["correct"] == "al"
    assert "concorso" in [c.lower() for c in ex["scrambled"]]


def test_genitive_noun_modifier_not_blanked():
    """A genitive 'of' preposition (della Toscana) is NOT a verb-governed slot."""
    s = {
        "word": "paesaggio",
        "tense": "presente",
        "sentence": "Ammiro il paesaggio della Toscana oggi.",
        "translation": "I admire the landscape of Tuscany today.",
        "conjugated_verb": "ammiro",
        "infinitive": "ammirare",  # not in the verb→preposition reference
        "subject": "io",
        "prepositions": [],
    }
    ex = _postprocess_sentence(s, "paesaggio", None, False, rng=_rng())
    assert ex is not None
    assert ex["preps"] == {}
    assert "della" in [c.lower() for c in ex["scrambled"]]


def test_verb_adjacent_preposition_blanked_even_outside_reference():
    """A preposition right after the main verb is blanked even if the verb is not
    in the 49-entry reference (tornare is not listed; 'da' is still verb-governed)."""
    s = {
        "word": "milano",
        "tense": "presente",
        "sentence": "Torno da Milano ogni venerdì.",
        "translation": "I come back from Milan every Friday.",
        "conjugated_verb": "torno",
        "infinitive": "tornare",  # not in verb_prepositions_b1.json
        "subject": "io",
        "prepositions": [],
    }
    ex = _postprocess_sentence(s, "milano", None, False, rng=_rng())
    assert ex is not None
    assert ex["preps"]["0"]["correct"] == "da"


def test_governed_preposition_mark_blanks_slot():
    """Signal 2: a model-marked governed prep is blanked even with no main-verb metadata."""
    s = {
        "word": "vacanze",
        "tense": "presente",
        "sentence": "Penso alle vacanze estive spesso.",
        "translation": "I often think about summer vacations.",
        "conjugated_verb": None,
        "infinitive": None,
        "subject": "io",
        "prepositions": [],
        "governed_by": "pensare",
        "governed_preposition": "alle",
    }
    ex = _postprocess_sentence(s, "vacanze", None, False, rng=_rng())
    assert ex is not None
    assert ex["preps"]["0"]["correct"] == "alle"


def test_governed_preposition_mark_rejected_when_not_in_reference():
    """A model mark that the reference does not confirm is ignored (no false slot)."""
    s = {
        "word": "paesaggio",
        "tense": "presente",
        "sentence": "Ammiro il paesaggio della Toscana oggi.",
        "translation": "I admire the landscape of Tuscany today.",
        "conjugated_verb": None,
        "infinitive": None,
        "subject": "io",
        "prepositions": [],
        "governed_by": "ammirare",   # not a governed-prep verb
        "governed_preposition": "della",
    }
    ex = _postprocess_sentence(s, "paesaggio", None, False, rng=_rng())
    assert ex is not None
    assert ex["preps"] == {}


def test_supporting_conjugation_skips_bare_copula():
    """Decoupled conjugation must not hide a bare copula 'è' on an adjective card."""
    s = {
        "word": "disgustosa",
        "tense": "presente",
        "sentence": "La zuppa è disgustosa stasera.",
        "translation": "The soup is disgusting tonight.",
        "conjugated_verb": "è",
        "infinitive": "essere",
        "subject": "zuppa",
        "prepositions": [],
    }
    ex = _postprocess_sentence(
        s,
        "disgustosa",
        None,
        False,
        enabled_tenses=["presente"],
        allow_supporting_conjugation=True,
        rng=_rng(),
    )
    assert ex is not None
    assert ex["verb_form_hint"] is None
    chips = [c.lower().rstrip(".") for c in ex["scrambled"]]
    assert "essere" not in chips
    assert "è" in chips


def test_supporting_conjugation_hides_content_verb():
    """Decoupled conjugation DOES hide a real content verb (leggere)."""
    s = {
        "word": "quotidiano",
        "tense": "presente",
        "sentence": "Leggo il quotidiano ogni mattina.",
        "translation": "I read the newspaper every morning.",
        "conjugated_verb": "leggo",
        "infinitive": "leggere",
        "subject": "io",
        "prepositions": [],
    }
    ex = _postprocess_sentence(
        s,
        "quotidiano",
        None,
        False,
        enabled_tenses=["presente"],
        allow_supporting_conjugation=True,
        rng=_rng(),
    )
    assert ex is not None
    assert ex["verb_form_hint"] == "(presente, io)"
    chips = [c.lower() for c in ex["scrambled"]]
    assert "leggere" in chips
    assert "leggo" not in chips


def test_supporting_conjugation_skips_advanced_tense_label():
    """Advanced tense on the supporting path is skipped: the model may keep a
    presente form ('vado') while labelling it condizionale, so we never build a
    conjugation hint we cannot trust. The plain word_order card is kept."""
    s = {
        "word": "talvolta",
        "tense": "condizionale presente",
        "sentence": "Talvolta vado al cinema con gli amici.",
        "translation": "Sometimes I would go to the cinema with friends.",
        "conjugated_verb": "vado",
        "infinitive": "andare",
        "subject": "io",
        "prepositions": [],
    }
    ex = _postprocess_sentence(
        s,
        "talvolta",
        None,
        False,
        enabled_tenses=["condizionale presente"],
        allow_supporting_conjugation=True,
        rng=_rng(),
    )
    assert ex is not None
    assert ex["verb_form_hint"] is None
    chips = [c.lower() for c in ex["scrambled"]]
    assert "andare" not in chips  # supporting verb was NOT turned into a chip
    assert "vado" in chips  # it stays visible as a normal word_order chip


def test_T1_2_d_simple_prep_di_becomes_placeholder():
    s = _make_prep_sentence("di", "Parlo di calcio sempre oggi.", "calcio")
    ex = _postprocess_sentence(s, "calcio", None, False, rng=_rng())
    assert ex is not None
    placeholders = [c for c in ex["scrambled"] if c.startswith("<prep:")]
    assert len(placeholders) == 1
    assert ex["preps"]["0"]["correct"] == "di"


def test_T1_2_d2_fixed_adverbial_a_piedi_stays_visible():
    s = {
        "word": "raggiungere",
        "tense": "presente",
        "sentence": "Raggiungo la stazione a piedi.",
        "translation": "I reach the station on foot.",
        "conjugated_verb": "raggiungo",
        "infinitive": "raggiungere",
        "subject": "io",
        "prepositions": [{"token": "a", "distractors": ["di", "in", "da"]}],
    }
    ex = _postprocess_sentence(
        s,
        "raggiungere",
        {"verb_analysis": {"is_verb": True}},
        True,
        rng=_rng(),
    )
    assert ex is not None
    chips = [chip.lower().rstrip(".") for chip in ex["scrambled"]]
    assert "a" in chips
    assert "piedi" in chips
    assert not any(chip.startswith("<prep:") for chip in ex["scrambled"])
    assert ex["preps"] == {}


def test_T1_2_d3_fixed_adverbial_protection_is_one_occurrence_only():
    s = _make_prep_sentence("in", "Vado in bici in centro oggi.", "centro")
    ex = _postprocess_sentence(s, "centro", None, False, rng=_rng())
    assert ex is not None
    chips = [chip.lower() for chip in ex["scrambled"]]
    assert chips.count("in") == 1
    placeholders = [chip for chip in chips if chip.startswith("<prep:")]
    assert len(placeholders) == 1
    assert ex["preps"]["0"]["correct"] == "in"


def test_T1_2_d3b_fixed_adverbial_con_cura_stays_visible():
    s = {
        "word": "arredare",
        "tense": "imperfetto",
        "sentence": "Arredavo il salotto con cura.",
        "translation": "I used to furnish the living room with care.",
        "conjugated_verb": "arredavo",
        "infinitive": "arredare",
        "subject": "io",
        "prepositions": [{"token": "con", "distractors": ["a", "di", "da"]}],
    }
    ex = _postprocess_sentence(
        s,
        "arredare",
        {"verb_analysis": {"is_verb": True}},
        True,
        rng=_rng(),
    )
    assert ex is not None
    chips = [chip.lower().rstrip(".") for chip in ex["scrambled"]]
    assert "con" in chips
    assert "cura" in chips
    assert not any(chip.startswith("<prep:") for chip in ex["scrambled"])
    assert ex["preps"] == {}


def test_T1_2_d4_punctuation_only_tokens_do_not_become_empty_chips():
    s = {
        "word": "marco",
        "tense": "presente",
        "sentence": "Sì , Marco viene oggi presto.",
        "translation": "Yes, Marco comes early today.",
        "conjugated_verb": None,
        "infinitive": None,
        "prepositions": [],
    }
    ex = _postprocess_sentence(s, "marco", None, False, rng=_rng())
    assert ex is not None
    assert "" not in ex["scrambled"]


def test_T1_2_e_complex_prep_dopo_stays_visible():
    s = _make_prep_sentence("dopo", "Mangio dopo la scuola oggi.", "scuola")
    ex = _postprocess_sentence(s, "scuola", None, False, rng=_rng())
    assert ex is not None
    assert "dopo" in [c.lower() for c in ex["scrambled"]]
    assert ex["preps"] == {}


def test_T1_2_f_membership_simple_and_articolate_present():
    """All simple preps + key articolate forms must be in the whitelist."""
    from server import ITALIAN_PREPOSITIONS

    simple = {"di", "a", "da", "in", "con", "su", "per", "tra", "fra"}
    assert simple <= ITALIAN_PREPOSITIONS

    articolate_sample = {
        "del",
        "della",
        "degli",
        "delle",
        "dell'",
        "al",
        "alla",
        "agli",
        "alle",
        "all'",
        "dal",
        "dalla",
        "dagli",
        "dalle",
        "dall'",
        "nel",
        "nella",
        "negli",
        "nelle",
        "nell'",
        "sul",
        "sulla",
        "sugli",
        "sulle",
        "sull'",
        "col",
        "coi",
        "colla",
    }
    assert articolate_sample <= ITALIAN_PREPOSITIONS


def test_T1_2_g_complex_preps_and_time_elided_excluded():
    """Complex preps and time-elided forms must NOT be in the whitelist."""
    from server import ITALIAN_PREPOSITIONS

    complex_preps = {
        "attraverso",
        "verso",
        "oltre",
        "dopo",
        "prima",
        "senza",
        "durante",
        "lungo",
        "dietro",
        "davanti",
        "sopra",
        "sotto",
        "fuori",
        "dentro",
        "presso",
        "secondo",
        "tramite",
        "eccetto",
        "salvo",
        "mediante",
        "entro",
        "fino",
    }
    time_elided = {"d'estate", "d'inverno", "d'autunno"}
    archaic_articolate = {"collo", "cogli", "colle"}

    intersection = ITALIAN_PREPOSITIONS & (complex_preps | time_elided | archaic_articolate)
    assert intersection == set(), f"unexpected entries in whitelist: {intersection}"


def test_T3_3_e2_participle_scrub_for_leaked_extra():
    """Full compound + LLM leaked extra `partecipato` elsewhere → scrub catches it."""
    target_entry = {"verb_analysis": {"is_verb": True, "past_participle": "partecipato"}}
    s = {
        "word": "partecipare",
        "tense": "passato prossimo",
        "sentence": "Aveva partecipato al partecipato concorso.",
        "translation": "(nonsense — illustrative).",
        "conjugated_verb": "aveva partecipato",
        "infinitive": "partecipare",
        "subject": "lui",
        "prepositions": [],
    }
    ex = _postprocess_sentence(s, "partecipare", target_entry, True, rng=_rng())
    assert ex is not None
    chips = [c.lower() for c in ex["scrambled"]]
    assert "partecipare" in chips
    assert "partecipato" not in chips


# ─── B1 complexity guardrails ───


def test_b1_guard_drops_nested_relative_trapassato():
    s = {
        "word": "fare",
        "tense": "trapassato prossimo",
        "sentence": "Avevo già fatto tutto quello che avevo da fare.",
        "translation": "I had already done everything I had to do.",
        "conjugated_verb": "avevo fatto",
        "infinitive": "fare",
        "subject": "io",
        "prepositions": [],
    }
    assert _postprocess_sentence(s, "fare", None, True, rng=_rng()) is None


def test_b1_guard_drops_stacked_temporal_subjunctive_modal():
    s = {
        "word": "sperare",
        "tense": "imperfetto",
        "sentence": "Speravo che appena finissi il lavoro, potessi andare a casa.",
        "translation": "I hoped that as soon as I finished work, I could go home.",
        "conjugated_verb": "speravo",
        "infinitive": "sperare",
        "subject": "io",
        "prepositions": [],
    }
    assert _postprocess_sentence(s, "sperare", None, True, rng=_rng()) is None


def test_b1_guard_drops_punctuated_stacked_subordination():
    s = {
        "word": "sperare",
        "tense": "imperfetto",
        "sentence": "Speravo che, appena finissi il lavoro, tornassi a casa.",
        "translation": "I hoped that, as soon as I finished work, you would go home.",
        "conjugated_verb": "speravo",
        "infinitive": "sperare",
        "subject": "io",
        "prepositions": [],
    }
    assert _postprocess_sentence(s, "sperare", None, True, rng=_rng()) is None


def test_b1_guard_allows_concrete_trapassato_sentence():
    s = {
        "word": "comprare",
        "tense": "trapassato prossimo",
        "sentence": "Avevo già comprato il biglietto.",
        "translation": "I had already bought the ticket.",
        "conjugated_verb": "avevo comprato",
        "infinitive": "comprare",
        "subject": "io",
        "prepositions": [],
    }
    ex = _postprocess_sentence(s, "comprare", None, True, rng=_rng())
    assert ex is not None
    assert "comprare" in [chip.lower() for chip in ex["scrambled"]]


def test_b1_guard_drops_sentences_over_eight_words():
    s = {
        "word": "prenotazione",
        "tense": "passato prossimo",
        "sentence": "Ho confermato la prenotazione per domani mattina alle otto.",
        "translation": "I confirmed the reservation for tomorrow morning at eight.",
        "conjugated_verb": "ho confermato",
        "infinitive": "confermare",
        "subject": "io",
        "prepositions": [],
    }
    assert _postprocess_sentence(s, "prenotazione", None, False, rng=_rng()) is None


def test_b1_guard_allows_eight_word_advanced_sentence():
    s = {
        "word": "pagare",
        "tense": "trapassato prossimo",
        "sentence": "Avevo già pagato il conto prima di uscire.",
        "translation": "I had already paid the bill before leaving.",
        "conjugated_verb": "avevo pagato",
        "infinitive": "pagare",
        "subject": "io",
        "prepositions": [],
    }
    ex = _postprocess_sentence(s, "pagare", None, True, rng=_rng())
    assert ex is not None
    assert len(ex["answer"].split()) == 8


# ─── Required tense coverage and validation ───


def test_required_tense_quota_uses_enabled_settings_evenly():
    assert server._required_tense_quota(
        ["presente", "imperfetto", "futuro semplice"],
        8,
    ) == [
        "presente",
        "imperfetto",
        "futuro semplice",
        "presente",
        "imperfetto",
        "futuro semplice",
        "presente",
        "imperfetto",
    ]


def test_required_tense_guard_rejects_label_and_form_mismatch():
    context = {**_scenario_context(), "required_tense": "futuro semplice"}

    wrong_label = _scenario_sentence(
        tense="condizionale presente",
        sentence="Ripeterei l'indirizzo alla stazione.",
        conjugated_verb="ripeterei",
        subject="io",
    )
    assert (
        _postprocess_sentence(
            wrong_label,
            "ripetere",
            {"verb_analysis": {"is_verb": True}},
            True,
            requested_keys={"ripetere"},
            rng=_rng(),
            scenario_context=context,
        )
        is None
    )

    wrong_form = _scenario_sentence(
        tense="futuro semplice",
        sentence="Ripeterei l'indirizzo alla stazione.",
        conjugated_verb="ripeterei",
        subject="io",
    )
    assert (
        _postprocess_sentence(
            wrong_form,
            "ripetere",
            {"verb_analysis": {"is_verb": True}},
            True,
            requested_keys={"ripetere"},
            rng=_rng(),
            scenario_context=context,
        )
        is None
    )

    good = _scenario_sentence(
        tense="futuro semplice",
        sentence="Ripeterò l'indirizzo alla stazione domani.",
        conjugated_verb="ripeterò",
        subject="io",
    )
    assert (
        _postprocess_sentence(
            good,
            "ripetere",
            {"verb_analysis": {"is_verb": True}},
            True,
            requested_keys={"ripetere"},
            rng=_rng(),
            scenario_context=context,
        )
        is not None
    )


def test_required_tense_guard_allows_present_auxiliary_as_main_verb():
    context = {**_scenario_context(), "required_tense": "presente"}
    s = _scenario_sentence(
        word="stanco",
        tense="presente",
        sentence="Sono stanco dopo il lavoro.",
        conjugated_verb="sono",
        infinitive="essere",
        subject="io",
    )
    assert (
        _postprocess_sentence(
            s,
            "stanco",
            None,
            False,
            requested_keys={"stanco"},
            rng=_rng(),
            scenario_context=context,
        )
        is not None
    )


def test_required_tense_guard_rejects_future_false_positive_noun():
    context = {**_scenario_context(), "required_tense": "futuro semplice"}
    s = _scenario_sentence(
        word="pagare",
        tense="futuro semplice",
        sentence="La signora paga il conto.",
        conjugated_verb="signora",
        infinitive="pagare",
        subject="lei",
    )
    assert (
        _postprocess_sentence(
            s,
            "pagare",
            {"verb_analysis": {"is_verb": True}},
            True,
            requested_keys={"pagare"},
            rng=_rng(),
            scenario_context=context,
        )
        is None
    )


def test_required_tense_guard_rejects_bare_infinitive_as_present():
    context = {**_scenario_context(), "required_tense": "presente"}
    s = _scenario_sentence(
        word="conto",
        tense="presente",
        sentence="Vorrei pagare il conto.",
        conjugated_verb="pagare",
        infinitive="pagare",
        subject="io",
    )
    assert (
        _postprocess_sentence(
            s,
            "conto",
            None,
            False,
            requested_keys={"conto"},
            rng=_rng(),
            scenario_context=context,
        )
        is None
    )


# ─── B1 scenario/function alignment ───


def _scenario_context():
    return {
        "word": "ripetere",
        "scenario_id": "travel_logistics",
        "allowed_scenarios": ["Ask how to get to a destination"],
        "allowed_functions": ["request", "question"],
    }


def _scenario_sentence(**overrides):
    s = {
        "word": "ripetere",
        "scenario_id": "travel_logistics",
        "scenario_label": "Ask how to get to a destination",
        "communicative_function": "request",
        "tense": "imperativo",
        "sentence": "Ripeta l'indirizzo, per favore adesso.",
        "translation": "Please repeat the address.",
        "conjugated_verb": "ripeta",
        "infinitive": "ripetere",
        "subject": "Lei",
        "prepositions": [],
    }
    s.update(overrides)
    return s


def test_scenario_guard_requires_valid_metadata():
    assert _scenario_guard_rejection_reason(
        _scenario_sentence(scenario_id="work_and_study"),
        _scenario_context(),
    )
    assert _scenario_guard_rejection_reason(
        _scenario_sentence(communicative_function="motivation"),
        _scenario_context(),
    )
    assert _scenario_guard_rejection_reason(
        _scenario_sentence(scenario_label="Travel and transport logistics"),
        _scenario_context(),
    )
    assert (
        _scenario_guard_rejection_reason(_scenario_sentence(), _scenario_context())
        is None
    )


def test_scenario_guard_rejects_imperative_description_frame():
    context = {
        "scenario_id": "daily_routine",
        "allowed_scenarios": ["Describe your typical day"],
        "allowed_functions": ["description"],
    }
    s = {
        "word": "trascorrere",
        "scenario_id": "daily_routine",
        "scenario_label": "Describe your typical day",
        "communicative_function": "description",
        "tense": "imperativo",
        "sentence": "Trascorri il tempo libero all'aperto.",
        "conjugated_verb": "trascorri",
        "infinitive": "trascorrere",
        "subject": "tu",
    }
    assert _scenario_guard_rejection_reason(s, context)


def test_scenario_guard_allows_imperative_suggestion_frame():
    context = {
        "scenario_id": "making_plans",
        "allowed_scenarios": ["Suggest how to spend the weekend"],
        "allowed_functions": ["suggestion"],
    }
    s = {
        "word": "trascorrere",
        "scenario_id": "making_plans",
        "scenario_label": "Suggest how to spend the weekend",
        "communicative_function": "suggestion",
        "tense": "imperativo",
        "sentence": "Trascorri il weekend con noi.",
        "conjugated_verb": "trascorri",
        "infinitive": "trascorrere",
        "subject": "tu",
    }
    assert _scenario_guard_rejection_reason(s, context) is None


def test_scenario_guard_rejects_user_marked_grammar_showcases():
    context = {
        "scenario_id": "work_and_study",
        "allowed_scenarios": ["Discuss study difficulties"],
        "allowed_functions": ["description", "explanation"],
    }
    bad_rows = [
        "Sarà scorso un anno da quando ci siamo incontrati.",
        "Superate le vostre paure e affrontate le sfide.",
        "Sarebbe fastidioso dover aspettare tanto.",
        "Prima o poi dovremo affrontare il problema.",
    ]
    for sentence in bad_rows:
        s = {
            "word": "x",
            "scenario_id": "work_and_study",
            "scenario_label": "Discuss study difficulties",
            "communicative_function": "description",
            "tense": "futuro semplice",
            "sentence": sentence,
        }
        assert _scenario_guard_rejection_reason(s, context)


def test_scenario_guard_rejects_short_contextless_fragments():
    context = {
        "scenario_id": "work_and_study",
        "allowed_scenarios": ["Discuss study difficulties"],
        "allowed_functions": ["description", "explanation"],
    }
    bad_rows = [
        "È un sinonimo",
        "È stato inaspettato",
        "È scorso il tempo",
        "C'è una parete",
        "Ho fatto almeno",
        "Spero di finire almeno",
        "La casa è di fronte",
    ]
    for sentence in bad_rows:
        s = {
            "word": "x",
            "scenario_id": "work_and_study",
            "scenario_label": "Discuss study difficulties",
            "communicative_function": "description",
            "tense": "presente",
            "sentence": sentence,
        }
        assert _scenario_guard_rejection_reason(s, context)


def test_scenario_guard_rejects_bad_family_articles_broadly():
    context = {
        "scenario_id": "family_and_relationships",
        "allowed_scenarios": ["Describe your family"],
        "allowed_functions": ["description"],
    }
    for sentence in (
        "Il mio padre lavora in banca.",
        "La tua madre prepara la cena.",
        "Il nostro fratello vive a Roma.",
    ):
        s = {
            "word": "famiglia",
            "scenario_id": "family_and_relationships",
            "scenario_label": "Describe your family",
            "communicative_function": "description",
            "tense": "presente",
            "sentence": sentence,
        }
        assert _scenario_guard_rejection_reason(s, context)

    for sentence in (
        "Il mio fratello maggiore vive a Roma.",
        "Il mio padre adottivo vive a Roma.",
        "La mia sorella gemella studia qui.",
    ):
        allowed = {
            "word": "fratello",
            "scenario_id": "family_and_relationships",
            "scenario_label": "Describe your family",
            "communicative_function": "description",
            "tense": "presente",
            "sentence": sentence,
        }
        assert _scenario_guard_rejection_reason(allowed, context) is None


def test_scenario_guard_rejects_false_congiuntivo_label():
    context = {
        "scenario_id": "connectors_time_phrases",
        "allowed_scenarios": ["Sequence a simple plan"],
        "allowed_functions": ["description"],
    }
    s = {
        "word": "prima o poi",
        "scenario_id": "connectors_time_phrases",
        "scenario_label": "Sequence a simple plan",
        "communicative_function": "description",
        "tense": "congiuntivo presente",
        "sentence": "Prima o poi capisco",
    }
    assert _scenario_guard_rejection_reason(s, context)


def test_scenario_guard_rejects_scorso_without_time_noun():
    context = {
        "scenario_id": "travel_logistics",
        "allowed_scenarios": ["Report a travel delay"],
        "allowed_functions": ["description"],
    }
    bad = {
        "word": "scorso",
        "scenario_id": "travel_logistics",
        "scenario_label": "Report a travel delay",
        "communicative_function": "description",
        "tense": "presente",
        "sentence": "Il treno è partito scorso",
    }
    good = {
        **bad,
        "sentence": "Il mese scorso ho preso il treno",
        "tense": "passato prossimo",
        "conjugated_verb": "ho preso",
    }
    assert _scenario_guard_rejection_reason(bad, context)
    assert _scenario_guard_rejection_reason(good, context) is None


def test_scenario_guard_rejects_incomplete_motion_sentence():
    context = {
        "scenario_id": "travel_logistics",
        "allowed_scenarios": ["Talk about a recent trip"],
        "allowed_functions": ["narration"],
    }
    s = {
        "word": "scorso",
        "scenario_id": "travel_logistics",
        "scenario_label": "Talk about a recent trip",
        "communicative_function": "narration",
        "tense": "passato prossimo",
        "sentence": "L'anno scorso sono andato",
        "conjugated_verb": "sono andato",
    }
    assert _scenario_guard_rejection_reason(s, context)


def test_scenario_guard_rejects_tense_label_mismatch():
    context = {
        "scenario_id": "work_and_study",
        "allowed_scenarios": ["Discuss work tools"],
        "allowed_functions": ["description"],
    }
    s = {
        "word": "aggiornare",
        "scenario_id": "work_and_study",
        "scenario_label": "Discuss work tools",
        "communicative_function": "description",
        "tense": "futuro semplice",
        "sentence": "Aggiornerei il mio computer",
        "conjugated_verb": "aggiornerei",
    }
    assert _scenario_guard_rejection_reason(s, context)


def test_scenario_guard_rejects_malformed_reflexive_infinitive():
    context = {
        "scenario_id": "travel_logistics",
        "allowed_scenarios": ["Describe moving around a city"],
        "allowed_functions": ["description"],
    }
    s = {
        "word": "spostarmi",
        "scenario_id": "travel_logistics",
        "scenario_label": "Describe moving around a city",
        "communicative_function": "description",
        "tense": "presente",
        "sentence": "Mi spostarmi a Roma",
    }
    assert _scenario_guard_rejection_reason(s, context)


def test_scenario_guard_allows_polite_condizionale_request():
    context = {
        "scenario_id": "food_and_restaurants",
        "allowed_scenarios": ["Ask for the bill"],
        "allowed_functions": ["request", "question"],
    }
    s = {
        "word": "conto",
        "scenario_id": "food_and_restaurants",
        "scenario_label": "Ask for the bill",
        "communicative_function": "request",
        "tense": "condizionale presente",
        "sentence": "Vorrei pagare il conto, per favore.",
    }
    assert _scenario_guard_rejection_reason(s, context) is None


def test_scenario_guard_allows_concrete_condizionale_willingness():
    context = {
        "scenario_id": "work_and_study",
        "allowed_scenarios": ["Discuss office paperwork"],
        "allowed_functions": ["description"],
    }
    s = {
        "word": "sbrigare",
        "scenario_id": "work_and_study",
        "scenario_label": "Discuss office paperwork",
        "communicative_function": "description",
        "tense": "condizionale presente",
        "sentence": "Sbrigherei volentieri la pratica domani.",
        "conjugated_verb": "sbrigherei",
    }
    assert _scenario_guard_rejection_reason(s, context) is None


def test_scenario_guard_rejects_abstract_condizionale():
    context = {
        "scenario_id": "opinions_and_preferences",
        "allowed_scenarios": ["Express an opinion about a movie"],
        "allowed_functions": ["opinion"],
    }
    s = {
        "word": "fastidioso",
        "scenario_id": "opinions_and_preferences",
        "scenario_label": "Express an opinion about a movie",
        "communicative_function": "opinion",
        "tense": "condizionale presente",
        "sentence": "Sarebbe fastidioso dover aspettare tanto.",
    }
    assert _scenario_guard_rejection_reason(s, context)


def test_scenario_postprocess_adds_metadata_and_rejects_missing_function():
    ex = _postprocess_sentence(
        _scenario_sentence(),
        "ripetere",
        {"verb_analysis": {"is_verb": True}},
        True,
        requested_keys={"ripetere"},
        rng=_rng(),
        scenario_context=_scenario_context(),
    )
    assert ex is not None
    assert ex["scenario_id"] == "travel_logistics"
    assert ex["communicative_function"] == "request"

    assert (
        _postprocess_sentence(
            _scenario_sentence(communicative_function=""),
            "ripetere",
            {"verb_analysis": {"is_verb": True}},
            True,
            requested_keys={"ripetere"},
            rng=_rng(),
            scenario_context=_scenario_context(),
        )
        is None
    )


def test_build_review_word_entry_includes_curriculum_context():
    curriculum = server._load_review_b1_curriculum()
    entry = {
        "canonical_key": "ripetere",
        "priority": "B1_CORE",
        "b1_category": "travel_logistics",
        "b1_difficulty_tag": "B1_CORE",
        "example_sentence": "Può ripetere l'indirizzo, per favore?",
        "example_translation": "Can you repeat the address, please?",
        "verb_analysis": {"is_verb": True},
    }
    item = _build_review_word_entry(
        "ripetere",
        entry,
        curriculum,
        ["presente", "passato prossimo"],
        "passato prossimo",
    )
    assert item is not None
    assert item["b1_category"] == "travel_logistics"
    assert item["scenario_id"] == "travel_logistics"
    assert item["scenario_hints"]
    assert item["communicative_function_hints"]
    assert item["register_notes"]
    assert item["required_tense"] == "passato prossimo"
    assert item["tense"] == "passato prossimo"
    assert item["max_words"] == 8
    assert "conversational" in item["style"]
    assert item["reference_example"] == "Può ripetere l'indirizzo, per favore?"


def test_compile_exercise_spec_uses_same_priority_precedence_as_due_reviews():
    curriculum = server._load_review_b1_curriculum()
    entry = {
        "canonical_key": "consegna",
        "priority": "B1_CORE",
        "b1_metadata": {"priority": "B1_NA"},
        "b1_category": "travel_logistics",
    }

    spec, skip = server._compile_exercise_spec(
        "consegna",
        entry,
        curriculum,
        ["B1_CORE"],
        None,
    )
    disabled_spec, disabled_skip = server._compile_exercise_spec(
        "consegna",
        entry,
        curriculum,
        ["B1_NA"],
        None,
    )

    assert skip is None
    assert spec is not None
    assert spec.b1_priority == "B1_CORE"
    assert disabled_spec is None
    assert disabled_skip.reason_code == "b1_priority_disabled"


def test_candidate_validation_rejects_nonfallback_tense_for_word_order():
    curriculum = server._load_review_b1_curriculum()
    entry = {
        "canonical_key": "avanzati",
        "priority": "B1_PLUS",
        "b1_category": "work_and_study",
    }
    spec, skip = server._compile_exercise_spec(
        "avanzati",
        entry,
        curriculum,
        ["B1_PLUS"],
        None,
    )
    assert skip is None
    row = {
        "word": "avanzati",
        "scenario_id": "work_and_study",
        "scenario_label": "Discuss study difficulties",
        "communicative_function": "description",
        "tense": "trapassato prossimo",
        "sentence": "I corsi avanzati erano finiti ieri.",
        "translation": "The advanced courses had ended yesterday.",
        "conjugated_verb": "erano finiti",
        "infinitive": "finire",
        "subject": "i corsi",
        "prepositions": [],
    }
    errors = server._candidate_validation_errors(
        spec,
        row,
        enabled_tenses=["presente"],
    )
    assert {"reason_code": "tense_not_enabled", "field": "tense"} not in errors
    assert {"reason_code": "fallback_tense_not_allowed", "field": "tense"} in errors


def test_candidate_validation_checks_clean_verb_form_against_reported_tense():
    curriculum = server._load_review_b1_curriculum()
    entry = {
        "canonical_key": "ripetere",
        "priority": "B1_CORE",
        "b1_category": "travel_logistics",
        "verb_analysis": {"is_verb": True},
    }
    spec, skip = server._compile_exercise_spec(
        "ripetere",
        entry,
        curriculum,
        ["B1_CORE"],
        None,
    )
    assert skip is None
    row = {
        "word": "ripetere",
        "scenario_id": "travel_logistics",
        "scenario_label": "Ask how to get to a destination",
        "communicative_function": "description",
        "tense": "presente",
        "sentence": "Ieri ripetevo l'indirizzo alla stazione.",
        "translation": "Yesterday I repeated the address at the station.",
        "conjugated_verb": "ripetevo",
        "infinitive": "ripetere",
        "subject": "io",
        "prepositions": [],
    }
    errors = server._candidate_validation_errors(
        spec,
        row,
        enabled_tenses=["presente"],
    )
    assert {"reason_code": "tense_guard", "field": "conjugated_verb"} in errors


def test_candidate_validation_rejects_disabled_self_consistent_verb_tense():
    curriculum = server._load_review_b1_curriculum()
    entry = {
        "canonical_key": "ripetere",
        "priority": "B1_CORE",
        "b1_category": "travel_logistics",
        "verb_analysis": {"is_verb": True, "infinitive": "ripetere"},
    }
    spec, skip = server._compile_exercise_spec(
        "ripetere",
        entry,
        curriculum,
        ["B1_CORE"],
        None,
    )
    assert skip is None
    assert spec.as_context()["target_key"] == "ripetere"
    row = {
        "word": "ripetere",
        "scenario_id": "travel_logistics",
        "scenario_label": "Ask how to get to a destination",
        "communicative_function": "description",
        "tense": "imperfetto",
        "sentence": "Ieri ripetevo l'indirizzo alla stazione.",
        "translation": "Yesterday I repeated the address at the station.",
        "conjugated_verb": "ripetevo",
        "infinitive": "ripetere",
        "subject": "io",
        "prepositions": [],
    }
    errors = server._candidate_validation_errors(
        spec,
        row,
        enabled_tenses=["presente"],
    )
    assert {"reason_code": "tense_not_enabled", "field": "tense"} in errors


def test_word_order_tolerates_single_supporting_verb_tense_mislabel():
    """Contract: for word_order recognition the supporting verb's tense is
    incidental, so a mislabeled supporting tense must NOT drop a valid exercise
    (the target word is the lesson). Tense honesty is enforced for conjugation."""
    curriculum = server._load_review_b1_curriculum()
    entry = {
        "canonical_key": "tramite",
        "priority": "B1_CORE",
        "b1_category": "work_and_study",
    }
    spec, skip = server._compile_exercise_spec(
        "tramite",
        entry,
        curriculum,
        ["B1_CORE"],
        None,
    )
    assert skip is None
    row = {
        "word": "tramite",
        "scenario_id": "work_and_study",
        "scenario_label": "Send a document at work",
        "communicative_function": "description",
        "tense": "presente",
        "sentence": "Invierò il documento tramite email.",
        "translation": "I will send the document by email.",
        "conjugated_verb": "invierò",
        "infinitive": "inviare",
        "subject": "io",
        "prepositions": [],
    }
    errors = server._candidate_validation_errors(
        spec,
        row,
        enabled_tenses=["presente", "futuro semplice"],
    )
    assert not any(e["reason_code"] == "tense_guard" for e in errors), errors


def test_word_order_conjugated_verb_field_is_advisory():
    """Contract: for word_order recognition the conjugated_verb field is advisory
    metadata. A stray/absent supporting-verb value must NOT drop the exercise — the
    target phrase's own visibility is what's enforced (checked separately). The
    conjugated_verb-must-be-visible rule remains strict for conjugation drills."""
    curriculum = server._load_review_b1_curriculum()
    entry = {
        "canonical_key": "ce l'ho",
        "priority": "B1_CORE",
        "b1_category": "daily_routine",
    }
    spec, skip = server._compile_exercise_spec(
        "ce l'ho",
        entry,
        curriculum,
        ["B1_CORE"],
        None,
    )
    assert skip is None
    row = {
        "word": "ce l'ho",
        "scenario_id": "daily_routine",
        "scenario_label": "Describe your typical day",
        "communicative_function": "description",
        "tense": "futuro semplice",
        "sentence": "Ce l'ho nel mio prossimo piano.",
        "translation": "I have it in my next plan.",
        "conjugated_verb": "avrò",
        "infinitive": "avere",
        "subject": "io",
        "prepositions": [],
    }
    errors = server._candidate_validation_errors(
        spec,
        row,
        enabled_tenses=["futuro semplice"],
    )
    assert not any(
        e["reason_code"] == "conjugated_verb_not_in_sentence" for e in errors
    ), errors
    # The fixed phrase itself is still required to be visible.
    assert not any(e["reason_code"] == "target_not_visible" for e in errors), errors


def test_word_order_tolerates_present_progressive_supporting_verb():
    """Contract: word_order recognition does not drop a valid sentence because the
    supporting verb is a present progressive labeled as future — tense is incidental."""
    curriculum = server._load_review_b1_curriculum()
    entry = {
        "canonical_key": "verso",
        "priority": "B1_CORE",
        "b1_category": "travel_logistics",
    }
    spec, skip = server._compile_exercise_spec(
        "verso",
        entry,
        curriculum,
        ["B1_CORE"],
        None,
    )
    assert skip is None
    row = {
        "word": "verso",
        "scenario_id": "travel_logistics",
        "scenario_label": "Ask how to get to a destination",
        "communicative_function": "description",
        "tense": "futuro semplice",
        "sentence": "Sto andando verso la stazione.",
        "translation": "I am going toward the station.",
        "conjugated_verb": "sto andando",
        "infinitive": "andare",
        "subject": "io",
        "prepositions": [],
    }
    errors = server._candidate_validation_errors(
        spec,
        row,
        enabled_tenses=["futuro semplice"],
    )
    assert not any(e["reason_code"] == "tense_guard" for e in errors), errors


def test_candidate_validation_allows_common_support_verb_outside_word_order_target():
    curriculum = server._load_review_b1_curriculum()
    entry = {
        "canonical_key": "anzi",
        "priority": "B1_CORE",
        "b1_category": "opinions_and_preferences",
    }
    spec, skip = server._compile_exercise_spec(
        "anzi",
        entry,
        curriculum,
        ["B1_CORE"],
        None,
    )
    assert skip is None
    row = {
        "word": "anzi",
        "scenario_id": "opinions_and_preferences",
        "scenario_label": "Express an opinion about a movie",
        "communicative_function": "opinion",
        "tense": "condizionale presente",
        "sentence": "Sono stanco, anzi, potrei dormire.",
        "translation": "I am tired, actually, I could sleep.",
        "conjugated_verb": "potrei",
        "infinitive": "potere",
        "subject": "io",
        "prepositions": [],
    }
    errors = server._candidate_validation_errors(
        spec,
        row,
        enabled_tenses=["condizionale presente"],
    )
    assert {"reason_code": "disabled_tense_in_sentence", "field": "sentence"} not in errors


def test_word_order_records_selected_tense_policy_when_natural():
    curriculum = server._load_review_b1_curriculum()
    spec, skip = server._compile_exercise_spec(
        "cartina",
        {
            "canonical_key": "cartina",
            "priority": "B1_CORE",
            "b1_category": "travel_logistics",
        },
        curriculum,
        ["B1_CORE"],
        None,
    )
    assert skip is None
    row = {
        "word": "cartina",
        "scenario_id": "travel_logistics",
        "scenario_label": "Ask for directions",
        "communicative_function": "request",
        "tense": "condizionale presente",
        "sentence": "Vorrei una cartina della città.",
        "translation": "I would like a city map.",
        "conjugated_verb": "vorrei",
        "infinitive": "volere",
        "subject": "io",
        "prepositions": [],
    }

    errors = server._candidate_validation_errors(
        spec,
        row,
        enabled_tenses=["condizionale presente"],
    )

    assert errors == []
    assert row["tense_policy"] == server.TENSE_POLICY_SELECTED
    assert row["selected_tense"] == "condizionale presente"
    assert row["fallback_reason"] is None


def test_word_order_records_fallback_policy_when_selected_tense_is_unnatural():
    curriculum = server._load_review_b1_curriculum()
    spec, skip = server._compile_exercise_spec(
        "stretta",
        {
            "canonical_key": "stretta",
            "priority": "B1_CORE",
            "b1_category": "travel_logistics",
        },
        curriculum,
        ["B1_CORE"],
        None,
    )
    assert skip is None
    row = {
        "word": "stretta",
        "scenario_id": "travel_logistics",
        "scenario_label": "Describe a street",
        "communicative_function": "description",
        "tense": "presente",
        "sentence": "La strada qui è molto stretta.",
        "translation": "The street here is very narrow.",
        "conjugated_verb": "è",
        "infinitive": "essere",
        "subject": "la strada",
        "prepositions": [],
    }

    errors = server._candidate_validation_errors(
        spec,
        row,
        enabled_tenses=["imperativo"],
    )

    assert errors == []
    assert row["tense_policy"] == server.TENSE_POLICY_FALLBACK
    assert row["selected_tense"] == "imperativo"
    assert row["fallback_reason"] == server.FALLBACK_REASON_SELECTED_TENSE_UNNATURAL


def test_fixed_phrase_records_preserved_policy_for_internal_unselected_tense():
    curriculum = server._load_review_b1_curriculum()
    spec, skip = server._compile_exercise_spec(
        "ce l'ho",
        {
            "canonical_key": "ce l'ho",
            "priority": "B1_CORE",
            "b1_category": "daily_routine",
        },
        curriculum,
        ["B1_CORE"],
        None,
    )
    assert skip is None
    row = {
        "word": "ce l'ho",
        "scenario_id": "daily_routine",
        "scenario_label": "Check a bag",
        "communicative_function": "description",
        "tense": "presente",
        "sentence": "Ce l'ho nella borsa adesso.",
        "translation": "I have it in my bag now.",
        "conjugated_verb": "",
        "infinitive": "",
        "subject": "io",
        "prepositions": [],
    }

    errors = server._candidate_validation_errors(
        spec,
        row,
        enabled_tenses=["trapassato prossimo"],
    )

    assert errors == []
    assert row["tense_policy"] == server.TENSE_POLICY_FIXED_PHRASE
    assert row["selected_tense"] == "trapassato prossimo"
    assert row["fallback_reason"] == server.FALLBACK_REASON_FIXED_PHRASE


def test_candidate_validation_allows_visible_supporting_verb_for_fixed_phrase():
    curriculum = server._load_review_b1_curriculum()
    entry = {
        "canonical_key": "ce l'ho",
        "priority": "B1_CORE",
        "b1_category": "daily_routine",
    }
    spec, skip = server._compile_exercise_spec(
        "ce l'ho",
        entry,
        curriculum,
        ["B1_CORE"],
        None,
    )
    assert skip is None
    row = {
        "word": "ce l'ho",
        "scenario_id": "daily_routine",
        "scenario_label": "Describe your typical day",
        "communicative_function": "request",
        "tense": "imperativo",
        "sentence": "Dimmi se ce l'ho ancora.",
        "translation": "Tell me if I still have it.",
        "conjugated_verb": "dimmi",
        "infinitive": "dire",
        "subject": "tu",
        "prepositions": [],
    }
    errors = server._candidate_validation_errors(
        spec,
        row,
        enabled_tenses=["imperativo"],
    )
    assert {
        "reason_code": "conjugated_verb_not_in_sentence",
        "field": "conjugated_verb",
    } not in errors
    assert {"reason_code": "tense_guard", "field": "conjugated_verb"} not in errors
    assert {"reason_code": "disabled_tense_in_sentence", "field": "sentence"} not in errors


def test_phrase_specs_use_phrase_bounds_and_explicit_skips():
    curriculum = server._load_review_b1_curriculum()
    entry = {
        "canonical_key": "in fondo ognuno di noi",
        "priority": "B1_CORE",
        "b1_category": "opinions_and_preferences",
    }
    spec, skip = server._compile_exercise_spec(
        "in fondo ognuno di noi",
        entry,
        curriculum,
        ["B1_CORE"],
        None,
    )
    assert skip is None
    assert spec.exercise_kind == "word_order"
    assert spec.visibility_rule == "exact_phrase_visible"
    assert spec.tense_enforced is False
    assert spec.min_words == 7
    assert spec.max_words == 9

    single_spec, single_skip = server._compile_exercise_spec(
        "consegna",
        {
            "canonical_key": "consegna",
            "priority": "B1_CORE",
            "b1_category": "travel_logistics",
        },
        curriculum,
        ["B1_CORE"],
        None,
    )
    assert single_skip is None
    assert single_spec.min_words == 5
    assert single_spec.max_words == 8

    long_spec, long_skip = server._compile_exercise_spec(
        "uno due tre quattro cinque sei",
        {
            "canonical_key": "uno due tre quattro cinque sei",
            "priority": "B1_CORE",
            "b1_category": "daily_routine",
        },
        curriculum,
        ["B1_CORE"],
        None,
    )
    assert long_spec is None
    assert long_skip.reason_code == "phrase_too_long_for_exercise"

    accent_spec, accent_skip = server._compile_exercise_spec(
        "e tutto a posto",
        {
            "canonical_key": "e tutto a posto",
            "priority": "B1_CORE",
            "b1_category": "daily_routine",
        },
        curriculum,
        ["B1_CORE"],
        None,
    )
    assert accent_spec is None
    assert accent_skip.reason_code == "missing_accent_variant"


def test_target_shape_override_wins_before_clean_verb_detection():
    curriculum = server._load_review_b1_curriculum()
    spec, skip = server._compile_exercise_spec(
        "cantare",
        {
            "canonical_key": "cantare",
            "priority": "B1_CORE",
            "b1_category": "daily_routine",
            "target_shape_override": server.TARGET_SHAPE_FIXED_PHRASE,
            "verb_analysis": {"is_verb": True, "infinitive": "cantare"},
        },
        curriculum,
        ["B1_CORE"],
        None,
    )
    assert skip is None
    assert spec.target_shape == server.TARGET_SHAPE_FIXED_PHRASE
    assert spec.exercise_kind == "word_order"
    assert spec.tense_enforced is False


def test_phrase_visibility_and_external_compound_guards():
    curriculum = server._load_review_b1_curriculum()
    entry = {
        "canonical_key": "ce l'ho",
        "priority": "B1_CORE",
        "b1_category": "daily_routine",
    }
    spec, skip = server._compile_exercise_spec(
        "ce l'ho",
        entry,
        curriculum,
        ["B1_CORE"],
        None,
    )
    assert skip is None

    split_row = {
        "word": "ce l'ho",
        "scenario_id": "daily_routine",
        "scenario_label": "Check a bag before travel",
        "communicative_function": "request",
        "tense": "imperativo",
        "sentence": "Dimmi se ce l' ho in borsa.",
        "translation": "Tell me if I have it in my bag.",
        "conjugated_verb": "dimmi",
        "infinitive": "dire",
        "subject": "tu",
        "prepositions": [],
    }
    assert {"reason_code": "target_not_visible", "field": "sentence"} in (
        server._candidate_validation_errors(spec, split_row, enabled_tenses=["imperativo"])
    )

    compound_row = {
        **split_row,
        "sentence": "Dimmi se ce l'ho fatto oggi.",
    }
    assert {
        "reason_code": "target_phrase_used_in_external_compound",
        "field": "sentence",
    } in server._candidate_validation_errors(
        spec,
        compound_row,
        enabled_tenses=["imperativo"],
    )

    accent_spec, accent_skip = server._compile_exercise_spec(
        "è tutto a posto",
        {
            "canonical_key": "è tutto a posto",
            "priority": "B1_CORE",
            "b1_category": "daily_routine",
        },
        curriculum,
        ["B1_CORE"],
        None,
    )
    assert accent_skip is None
    accentless_row = {
        "word": "è tutto a posto",
        "scenario_id": "daily_routine",
        "scenario_label": "Check a document",
        "communicative_function": "request",
        "tense": "imperativo",
        "sentence": "Dimmi se e tutto a posto.",
        "translation": "Tell me whether everything is all right.",
        "conjugated_verb": "dimmi",
        "infinitive": "dire",
        "subject": "tu",
        "prepositions": [],
    }
    assert {"reason_code": "target_not_visible", "field": "sentence"} in (
        server._candidate_validation_errors(
            accent_spec,
            accentless_row,
            enabled_tenses=["imperativo"],
        )
    )


def test_duplicate_phrase_occurrence_is_ambiguous_but_repeated_token_phrase_is_one_span():
    curriculum = server._load_review_b1_curriculum()
    spec, skip = server._compile_exercise_spec(
        "tutto sommato",
        {
            "canonical_key": "tutto sommato",
            "priority": "B1_CORE",
            "b1_category": "opinions_and_preferences",
        },
        curriculum,
        ["B1_CORE"],
        None,
    )
    assert skip is None
    duplicate_row = {
        "word": "tutto sommato",
        "scenario_id": "opinions_and_preferences",
        "scenario_label": "Choose a travel plan",
        "communicative_function": "opinion",
        "tense": "futuro semplice",
        "sentence": "Tutto sommato prenderò tutto sommato il treno.",
        "translation": "All things considered, I will take the train.",
        "conjugated_verb": "prenderò",
        "infinitive": "prendere",
        "subject": "io",
        "prepositions": [],
    }
    assert {
        "reason_code": "target_visibility_ambiguous",
        "field": "sentence",
    } in server._candidate_validation_errors(
        spec,
        duplicate_row,
        enabled_tenses=["futuro semplice"],
    )

    assert server._target_phrase_spans(
        "così così",
        "Oggi va così così al corso.",
    ) == [(2, 4)]


def test_phrase_and_clean_verb_length_bounds_are_separate():
    curriculum = server._load_review_b1_curriculum()
    phrase_spec, phrase_skip = server._compile_exercise_spec(
        "tutto sommato",
        {
            "canonical_key": "tutto sommato",
            "priority": "B1_CORE",
            "b1_category": "opinions_and_preferences",
        },
        curriculum,
        ["B1_CORE"],
        None,
    )
    assert phrase_skip is None
    phrase_row = {
        "word": "tutto sommato",
        "scenario_id": "opinions_and_preferences",
        "scenario_label": "Choose a travel plan",
        "communicative_function": "opinion",
        "tense": "futuro semplice",
        "sentence": "Tutto sommato prenderò il treno domani con Marco oggi.",
        "translation": "All things considered, I will take the train tomorrow with Marco today.",
        "conjugated_verb": "prenderò",
        "infinitive": "prendere",
        "subject": "io",
        "prepositions": [],
    }
    assert server._recognition_sentence_word_count(phrase_row["sentence"]) == 9
    assert server._candidate_validation_errors(
        phrase_spec,
        phrase_row,
        enabled_tenses=["futuro semplice"],
    ) == []

    long_phrase_row = {**phrase_row, "sentence": phrase_row["sentence"] + " presto."}
    assert {"reason_code": "sentence_length", "field": "sentence"} in (
        server._candidate_validation_errors(
            phrase_spec,
            long_phrase_row,
            enabled_tenses=["futuro semplice"],
        )
    )

    verb_spec, verb_skip = server._compile_exercise_spec(
        "evitare",
        {
            "canonical_key": "evitare",
            "priority": "B1_CORE",
            "b1_category": "food_and_restaurants",
            "verb_analysis": {"is_verb": True, "infinitive": "evitare"},
        },
        curriculum,
        ["B1_CORE"],
        None,
    )
    assert verb_skip is None
    verb_row = {
        "word": "evitare",
        "scenario_id": "food_and_restaurants",
        "scenario_label": "Order at a restaurant",
        "communicative_function": "preference",
        "tense": "futuro semplice",
        "sentence": "Eviterò il pesce al ristorante domani con Marco.",
        "translation": "I will avoid fish at the restaurant tomorrow with Marco.",
        "conjugated_verb": "eviterò",
        "infinitive": "evitare",
        "subject": "io",
        "prepositions": [],
    }
    assert server._recognition_sentence_word_count(verb_row["sentence"]) == 8
    assert server._candidate_validation_errors(
        verb_spec,
        verb_row,
        enabled_tenses=["futuro semplice"],
    ) == []

    long_verb_row = {**verb_row, "sentence": verb_row["sentence"] + " oggi."}
    assert {"reason_code": "sentence_length", "field": "sentence"} in (
        server._candidate_validation_errors(
            verb_spec,
            long_verb_row,
            enabled_tenses=["futuro semplice"],
        )
    )


def test_word_order_tolerates_compound_supporting_verb_tense_mislabel():
    """Contract: 'Ho mangiato pasta al ristorante ieri.' is a valid word_order
    exercise for 'pasta' even though the supporting verb is labeled presente but is
    passato prossimo. Recognition keeps the word; it does not drop on tense label."""
    curriculum = server._load_review_b1_curriculum()
    entry = {
        "canonical_key": "pasta",
        "priority": "B1_CORE",
        "b1_category": "food_and_restaurants",
    }
    spec, skip = server._compile_exercise_spec(
        "pasta",
        entry,
        curriculum,
        ["B1_CORE"],
        None,
    )
    assert skip is None
    row = {
        "word": "pasta",
        "scenario_id": "food_and_restaurants",
        "scenario_label": "Order a simple meal",
        "communicative_function": "description",
        "tense": "presente",
        "sentence": "Ho mangiato pasta al ristorante ieri.",
        "translation": "I ate pasta at the restaurant yesterday.",
        "conjugated_verb": "ho mangiato",
        "infinitive": "mangiare",
        "subject": "io",
        "prepositions": [],
    }
    errors = server._candidate_validation_errors(
        spec,
        row,
        enabled_tenses=["presente", "passato prossimo"],
    )
    assert not any(e["reason_code"] == "tense_guard" for e in errors), errors


def test_candidate_validation_allows_present_vo_forms_that_are_not_target_imperfetto():
    curriculum = server._load_review_b1_curriculum()
    entry = {
        "canonical_key": "bilocale",
        "priority": "B1_CORE",
        "b1_category": "daily_routine",
    }
    spec, skip = server._compile_exercise_spec(
        "bilocale",
        entry,
        curriculum,
        ["B1_CORE"],
        None,
    )
    assert skip is None
    row = {
        "word": "bilocale",
        "scenario_id": "daily_routine",
        "scenario_label": "Describe your typical day",
        "communicative_function": "description",
        "tense": "presente",
        "sentence": "Vivo in un bilocale oggi.",
        "translation": "I live in a two-room apartment today.",
        "conjugated_verb": "vivo",
        "infinitive": "vivere",
        "subject": "io",
        "prepositions": [],
    }
    errors = server._candidate_validation_errors(
        spec,
        row,
        enabled_tenses=["presente"],
    )
    assert {"reason_code": "tense_guard", "field": "conjugated_verb"} not in errors


def test_candidate_validation_allows_nonverb_ere_target_with_imperfetto_support():
    curriculum = server._load_review_b1_curriculum()
    entry = {
        "canonical_key": "mare",
        "priority": "B1_CORE",
        "b1_category": "travel_logistics",
    }
    spec, skip = server._compile_exercise_spec(
        "mare",
        entry,
        curriculum,
        ["B1_CORE"],
        None,
    )
    assert skip is None
    row = {
        "word": "mare",
        "scenario_id": "travel_logistics",
        "scenario_label": "Talk about a holiday",
        "communicative_function": "description",
        "tense": "imperfetto",
        "sentence": "Il mare era calmo ieri.",
        "translation": "The sea was calm yesterday.",
        "conjugated_verb": "era",
        "infinitive": "essere",
        "subject": "il mare",
        "prepositions": [],
    }
    errors = server._candidate_validation_errors(
        spec,
        row,
        enabled_tenses=["imperfetto"],
    )
    assert {"reason_code": "tense_guard", "field": "conjugated_verb"} not in errors


def test_candidate_validation_requires_non_empty_scenario_metadata():
    curriculum = server._load_review_b1_curriculum()
    entry = {
        "canonical_key": "ripetere",
        "priority": "B1_CORE",
        "b1_category": "travel_logistics",
        "verb_analysis": {"is_verb": True},
    }
    spec, skip = server._compile_exercise_spec(
        "ripetere",
        entry,
        curriculum,
        ["B1_CORE"],
        None,
    )
    assert skip is None
    row = {
        "word": "ripetere",
        "scenario_id": "",
        "scenario_label": "",
        "communicative_function": "",
        "tense": "presente",
        "sentence": "Ripeto l'indirizzo alla stazione oggi.",
        "translation": "I repeat the address at the station today.",
        "conjugated_verb": "ripeto",
        "infinitive": "ripetere",
        "subject": "io",
        "prepositions": [],
    }
    errors = server._candidate_validation_errors(
        spec,
        row,
        enabled_tenses=["presente"],
    )
    assert {"reason_code": "missing_scenario_metadata", "field": "scenario_id"} in errors
    assert {"reason_code": "missing_scenario_metadata", "field": "scenario_label"} in errors
    assert {
        "reason_code": "missing_scenario_metadata",
        "field": "communicative_function",
    } in errors


def test_candidate_validation_allows_generic_scenario_metadata_when_sentence_is_concrete():
    curriculum = server._load_review_b1_curriculum()
    entry = {
        "canonical_key": "borsa",
        "priority": "B1_CORE",
        "b1_category": "daily_life_shopping_services",
        "verb_analysis": {"is_verb": False},
    }
    spec, skip = server._compile_exercise_spec(
        "borsa",
        entry,
        curriculum,
        ["B1_CORE"],
        None,
    )
    assert skip is None
    row = {
        "word": "borsa",
        "scenario_id": "general_b1",
        "scenario_label": "uncategorized",
        "communicative_function": "describe a common item",
        "tense": "presente",
        "sentence": "Porto la borsa in centro.",
        "translation": "I carry the bag downtown.",
        "conjugated_verb": "porto",
        "infinitive": "portare",
        "subject": "io",
        "prepositions": [{"text": "in", "index": 3, "type": "simple"}],
    }
    errors = server._candidate_validation_errors(
        spec,
        row,
        enabled_tenses=["presente"],
    )
    assert {"reason_code": "generic_scenario_metadata", "field": "scenario_label"} not in errors
    row["scenario_label"] = "work_and_study"
    errors = server._candidate_validation_errors(
        spec,
        row,
        enabled_tenses=["presente"],
    )
    assert {"reason_code": "generic_scenario_metadata", "field": "scenario_label"} not in errors
    row["scenario_label"] = "Travel Logistics"
    errors = server._candidate_validation_errors(
        spec,
        row,
        enabled_tenses=["presente"],
    )
    assert {"reason_code": "generic_scenario_metadata", "field": "scenario_label"} not in errors
    row["scenario_label"] = "after_school_routine"
    errors = server._candidate_validation_errors(
        spec,
        row,
        enabled_tenses=["presente"],
    )
    assert {"reason_code": "generic_scenario_metadata", "field": "scenario_label"} not in errors


def test_scenario_content_guard_allows_common_concrete_b1_exam_objects():
    for sentence in [
        "La valigia è pesante.",
        "L'attrezzatura è pronta.",
    ]:
        assert server._scenario_content_guard_rejection_reason(
            {
                "sentence": sentence,
                "tense": "presente",
                "conjugated_verb": "è",
                "communicative_function": "description",
            }
        ) is None


def test_scenario_content_guard_rejects_bad_mestiere_location_frame():
    assert (
        server._scenario_content_guard_rejection_reason(
            {
                "sentence": "Sarò nel mio mestiere come insegnante.",
                "tense": "futuro semplice",
                "conjugated_verb": "sarò",
                "communicative_function": "description",
            }
        )
        == "bad mestiere location frame"
    )


@pytest.mark.parametrize(
    ("canonical_key", "entry_extra"),
    [
        ("anzi", {}),
        ("stretta", {}),
        ("attrezzatura", {}),
        ("cartina", {}),
        ("è stata sistemata", {}),
        ("ce l'ho", {}),
        ("in fondo ognuno di noi", {}),
        ("tutto sommato", {}),
        ("mi pare", {}),
        ("i vostri comodi", {}),
        ("anello", {}),
        ("fammi vedere", {"verb_analysis": {"is_verb": True, "infinitive": "fare"}}),
        ("è tutto a posto", {}),
        ("sporco", {}),
        ("verso", {}),
        ("spartire", {"verb_analysis": {"is_verb": True, "infinitive": "spartire"}}),
        ("chiacchiere", {}),
        ("si parte", {}),
        ("guadagnare", {"verb_analysis": {"is_verb": True, "infinitive": "guadagnare"}}),
        ("valigia", {}),
        ("consigli", {}),
        ("ringraziare", {"verb_analysis": {"is_verb": True, "infinitive": "ringraziare"}}),
        ("mestiere", {}),
        ("al posto tuo", {}),
    ],
)
def test_review_fallbacks_validate_for_live_due_regressions(canonical_key, entry_extra):
    curriculum = server._load_review_b1_curriculum()
    entry = {
        "canonical_key": canonical_key,
        "priority": "B1_CORE",
        "b1_category": "daily_routine",
        **entry_extra,
    }
    spec, skip = server._compile_exercise_spec(
        canonical_key,
        entry,
        curriculum,
        ["B1_CORE"],
        None,
    )
    assert skip is None
    enabled_tenses = [
        "futuro semplice",
        "condizionale presente",
        "trapassato prossimo",
        "imperativo",
        "congiuntivo presente",
        "congiuntivo imperfetto",
    ]
    row = server._fallback_review_sentence(
        spec.as_llm_item(),
        enabled_tenses=enabled_tenses,
    )
    assert row is not None
    ex, errors = server._validate_candidate(
        spec,
        row,
        requested_keys={canonical_key},
        enabled_tenses=enabled_tenses,
        rng=_rng(),
    )
    assert errors == []
    assert ex is not None


def test_candidate_validation_rejects_support_verb_for_clean_target_verb():
    curriculum = server._load_review_b1_curriculum()
    entry = {
        "canonical_key": "strillare",
        "priority": "B1_CORE",
        "b1_category": "problems_and_solutions",
        "verb_analysis": {
            "is_verb": True,
            "infinitive": "strillare",
            "past_participle": "strillato",
        },
    }
    spec, skip = server._compile_exercise_spec(
        "strillare",
        entry,
        curriculum,
        ["B1_CORE"],
        None,
    )
    assert skip is None
    row = {
        "word": "strillare",
        "scenario_id": "problems_and_solutions",
        "scenario_label": "Report a noisy problem",
        "communicative_function": "complaint",
        "tense": "passato prossimo",
        "sentence": "La bambina ha iniziato a strillare.",
        "translation": "The girl started to scream.",
        "conjugated_verb": "ha iniziato a strillare",
        "infinitive": "strillare",
        "subject": "lei",
        "prepositions": [],
    }
    errors = server._candidate_validation_errors(
        spec,
        row,
        enabled_tenses=["passato prossimo"],
    )
    assert [error["reason_code"] for error in errors] == [
        "conjugated_verb_contains_infinitive"
    ]
    assert {
        "reason_code": "conjugated_verb_contains_infinitive",
        "field": "conjugated_verb",
    } in errors
    row["infinitive"] = ""
    errors = server._candidate_validation_errors(
        spec,
        row,
        enabled_tenses=["passato prossimo"],
    )
    assert {"reason_code": "missing_infinitive", "field": "infinitive"} in errors


def test_preposition_slot_targets_are_spread_across_review_batch():
    curriculum = server._load_review_b1_curriculum()
    specs = []
    for idx in range(8):
        word = f"borsa{idx}"
        spec, skip = server._compile_exercise_spec(
            word,
            {
                "canonical_key": word,
                "priority": "B1_CORE",
                "b1_category": "shopping",
            },
            curriculum,
            ["B1_CORE"],
            None,
        )
        assert skip is None
        specs.append(spec)

    server._assign_preposition_slot_targets(specs, target_count=8)

    # ~half of items are steered to a governed-preposition ? (fraction 2).
    marked = [spec for spec in specs if spec.slot_requirements.get("prefer_preposition_slot")]
    assert len(marked) == 4
    assert all(
        "?" in spec.as_llm_item()["slot_requirements"]["preposition_slot_instruction"]
        for spec in marked
    )


def test_governed_preposition_verb_target_always_steered():
    """A reviewed verb that governs a preposition is always marked, with its
    specific governed preposition passed to the generator."""
    curriculum = server._load_review_b1_curriculum()
    spec, skip = server._compile_exercise_spec(
        "pensare",
        {"canonical_key": "pensare", "priority": "B1_CORE", "b1_category": "daily_routine",
         "verb_analysis": {"is_verb": True, "infinitive": "pensare"}},
        curriculum, ["B1_CORE"], None,
    )
    assert skip is None
    server._assign_preposition_slot_targets([spec], target_count=1)
    assert spec.slot_requirements.get("prefer_preposition_slot") is True
    assert spec.slot_requirements.get("governed_prepositions") == ["a"]


def test_conjugation_blank_targets_only_when_tenses_selected():
    """Supporting-verb conjugation blanks are assigned to word_order items only when
    at least one tense is selected (never conjugate into a non-selected tense)."""
    curriculum = server._load_review_b1_curriculum()
    specs = []
    for idx in range(6):
        word = f"sedia{idx}"
        spec, skip = server._compile_exercise_spec(
            word,
            {"canonical_key": word, "priority": "B1_CORE", "b1_category": "shopping"},
            curriculum, ["B1_CORE"], None,
        )
        assert skip is None and spec.exercise_kind == server.EXERCISE_KIND_WORD_ORDER
        specs.append(spec)

    # No tenses selected → no conjugation blanks (don't ask to conjugate).
    server._assign_conjugation_blank_targets(specs, 6, [])
    assert not any(s.slot_requirements.get("prefer_conjugation_blank") for s in specs)

    # Tenses selected → a spread-out subset gets a conjugation blank.
    server._assign_conjugation_blank_targets(specs, 6, ["presente", "imperfetto"])
    marked = [s for s in specs if s.slot_requirements.get("prefer_conjugation_blank")]
    assert len(marked) == 3


def test_candidate_validation_treats_preposition_blank_as_best_effort():
    curriculum = server._load_review_b1_curriculum()
    spec, skip = server._compile_exercise_spec(
        "borsa",
        {
            "canonical_key": "borsa",
            "priority": "B1_CORE",
            "b1_category": "shopping",
        },
        curriculum,
        ["B1_CORE"],
        None,
    )
    assert skip is None
    spec.slot_requirements["prefer_preposition_slot"] = True
    base_row = {
        "word": "borsa",
        "scenario_id": "shopping",
        "scenario_label": "Buy an item in a shop",
        "communicative_function": "description",
        "tense": "presente",
        "translation": "I carry a red bag today.",
        "conjugated_verb": "porto",
        "infinitive": "portare",
        "subject": "io",
        "prepositions": [],
    }

    missing_prep = {
        **base_row,
        "sentence": "Porto una borsa rossa oggi.",
    }
    ex, errors = server._validate_candidate(
        spec,
        missing_prep,
        requested_keys={"borsa"},
        enabled_tenses=["presente"],
        rng=_rng(),
    )
    assert errors == []
    assert ex is not None
    assert ex["preps"] == {}

    # A verb-governed preposition (pensare→a) DOES produce the best-effort slot.
    with_prep = {
        **base_row,
        "sentence": "Penso alla borsa rossa oggi.",
        "conjugated_verb": "penso",
        "infinitive": "pensare",
    }
    ex, errors = server._validate_candidate(
        spec,
        with_prep,
        requested_keys={"borsa"},
        enabled_tenses=["presente"],
        rng=_rng(),
    )
    assert errors == []
    assert ex is not None
    assert ex["preps"]["0"]["correct"] == "alla"


def test_short_candidate_repair_avoids_questions_and_duplicate_filler():
    question = {
        "word": "casa",
        "sentence": "Vado a casa.",
        "translation": "Do I go home?",
    }
    with_today = {
        "word": "casa",
        "sentence": "Vado a casa OGGI.",
        "translation": "I go home today.",
    }
    yesterday = {
        "word": "pasta",
        "tense": "passato prossimo",
        "sentence": "Ho mangiato pasta ieri.",
        "translation": "I ate pasta yesterday.",
    }
    tomorrow = {
        "word": "roma",
        "tense": "presente",
        "sentence": "Domani vado a Roma.",
        "translation": "Tomorrow I go to Rome.",
    }
    now = {
        "word": "borsa",
        "tense": "presente",
        "sentence": "Porto la borsa ora.",
        "translation": "I carry the bag now.",
    }
    translation_today = {
        "word": "borsa",
        "tense": "presente",
        "sentence": "Porto una borsa grande.",
        "translation": "I carry a large bag today.",
    }
    translation_now = {
        "word": "borsa",
        "tense": "presente",
        "sentence": "Porto una borsa grande.",
        "translation": "I carry a large bag now.",
    }

    assert server._repair_short_candidate_row(question) == question
    assert server._repair_short_candidate_row(with_today) == with_today
    assert server._repair_short_candidate_row(yesterday) == yesterday
    assert server._repair_short_candidate_row(tomorrow) == tomorrow
    assert server._repair_short_candidate_row(now) == now
    assert server._repair_short_candidate_row(translation_today) == translation_today
    assert server._repair_short_candidate_row(translation_now) == translation_now

    declarative = {
        "word": "borsa",
        "tense": "presente",
        "sentence": "Porto una borsa rossa.",
        "translation": "I carry a red bag.",
    }
    repaired = server._repair_short_candidate_row(declarative)
    assert repaired["sentence"] == "Porto una borsa rossa oggi."
    assert repaired["translation"] == "I carry a red bag today."


def test_build_review_word_entry_keeps_enabled_b1_plus_items():
    curriculum = server._load_review_b1_curriculum()
    entry = {
        "canonical_key": "avanzati",
        "priority": "B1_PLUS",
        "b1_category": "work_and_study",
        "b1_priority_reason": "useful but not as essential for B1 exam tasks",
    }
    item = _build_review_word_entry(
        "avanzati",
        entry,
        curriculum,
        ["presente", "passato prossimo"],
        "presente",
    )
    assert item is not None
    assert item["b1_priority"] == "B1_PLUS"


def test_build_review_word_entry_skips_known_malformed_items():
    curriculum = server._load_review_b1_curriculum()
    entry = {
        "canonical_key": "assagio",
        "priority": "B1_CORE",
        "b1_category": "food_and_restaurants",
        "b1_priority_reason": "common snack vocabulary",
    }
    item = _build_review_word_entry(
        "marenda",
        entry,
        curriculum,
        ["presente", "passato prossimo"],
        "presente",
    )
    assert item is None
    item = _build_review_word_entry(
        "pacca affetuosa",
        {
            **entry,
            "canonical_key": "pacca affetuosa",
            "b1_priority_reason": "Calibration prior: not a useful reusable B1 production unit.",
        },
        curriculum,
        ["presente", "passato prossimo"],
        "presente",
    )
    assert item is None
    item = _build_review_word_entry(
        "per sè",
        {
            **entry,
            "canonical_key": "per sè",
            "b1_priority_reason": "common phrase but wrong accent",
        },
        curriculum,
        ["presente", "passato prossimo"],
        "presente",
    )
    assert item is None


def test_review_exercises_route_sends_b1_context(monkeypatch, tmp_path):
    srs_path = tmp_path / "srs_vocab.json"
    srs_path.write_text(
        json.dumps(
            {
                "ripetere": {
                    "canonical_key": "ripetere",
                    "priority": "B1_CORE",
                    "b1_category": "travel_logistics",
                    "b1_difficulty_tag": "B1_CORE",
                    "verb_analysis": {"is_verb": True},
                }
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(server, "SRS_VOCAB_FILE", str(srs_path))
    monkeypatch.setattr(server, "MISTAKES_FILE", str(tmp_path / "mistakes.jsonl"))

    captured = {"calls": []}

    class FakeCompletions:
        def create(self, **kwargs):
            captured["calls"].append(kwargs)
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content=json.dumps(
                                {
                                    "sentences": [
                                        {
                                            "word": "ripetere",
                                            "scenario_id": "travel_logistics",
                                            "scenario_label": (
                                                "Ask how to get to a destination"
                                            ),
                                            "communicative_function": "request",
                                            "tense": "imperativo",
                                            "sentence": (
                                                "Ripeta l'indirizzo, per favore adesso."
                                            ),
                                            "translation": (
                                                "Please repeat the address."
                                            ),
                                            "conjugated_verb": "ripeta",
                                            "infinitive": "ripetere",
                                            "subject": "Lei",
                                            "prepositions": [],
                                        }
                                    ]
                                }
                            )
                        )
                    )
                ]
            )

    monkeypatch.setattr(
        server,
        "_get_groq_client",
        lambda: SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions())),
    )

    resp = server.app.test_client().post(
        "/review/exercises",
        json={"canonical_keys": ["ripetere"], "tenses": ["imperativo"]},
        headers=AUTH_HEADERS,
    )
    assert resp.status_code == 200
    body = resp.get_json()
    assert len(body["exercises"]) == 1
    assert body["exercises"][0]["scenario_id"] == "travel_logistics"

    first_call = captured["calls"][0]
    user_payload = json.loads(first_call["messages"][1]["content"])
    item = user_payload["items"][0]
    assert item["b1_category"] == "travel_logistics"
    assert item["scenario_hints"]
    assert item["communicative_function_hints"]
    assert item["register_notes"]
    assert item["scenario_first_instruction"]
    assert item["max_words"] == 8
    assert "conversational" in item["style"]
    assert any("5-8 words" in step for step in user_payload["generation_order"])
    assert item["required_tense"] == "imperativo"
    assert item["tense_enforced"] is True
    assert user_payload["enabled_tenses"] == ["imperativo"]
    assert "required_tense" in first_call["messages"][0]["content"]
    assert "Never exceed 8 words" in first_call["messages"][0]["content"]


def test_review_exercises_route_assigns_required_tense_quota_to_clean_verbs(
    monkeypatch,
    tmp_path,
):
    srs_path = tmp_path / "srs_vocab.json"
    srs_path.write_text(
        json.dumps(
            {
                "ripetere": {
                    "canonical_key": "ripetere",
                    "priority": "B1_CORE",
                    "b1_category": "travel_logistics",
                    "verb_analysis": {"is_verb": True},
                },
                "pagare": {
                    "canonical_key": "pagare",
                    "priority": "B1_CORE",
                    "b1_category": "food_and_restaurants",
                    "verb_analysis": {"is_verb": True},
                },
                "comprare": {
                    "canonical_key": "comprare",
                    "priority": "B1_CORE",
                    "b1_category": "shopping",
                    "verb_analysis": {"is_verb": True},
                },
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(server, "SRS_VOCAB_FILE", str(srs_path))
    monkeypatch.setattr(server, "MISTAKES_FILE", str(tmp_path / "mistakes.jsonl"))

    captured = {"calls": []}

    class FakeCompletions:
        def create(self, **kwargs):
            captured["calls"].append(kwargs)
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(content=json.dumps({"sentences": []}))
                    )
                ]
            )

    monkeypatch.setattr(
        server,
        "_get_groq_client",
        lambda: SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions())),
    )

    resp = server.app.test_client().post(
        "/review/exercises",
        json={
            "canonical_keys": ["ripetere", "pagare", "comprare"],
            "tenses": ["presente", "imperfetto"],
        },
        headers=AUTH_HEADERS,
    )
    assert resp.status_code == 200
    seen = {}
    enabled_sets = {}
    for kwargs in captured["calls"]:
        user_payload = json.loads(kwargs["messages"][1]["content"])
        item = user_payload["items"][0]
        seen.setdefault(item["word"], item["required_tense"])
        enabled_sets.setdefault(item["word"], tuple(user_payload["enabled_tenses"]))
    assert seen == {
        "ripetere": "presente",
        "pagare": "imperfetto",
        "comprare": "presente",
    }
    assert set(enabled_sets.values()) == {("presente", "imperfetto")}


def _install_srs(monkeypatch, tmp_path, entries):
    srs_path = tmp_path / "srs_vocab.json"
    srs_path.write_text(json.dumps(entries), encoding="utf-8")
    monkeypatch.setattr(server, "SRS_VOCAB_FILE", str(srs_path))
    monkeypatch.setattr(server, "MISTAKES_FILE", str(tmp_path / "mistakes.jsonl"))


def _mock_review_llm(monkeypatch, rows_by_word, captured=None):
    captured = captured if captured is not None else {"calls": []}

    class FakeCompletions:
        def create(self, **kwargs):
            captured["calls"].append(kwargs)
            payload = json.loads(kwargs["messages"][1]["content"])
            item = payload["items"][0]
            row = rows_by_word.get(item["word"])
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content=json.dumps({"sentences": [row] if row else []})
                        )
                    )
                ]
            )

    monkeypatch.setattr(
        server,
        "_get_groq_client",
        lambda: SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions())),
    )
    return captured


def test_review_exercises_route_respects_b1_priority_settings_and_reports_skips(
    monkeypatch,
    tmp_path,
):
    _install_srs(
        monkeypatch,
        tmp_path,
        {
            "ripetere": {
                "canonical_key": "ripetere",
                "priority": "B1_CORE",
                "b1_category": "travel_logistics",
                "verb_analysis": {"is_verb": True},
            },
            "avanzati": {
                "canonical_key": "avanzati",
                "priority": "B1_PLUS",
                "b1_category": "work_and_study",
            },
            "oscuro": {
                "canonical_key": "oscuro",
                "priority": "B1_NA",
                "b1_category": "work_and_study",
            },
        },
    )
    _mock_review_llm(
        monkeypatch,
        {
            "ripetere": {
                "word": "ripetere",
                "scenario_id": "travel_logistics",
                "scenario_label": "Ask how to get to a destination",
                "communicative_function": "request",
                "tense": "presente",
                "sentence": "Ripeto l'indirizzo alla stazione domani.",
                "translation": "I repeat the address at the station.",
                "conjugated_verb": "ripeto",
                "infinitive": "ripetere",
                "subject": "io",
                "prepositions": [],
            }
        },
    )

    resp = server.app.test_client().post(
        "/review/exercises",
        json={
            "canonical_keys": ["ripetere", "avanzati", "oscuro"],
            "tenses": ["presente"],
            "b1_priorities": ["B1_CORE"],
        },
        headers=AUTH_HEADERS,
    )
    body = resp.get_json()
    assert resp.status_code == 200
    assert body["requested_count"] == 3
    assert body["eligible_count"] == 1
    assert body["generated_count"] == 1
    assert [s["reason_code"] for s in body["skipped"]] == [
        "b1_priority_disabled",
        "b1_priority_disabled",
    ]


def test_review_exercises_route_honors_explicit_empty_b1_priorities(monkeypatch, tmp_path):
    _install_srs(
        monkeypatch,
        tmp_path,
        {
            "ripetere": {
                "canonical_key": "ripetere",
                "priority": "B1_CORE",
                "b1_category": "travel_logistics",
                "verb_analysis": {"is_verb": True},
            },
        },
    )

    resp = server.app.test_client().post(
        "/review/exercises",
        json={
            "canonical_keys": ["ripetere"],
            "tenses": ["presente"],
            "b1_priorities": [],
        },
        headers=AUTH_HEADERS,
    )
    body = resp.get_json()
    assert resp.status_code == 200
    assert body["eligible_count"] == 0
    assert body["generated_count"] == 0
    assert [s["reason_code"] for s in body["skipped"]] == ["b1_priority_disabled"]


def test_review_exercises_route_skips_obviously_malformed_keys_even_when_enabled(
    monkeypatch,
    tmp_path,
):
    _install_srs(
        monkeypatch,
        tmp_path,
        {
            "orgogleoso": {
                "canonical_key": "orgogleoso",
                "priority": "B1_CORE",
                "b1_category": "family_and_relationships",
                "b1_priority_reason": "Useful if corrected to orgoglioso.",
            },
            "xerrore": {
                "canonical_key": "xerrore",
                "priority": "B1_PLUS",
                "b1_category": "problems_and_solutions",
                "b1_priority_reason": "Appears misspelled; skip until corrected.",
            },
        },
    )

    class NoLlmCalls:
        def create(self, **_kwargs):
            raise AssertionError("malformed review keys should skip before LLM calls")

    monkeypatch.setattr(
        server,
        "_get_groq_client",
        lambda: SimpleNamespace(chat=SimpleNamespace(completions=NoLlmCalls())),
    )

    resp = server.app.test_client().post(
        "/review/exercises",
        json={
            "canonical_keys": ["orgogleoso", "xerrore"],
            "tenses": ["presente"],
            "b1_priorities": ["B1_CORE", "B1_PLUS", "B1_NA"],
        },
        headers=AUTH_HEADERS,
    )
    body = resp.get_json()
    assert resp.status_code == 200
    assert body["eligible_count"] == 0
    assert body["generated_count"] == 0
    assert [s["reason_code"] for s in body["skipped"]] == [
        "malformed_key",
        "malformed_key",
    ]
    assert {s["field"] for s in body["skipped"]} == {"canonical_key"}


def test_review_exercises_route_keeps_enabled_low_value_b1_plus(monkeypatch, tmp_path):
    _install_srs(
        monkeypatch,
        tmp_path,
        {
            "avanzati": {
                "canonical_key": "avanzati",
                "priority": "B1_PLUS",
                "b1_category": "work_and_study",
                "b1_priority_reason": "useful but not as essential for B1 exam tasks",
            },
        },
    )
    _mock_review_llm(
        monkeypatch,
        {
            "avanzati": {
                "word": "avanzati",
                "scenario_id": "work_and_study",
                "scenario_label": "Discuss study difficulties",
                "communicative_function": "description",
                "tense": "presente",
                "sentence": "I corsi avanzati iniziano domani.",
                "translation": "The advanced courses start tomorrow.",
                "conjugated_verb": "iniziano",
                "infinitive": "iniziare",
                "subject": "i corsi",
                "prepositions": [],
            }
        },
    )

    resp = server.app.test_client().post(
        "/review/exercises",
        json={
            "canonical_keys": ["avanzati"],
            "tenses": ["presente"],
            "b1_priorities": ["B1_PLUS"],
        },
        headers=AUTH_HEADERS,
    )
    body = resp.get_json()
    assert body["generated_count"] == 1
    assert body["skipped"] == []


def test_review_exercises_route_trusts_uncategorized_enabled_words(monkeypatch, tmp_path):
    _install_srs(
        monkeypatch,
        tmp_path,
        {
            "sinonimo": {
                "canonical_key": "sinonimo",
                "priority": "B1_NA",
                "b1_category": "uncategorized",
            },
        },
    )
    _mock_review_llm(
        monkeypatch,
        {
            "sinonimo": {
                "word": "sinonimo",
                "scenario_id": "general_b1",
                "scenario_label": "Ask about a word in class",
                "communicative_function": "question",
                "tense": "presente",
                "sentence": "Cerco un sinonimo nel testo.",
                "translation": "I am looking for a synonym in the text.",
                "conjugated_verb": "cerco",
                "infinitive": "cercare",
                "subject": "io",
                "prepositions": [],
            }
        },
    )

    resp = server.app.test_client().post(
        "/review/exercises",
        json={
            "canonical_keys": ["sinonimo"],
            "tenses": ["presente"],
            "b1_priorities": ["B1_NA"],
        },
        headers=AUTH_HEADERS,
    )
    body = resp.get_json()
    assert resp.status_code == 200
    assert body["eligible_count"] == 1
    assert body["generated_count"] == 1
    assert body["skipped"] == []


def test_review_exercises_route_keeps_good_sentence_with_scenario_metadata_drift(
    monkeypatch,
    tmp_path,
):
    _install_srs(
        monkeypatch,
        tmp_path,
        {
            "ampio": {
                "canonical_key": "ampio",
                "priority": "B1_CORE",
                "b1_category": "daily_routine",
            },
        },
    )
    _mock_review_llm(
        monkeypatch,
        {
            "ampio": {
                "word": "ampio",
                "scenario_id": "travel_logistics",
                "scenario_label": "Describe a hotel room",
                "communicative_function": "description",
                "tense": "presente",
                "sentence": "L'appartamento ampio costa poco oggi.",
                "translation": "The spacious apartment costs little today.",
                "conjugated_verb": "costa",
                "infinitive": "costare",
                "subject": "l'appartamento",
                "prepositions": [],
            }
        },
    )

    resp = server.app.test_client().post(
        "/review/exercises",
        json={
            "canonical_keys": ["ampio"],
            "tenses": ["presente"],
            "b1_priorities": ["B1_CORE"],
        },
        headers=AUTH_HEADERS,
    )
    body = resp.get_json()
    assert resp.status_code == 200
    assert body["generated_count"] == 1
    assert body["skipped"] == []
    assert body["exercises"][0]["scenario_id"] == "travel_logistics"


def test_review_exercises_route_uses_backup_keys_until_target_count(
    monkeypatch,
    tmp_path,
):
    _install_srs(
        monkeypatch,
        tmp_path,
        {
            "tavolo": {
                "canonical_key": "tavolo",
                "priority": "B1_CORE",
                "b1_category": "food_and_restaurants",
            },
            "cartina": {
                "canonical_key": "cartina",
                "priority": "B1_CORE",
                "b1_category": "travel_logistics",
            },
            "ricevuta": {
                "canonical_key": "ricevuta",
                "priority": "B1_CORE",
                "b1_category": "shopping",
            },
        },
    )
    _mock_review_llm(
        monkeypatch,
        {
            "tavolo": {
                "word": "tavolo",
                "scenario_id": "food_and_restaurants",
                "scenario_label": "Order a meal at a restaurant",
                "communicative_function": "request",
                "tense": "presente",
                "sentence": "Tavolo.",
                "translation": "Table.",
                "conjugated_verb": "",
                "infinitive": "",
                "subject": "",
                "prepositions": [],
            },
            "cartina": {
                "word": "cartina",
                "scenario_id": "travel_logistics",
                "scenario_label": "Ask how to get to a destination",
                "communicative_function": "question",
                "tense": "presente",
                "sentence": "Uso la cartina alla stazione.",
                "translation": "I use the map at the station.",
                "conjugated_verb": "uso",
                "infinitive": "usare",
                "subject": "io",
                "prepositions": [],
            },
            "ricevuta": {
                "word": "ricevuta",
                "scenario_id": "shopping",
                "scenario_label": "Return a defective item",
                "communicative_function": "request",
                "tense": "presente",
                "sentence": "Tengo la ricevuta nel portafoglio.",
                "translation": "I keep the receipt in the wallet.",
                "conjugated_verb": "tengo",
                "infinitive": "tenere",
                "subject": "io",
                "prepositions": [],
            },
        },
    )

    resp = server.app.test_client().post(
        "/review/exercises",
        json={
            "canonical_keys": ["tavolo", "cartina", "ricevuta"],
            "target_count": 2,
            "tenses": ["presente"],
            "b1_priorities": ["B1_CORE"],
        },
        headers=AUTH_HEADERS,
    )
    body = resp.get_json()
    assert resp.status_code == 200
    assert body["target_count"] == 2
    assert body["generated_count"] == 2
    assert [ex["word"] for ex in body["exercises"]] == ["cartina", "ricevuta"]
    assert body["skipped"][0]["canonical_key"] == "tavolo"
    assert body["skipped"][0]["reason_code"] == "sentence_length"


def test_review_exercises_route_reports_target_count_clamp(monkeypatch, tmp_path):
    _install_srs(
        monkeypatch,
        tmp_path,
        {
            "cartina": {
                "canonical_key": "cartina",
                "priority": "B1_CORE",
                "b1_category": "travel_logistics",
            },
        },
    )
    _mock_review_llm(
        monkeypatch,
        {
            "cartina": {
                "word": "cartina",
                "scenario_id": "travel_logistics",
                "scenario_label": "Ask how to get to a destination",
                "communicative_function": "question",
                "tense": "presente",
                "sentence": "Uso la cartina alla stazione.",
                "translation": "I use the map at the station.",
                "conjugated_verb": "uso",
                "infinitive": "usare",
                "subject": "io",
                "prepositions": [],
            },
        },
    )

    resp = server.app.test_client().post(
        "/review/exercises",
        json={
            "canonical_keys": ["cartina"],
            "target_count": 99,
            "tenses": ["presente"],
            "b1_priorities": ["B1_CORE"],
        },
        headers=AUTH_HEADERS,
    )
    body = resp.get_json()
    assert resp.status_code == 200
    assert body["requested_target_count"] == 99
    # Cap raised to REVIEW_EXERCISE_MAX_TARGET_COUNT (60) so the app-wide review
    # batch size (max 60) is honored end-to-end.
    assert body["target_count"] == 60
    assert body["target_count_clamped"] is True
    assert body["target_count_invalid"] is False


def test_normalize_b1_priorities_semantics():
    """None -> default; explicit empty/all-invalid -> [] (intentional disable-all,
    honored by test_review_exercises_route_honors_explicit_empty_b1_priorities)."""
    assert server._normalize_b1_priorities(None) == server.DEFAULT_ACTIVE_B1_PRIORITIES
    assert server._normalize_b1_priorities([]) == []
    assert server._normalize_b1_priorities(["nonsense"]) == []
    assert server._normalize_b1_priorities(["B1_CORE"]) == ["B1_CORE"]


def test_review_exercises_route_handles_invalid_target_count(monkeypatch, tmp_path):
    _install_srs(monkeypatch, tmp_path, {})

    for raw_target_count in (float("inf"), 20.5, "12", True):
        resp = server.app.test_client().post(
            "/review/exercises",
            json={
                "canonical_keys": ["missing"],
                "target_count": raw_target_count,
                "tenses": ["presente"],
                "b1_priorities": ["B1_CORE"],
            },
            headers=AUTH_HEADERS,
        )
        body = resp.get_json()
        assert resp.status_code == 200
        assert body["requested_target_count"] == 20
        assert body["target_count"] == 20
        assert body["target_count_clamped"] is True
        assert body["target_count_invalid"] is True
        assert body["generated_count"] == 0


def test_review_exercises_route_does_not_force_tense_on_fixed_phrase(monkeypatch, tmp_path):
    _install_srs(
        monkeypatch,
        tmp_path,
        {
            "si parte": {
                "canonical_key": "si parte",
                "priority": "B1_CORE",
                "b1_category": "travel_logistics",
                "verb_analysis": {"is_verb": True},
            },
        },
    )
    captured = _mock_review_llm(
        monkeypatch,
        {
            "si parte": {
                "word": "si parte",
                "scenario_id": "travel_logistics",
                "scenario_label": "Buy a train ticket at the station",
                "communicative_function": "description",
                "tense": "presente",
                "sentence": "Si parte dalla stazione domani.",
                "translation": "We leave from the station tomorrow.",
                "conjugated_verb": "parte",
                "infinitive": "partire",
                "subject": "si",
                "prepositions": [],
            }
        },
    )

    resp = server.app.test_client().post(
        "/review/exercises",
        json={
            "canonical_keys": ["si parte"],
            "tenses": ["presente", "futuro semplice"],
            "b1_priorities": ["B1_CORE"],
        },
        headers=AUTH_HEADERS,
    )
    body = resp.get_json()
    payload = json.loads(captured["calls"][0]["messages"][1]["content"])
    item = payload["items"][0]
    assert item["tense_enforced"] is False
    assert item["required_tense"] is None
    assert body["generated_count"] == 1
    assert body["skipped"] == []


def test_compound_tense_accepts_observed_irregular_participles():
    assert server._verb_form_matches_required_tense(
        "ho dipinto",
        "passato prossimo",
        target_entry={"verb_analysis": {"past_participle": "dipinto"}},
    )
    assert server._verb_form_matches_required_tense(
        "ho ripreso",
        "passato prossimo",
        target_entry={"verb_analysis": {"past_participle": "ripreso"}},
    )


def test_review_exercises_route_returns_skip_after_retry_failure(monkeypatch, tmp_path):
    _install_srs(
        monkeypatch,
        tmp_path,
        {
            "ripetere": {
                "canonical_key": "ripetere",
                "priority": "B1_CORE",
                "b1_category": "travel_logistics",
                "verb_analysis": {"is_verb": True},
            },
        },
    )
    _mock_review_llm(
        monkeypatch,
        {
            "ripetere": {
                "word": "ripetere",
                "scenario_id": "travel_logistics",
                "scenario_label": "Ask how to get to a destination",
                "communicative_function": "request",
                "tense": "presente",
                "sentence": "Ripeto.",
                "translation": "I repeat.",
                "conjugated_verb": "ripeto",
                "infinitive": "ripetere",
                "subject": "io",
                "prepositions": [],
            }
        },
    )

    resp = server.app.test_client().post(
        "/review/exercises",
        json={
            "canonical_keys": ["ripetere"],
            "tenses": ["presente"],
            "b1_priorities": ["B1_CORE"],
        },
        headers=AUTH_HEADERS,
    )
    body = resp.get_json()
    assert body["eligible_count"] == 1
    assert body["generated_count"] == 0
    assert body["skipped"][0]["stage"] == "validation"
    assert body["skipped"][0]["reason_code"] == "sentence_length"


def test_review_exercises_route_rejects_non_array_canonical_keys():
    resp = server.app.test_client().post(
        "/review/exercises",
        json={"canonical_keys": "ciao", "tenses": ["presente"]},
        headers=AUTH_HEADERS,
    )
    assert resp.status_code == 400
    assert "array" in resp.get_json()["error"]


def test_review_exercises_route_dedupes_requested_keys(monkeypatch, tmp_path):
    _install_srs(
        monkeypatch,
        tmp_path,
        {
            "ripetere": {
                "canonical_key": "ripetere",
                "priority": "B1_CORE",
                "b1_category": "travel_logistics",
                "verb_analysis": {"is_verb": True},
            },
        },
    )
    captured = _mock_review_llm(
        monkeypatch,
        {
            "ripetere": {
                "word": "ripetere",
                "scenario_id": "travel_logistics",
                "scenario_label": "Ask how to get to a destination",
                "communicative_function": "request",
                "tense": "presente",
                    "sentence": "Ripeto l'indirizzo alla stazione domani.",
                "translation": "I repeat the address at the station.",
                "conjugated_verb": "ripeto",
                "infinitive": "ripetere",
                "subject": "io",
                "prepositions": [],
            }
        },
    )

    resp = server.app.test_client().post(
        "/review/exercises",
        json={
            "canonical_keys": ["ripetere", "ripetere"],
            "tenses": ["presente"],
            "b1_priorities": ["B1_CORE"],
        },
        headers=AUTH_HEADERS,
    )
    body = resp.get_json()
    assert body["requested_count"] == 1
    assert body["generated_count"] == 1
    assert len(captured["calls"]) == 1


def test_review_exercises_route_uses_case_insensitive_store_key(monkeypatch, tmp_path):
    _install_srs(
        monkeypatch,
        tmp_path,
        {
            "RiPeTeRe": {
                "canonical_key": "RiPeTeRe",
                "priority": "B1_CORE",
                "b1_category": "travel_logistics",
                "verb_analysis": {"is_verb": True},
            },
        },
    )
    _mock_review_llm(
        monkeypatch,
        {
            "ripetere": {
                "word": "ripetere",
                "scenario_id": "travel_logistics",
                "scenario_label": "Ask how to get to a destination",
                "communicative_function": "request",
                "tense": "presente",
                "sentence": "Ripeto l'indirizzo alla stazione domani.",
                "translation": "I repeat the address at the station.",
                "conjugated_verb": "ripeto",
                "infinitive": "ripetere",
                "subject": "io",
                "prepositions": [],
            }
        },
    )

    resp = server.app.test_client().post(
        "/review/exercises",
        json={
            "canonical_keys": ["Ripetere"],
            "tenses": ["presente"],
            "b1_priorities": ["B1_CORE"],
        },
        headers=AUTH_HEADERS,
    )
    body = resp.get_json()
    assert body["generated_count"] == 1
    assert body["skipped"] == []
