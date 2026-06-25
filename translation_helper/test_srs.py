"""Unit tests for srs.py pure functions."""

import pytest
from srs import (
    AGAIN_EASE_PENALTY,
    DEFAULT_EASE,
    MIN_EASE,
    create_srs_entry,
    normalize_key,
    normalize_tags,
    track_analyze,
    update_on_lookup,
    update_on_review,
)

NOW = "2026-03-03T12:00:00+00:00"


# ─── normalize_key ───


def test_normalize_key_verb_with_infinitive():
    analysis = {"is_verb": True, "infinitive": "andare"}
    assert normalize_key("vado", analysis) == "andare"


def test_normalize_key_verb_case_insensitive():
    analysis = {"is_verb": True, "infinitive": "Andare"}
    assert normalize_key("Andare", analysis) == "andare"


def test_normalize_key_non_verb():
    analysis = {"is_verb": False}
    assert normalize_key("Buongiorno!", analysis) == "buongiorno"


def test_normalize_key_null_verb_analysis():
    assert normalize_key("ciao", None) == "ciao"


def test_normalize_key_empty_infinitive():
    analysis = {"is_verb": True, "infinitive": ""}
    assert normalize_key("qualcosa", analysis) == "qualcosa"


def test_normalize_key_reflexive_si_stripped():
    """Single-word reflexive verb: svegliarsi -> svegliare."""
    analysis = {"is_verb": True, "infinitive": "svegliarsi"}
    assert normalize_key("sveglio", analysis) == "svegliare"


def test_normalize_key_reflexive_si_phrase_keeps_original():
    """Multi-word reflexive phrase keeps original text."""
    analysis = {"is_verb": True, "infinitive": "svegliarsi"}
    assert normalize_key("mi sveglio", analysis) == "mi sveglio"


def test_normalize_key_andarsene_not_stripped():
    """Single-word pronominal -sene verb kept as-is."""
    analysis = {"is_verb": True, "infinitive": "andarsene"}
    assert normalize_key("andarsene", analysis) == "andarsene"


def test_normalize_key_andarsene_phrase_keeps_original():
    """Multi-word pronominal phrase keeps original text."""
    analysis = {"is_verb": True, "infinitive": "andarsene"}
    assert normalize_key("me ne vado", analysis) == "me ne vado"


def test_normalize_key_farcela_not_stripped():
    """Single-word pronominal -cela verb kept as-is."""
    analysis = {"is_verb": True, "infinitive": "farcela"}
    assert normalize_key("farcela", analysis) == "farcela"


def test_normalize_key_farcela_phrase_keeps_original():
    """Multi-word pronominal phrase keeps original text."""
    analysis = {"is_verb": True, "infinitive": "farcela"}
    assert normalize_key("ce la faccio", analysis) == "ce la faccio"


def test_normalize_key_multi_word_phrase_keeps_original():
    """Multi-word phrases use original text, not infinitive, to avoid collapsing
    semantically distinct phrases like 'ce la faccio' into 'fare'."""
    analysis = {"is_verb": True, "infinitive": "avere"}
    assert normalize_key("avere bisogno di", analysis) == "avere bisogno di"


def test_normalize_key_multi_word_phrase_fare():
    """'ce la faccio' should NOT collapse to 'fare'."""
    analysis = {"is_verb": True, "infinitive": "fare"}
    assert normalize_key("ce la faccio", analysis) == "ce la faccio"


def test_normalize_key_single_word_verb_still_uses_infinitive():
    """Single-word verbs still normalize to infinitive."""
    analysis = {"is_verb": True, "infinitive": "fare"}
    assert normalize_key("faccio", analysis) == "fare"


def test_normalize_key_unicode_nfc():
    # Pre-composed vs decomposed é
    composed = "perch\u00e9"  # é as single char
    decomposed = "perche\u0301"  # e + combining accent
    assert normalize_key(composed, None) == normalize_key(decomposed, None)


def test_normalize_key_strips_punctuation():
    assert normalize_key("...ciao!", None) == "ciao"


def test_normalize_tags_dedupes_and_normalizes_case():
    assert normalize_tags([" Travel ", "travel", "News Article"]) == [
        "travel",
        "news article",
    ]


# ─── create_srs_entry ───


def test_create_srs_entry_defaults():
    entry = create_srs_entry("andare", "vado", {"translation": "to go"}, NOW)
    assert entry["canonical_key"] == "andare"
    assert entry["original_texts"] == ["vado"]
    assert entry["translation"] == "to go"
    assert entry["interval_days"] == 1.0
    assert entry["ease_factor"] == DEFAULT_EASE
    assert entry["consecutive_correct"] == 0
    assert entry["lookup_count"] == 1
    assert entry["review_count"] == 0
    assert entry["last_review_at"] is None
    assert entry["next_review_at"] == NOW
    assert entry["notes"] == []


def test_create_srs_entry_stores_initial_user_note():
    entry = create_srs_entry(
        "andare",
        "vado",
        {"translation": "to go", "user_note": "train station context"},
        NOW,
    )
    assert entry["notes"] == [{"text": "train station context", "added_at": NOW}]


def test_create_srs_entry_stores_tags():
    entry = create_srs_entry(
        "andare",
        "vado",
        {"translation": "to go", "tags": ["Travel", "travel", " Train Station "]},
        NOW,
    )
    assert entry["tags"] == ["travel", "train station"]


# ─── update_on_lookup ───


def test_update_on_lookup_increments_count():
    entry = create_srs_entry("andare", "vado", {}, NOW)
    update_on_lookup(entry, "andare", {}, NOW)
    assert entry["lookup_count"] == 2


def test_update_on_lookup_reduces_ease():
    entry = create_srs_entry("andare", "vado", {}, NOW)
    original_ease = entry["ease_factor"]
    update_on_lookup(entry, "andare", {}, NOW)
    assert entry["ease_factor"] == pytest.approx(original_ease - 0.1)


def test_update_on_lookup_resets_interval():
    entry = create_srs_entry("andare", "vado", {}, NOW)
    entry["interval_days"] = 10.0
    update_on_lookup(entry, "andare", {}, NOW)
    assert entry["interval_days"] == 1.0


def test_update_on_lookup_resets_consecutive():
    entry = create_srs_entry("andare", "vado", {}, NOW)
    entry["consecutive_correct"] = 5
    update_on_lookup(entry, "andare", {}, NOW)
    assert entry["consecutive_correct"] == 0


def test_update_on_lookup_tracks_new_text():
    entry = create_srs_entry("andare", "vado", {}, NOW)
    update_on_lookup(entry, "Andare", {}, NOW)
    assert "Andare" in entry["original_texts"]
    assert "vado" in entry["original_texts"]


def test_update_on_lookup_no_duplicate_text():
    entry = create_srs_entry("andare", "vado", {}, NOW)
    update_on_lookup(entry, "vado", {}, NOW)
    assert entry["original_texts"].count("vado") == 1


def test_update_on_lookup_appends_user_note():
    entry = create_srs_entry("andare", "vado", {}, NOW)
    update_on_lookup(entry, "andare", {"user_note": "heard on the bus"}, NOW)
    assert entry["notes"] == [{"text": "heard on the bus", "added_at": NOW}]


def test_update_on_lookup_skips_duplicate_consecutive_note():
    entry = create_srs_entry(
        "andare",
        "vado",
        {"user_note": "heard on the bus"},
        NOW,
    )
    update_on_lookup(entry, "andare", {"user_note": "heard on the bus"}, NOW)
    assert len(entry["notes"]) == 1


def test_update_on_lookup_merges_tags():
    entry = create_srs_entry("andare", "vado", {"tags": ["travel"]}, NOW)
    update_on_lookup(entry, "andare", {"tags": ["commute", "travel"]}, NOW)
    assert entry["tags"] == ["travel", "commute"]


def test_update_on_lookup_ease_floor():
    entry = create_srs_entry("andare", "vado", {}, NOW)
    entry["ease_factor"] = MIN_EASE
    update_on_lookup(entry, "andare", {}, NOW)
    assert entry["ease_factor"] == MIN_EASE


# ─── track_analyze ───


def test_track_analyze_increments_count():
    entry = create_srs_entry("andare", "vado", {}, NOW)
    track_analyze(entry, "andare", {}, NOW)
    assert entry["lookup_count"] == 2


def test_track_analyze_does_not_change_ease():
    entry = create_srs_entry("andare", "vado", {}, NOW)
    original_ease = entry["ease_factor"]
    track_analyze(entry, "andare", {}, NOW)
    assert entry["ease_factor"] == original_ease


def test_track_analyze_does_not_reset_interval():
    entry = create_srs_entry("andare", "vado", {}, NOW)
    entry["interval_days"] = 10.0
    track_analyze(entry, "andare", {}, NOW)
    assert entry["interval_days"] == 10.0


def test_track_analyze_does_not_reset_consecutive():
    entry = create_srs_entry("andare", "vado", {}, NOW)
    entry["consecutive_correct"] = 5
    track_analyze(entry, "andare", {}, NOW)
    assert entry["consecutive_correct"] == 5


def test_track_analyze_tracks_new_text():
    entry = create_srs_entry("andare", "vado", {}, NOW)
    track_analyze(entry, "Andare", {}, NOW)
    assert "Andare" in entry["original_texts"]


def test_track_analyze_updates_translation():
    entry = create_srs_entry("andare", "vado", {"translation": "I go"}, NOW)
    track_analyze(entry, "andare", {"translation": "to go"}, NOW)
    assert entry["translation"] == "to go"


def test_track_analyze_merges_tags():
    entry = create_srs_entry("andare", "vado", {"tags": ["travel"]}, NOW)
    track_analyze(entry, "andare", {"tags": ["reading"]}, NOW)
    assert entry["tags"] == ["travel", "reading"]


# ─── update_on_review ───


def test_review_again_resets_interval():
    entry = create_srs_entry("andare", "vado", {}, NOW)
    entry["interval_days"] = 10.0
    entry["consecutive_correct"] = 3
    update_on_review(entry, "again", NOW)
    assert entry["interval_days"] == 1.0
    assert entry["consecutive_correct"] == 0


def test_review_good_neutral_ease():
    """Good (q=4) should not change ease_factor."""
    entry = create_srs_entry("andare", "vado", {}, NOW)
    original_ease = entry["ease_factor"]
    update_on_review(entry, "good", NOW)
    assert entry["ease_factor"] == pytest.approx(original_ease)


def test_review_easy_increases_ease():
    entry = create_srs_entry("andare", "vado", {}, NOW)
    original_ease = entry["ease_factor"]
    update_on_review(entry, "easy", NOW)
    assert entry["ease_factor"] == pytest.approx(original_ease + 0.1)


def test_review_hard_decreases_ease():
    entry = create_srs_entry("andare", "vado", {}, NOW)
    original_ease = entry["ease_factor"]
    update_on_review(entry, "hard", NOW)
    assert entry["ease_factor"] == pytest.approx(original_ease - 0.14)


def test_review_again_decreases_ease():
    """Again grade should penalize ease_factor by AGAIN_EASE_PENALTY."""
    entry = create_srs_entry("andare", "vado", {}, NOW)
    original_ease = entry["ease_factor"]
    update_on_review(entry, "again", NOW)
    assert entry["ease_factor"] == pytest.approx(original_ease - AGAIN_EASE_PENALTY)


def test_review_grade_interval_ordering():
    """Hard < Good < Easy at every step of the schedule."""
    for consecutive in (0, 1, 3):  # early steps and mature card
        hard_e = create_srs_entry("andare", "vado", {}, NOW)
        good_e = create_srs_entry("andare", "vado", {}, NOW)
        easy_e = create_srs_entry("andare", "vado", {}, NOW)
        for e in (hard_e, good_e, easy_e):
            e["consecutive_correct"] = consecutive
            e["interval_days"] = 3.0 if consecutive >= 2 else 1.0

        update_on_review(hard_e, "hard", NOW)
        update_on_review(good_e, "good", NOW)
        update_on_review(easy_e, "easy", NOW)

        assert hard_e["interval_days"] <= good_e["interval_days"], (
            f"Hard should be <= Good at cc={consecutive}"
        )
        assert good_e["interval_days"] <= easy_e["interval_days"], (
            f"Good should be <= Easy at cc={consecutive}"
        )


def test_review_hard_minimum_interval():
    """Hard grade never schedules less than 1 day."""
    entry = create_srs_entry("andare", "vado", {}, NOW)
    entry["interval_days"] = 0.5
    entry["ease_factor"] = MIN_EASE
    update_on_review(entry, "hard", NOW)
    assert entry["interval_days"] >= 1.0


def test_review_ease_floor():
    entry = create_srs_entry("andare", "vado", {}, NOW)
    entry["ease_factor"] = MIN_EASE
    update_on_review(entry, "hard", NOW)
    assert entry["ease_factor"] >= MIN_EASE


def test_review_interval_progression():
    """First good = 1d, second good = 3d, third good = interval * ease."""
    entry = create_srs_entry("andare", "vado", {}, NOW)

    update_on_review(entry, "good", NOW)
    assert entry["interval_days"] == 1.0
    assert entry["consecutive_correct"] == 1

    update_on_review(entry, "good", NOW)
    assert entry["interval_days"] == 3.0
    assert entry["consecutive_correct"] == 2

    update_on_review(entry, "good", NOW)
    expected = 3.0 * entry["ease_factor"]
    assert entry["interval_days"] == pytest.approx(expected)
    assert entry["consecutive_correct"] == 3


def test_review_increments_review_count():
    entry = create_srs_entry("andare", "vado", {}, NOW)
    update_on_review(entry, "good", NOW)
    assert entry["review_count"] == 1


def test_review_sets_last_review_at():
    entry = create_srs_entry("andare", "vado", {}, NOW)
    later = "2026-03-04T12:00:00+00:00"
    update_on_review(entry, "good", later)
    assert entry["last_review_at"] == later


def test_review_invalid_grade_raises_value_error():
    entry = create_srs_entry("andare", "vado", {}, NOW)
    with pytest.raises(ValueError, match="Invalid grade"):
        update_on_review(entry, "bogus", NOW)


def test_review_next_review_at_is_after_now():
    """After a non-'again' review, next_review_at should be in the future."""
    entry = create_srs_entry("andare", "vado", {}, NOW)
    update_on_review(entry, "good", NOW)
    assert entry["next_review_at"] > NOW


def test_normalize_key_all_punctuation_returns_empty():
    assert normalize_key("!!!", None) == ""
