"""Integration tests for vocab_store.py persistence layer."""

import json

import pytest
import vocab_store


@pytest.fixture
def srs_path(tmp_path):
    return str(tmp_path / "srs_vocab.json")


@pytest.fixture
def legacy_path(tmp_path):
    return str(tmp_path / "saved_vocab.json")


def _update_entry(srs_path, canonical_key, **updates):
    with open(srs_path) as f:
        store = json.load(f)
    store[canonical_key].update(updates)
    with open(srs_path, "w") as f:
        json.dump(store, f)


# ─── upsert_word ───


def test_upsert_creates_new_entry(srs_path):
    analysis = {"translation": "to go", "verb_analysis": {"is_verb": True, "infinitive": "andare"}}
    entry = vocab_store.upsert_word(srs_path, "vado", analysis)

    assert entry["canonical_key"] == "andare"
    assert entry["lookup_count"] == 1
    assert entry["original_texts"] == ["vado"]

    # Verify file written
    with open(srs_path) as f:
        store = json.load(f)
    assert "andare" in store


def test_upsert_updates_existing_entry(srs_path):
    analysis = {"translation": "to go", "verb_analysis": {"is_verb": True, "infinitive": "andare"}}
    vocab_store.upsert_word(srs_path, "vado", analysis)
    entry = vocab_store.upsert_word(srs_path, "Andare", analysis)

    assert entry["lookup_count"] == 2
    assert "vado" in entry["original_texts"]
    assert "Andare" in entry["original_texts"]


def test_upsert_appends_user_note(srs_path):
    analysis = {
        "translation": "to go",
        "verb_analysis": {"is_verb": True, "infinitive": "andare"},
        "user_note": "heard on the train",
    }
    entry = vocab_store.upsert_word(srs_path, "vado", analysis)

    assert entry["notes"] == [{"text": "heard on the train", "added_at": entry["first_seen_at"]}]


def test_upsert_merges_tags(srs_path):
    analysis = {
        "translation": "to go",
        "verb_analysis": {"is_verb": True, "infinitive": "andare"},
        "tags": ["travel"],
    }
    vocab_store.upsert_word(srs_path, "vado", analysis)
    entry = vocab_store.upsert_word(
        srs_path,
        "Andare",
        {**analysis, "tags": ["commute", "travel"]},
    )

    assert entry["tags"] == ["travel", "commute"]


def test_upsert_empty_key_returns_empty(srs_path):
    result = vocab_store.upsert_word(srs_path, "!!!", {"verb_analysis": None})
    assert result == {}


# ─── record_review ───


def test_record_review_updates_schedule(srs_path):
    analysis = {"translation": "to go", "verb_analysis": {"is_verb": True, "infinitive": "andare"}}
    vocab_store.upsert_word(srs_path, "vado", analysis)

    entry = vocab_store.record_review(srs_path, "andare", "good")
    assert entry is not None
    assert entry["review_count"] == 1
    assert entry["consecutive_correct"] == 1


def test_record_review_nonexistent_returns_none(srs_path):
    result = vocab_store.record_review(srs_path, "nonexistent", "good")
    assert result is None


# ─── get_due_reviews ───


def test_get_due_reviews_filters_by_time(srs_path):
    # Create an entry that is immediately due (next_review_at = now)
    analysis = {"translation": "to go", "verb_analysis": {"is_verb": True, "infinitive": "andare"}}
    vocab_store.upsert_word(srs_path, "vado", analysis)

    due = vocab_store.get_due_reviews(srs_path, limit=10)
    assert len(due) == 1
    assert due[0]["canonical_key"] == "andare"


def test_get_due_reviews_excludes_future(srs_path):
    # Create entry, then review it so next_review_at is in the future
    analysis = {"translation": "to go", "verb_analysis": {"is_verb": True, "infinitive": "andare"}}
    vocab_store.upsert_word(srs_path, "vado", analysis)
    vocab_store.record_review(srs_path, "andare", "good")

    due = vocab_store.get_due_reviews(srs_path, limit=10)
    assert len(due) == 0


def test_get_due_reviews_respects_limit(srs_path):
    for word in ["ciao", "grazie", "prego"]:
        vocab_store.upsert_word(srs_path, word, {"verb_analysis": None})

    due = vocab_store.get_due_reviews(srs_path, limit=2)
    assert len(due) == 2


def test_get_due_reviews_includes_tagged_new_words_first(srs_path):
    vocab_store.upsert_word(srs_path, "ciao", {"verb_analysis": None, "tags": ["travel"]})
    vocab_store.upsert_word(srs_path, "grazie", {"verb_analysis": None})

    due = vocab_store.get_due_reviews(srs_path, limit=10, force_new_tags=["travel"])

    assert [entry["canonical_key"] for entry in due] == ["ciao", "grazie"]


def test_get_due_reviews_includes_tagged_due_words(srs_path):
    analysis = {
        "translation": "to go",
        "verb_analysis": {"is_verb": True, "infinitive": "andare"},
        "tags": ["travel"],
    }
    vocab_store.upsert_word(srs_path, "vado", analysis)
    vocab_store.record_review(srs_path, "andare", "good")
    _update_entry(
        srs_path,
        "andare",
        next_review_at="2026-01-01T00:00:00+00:00",
    )

    due = vocab_store.get_due_reviews(srs_path, limit=10, force_new_tags=["travel"])

    assert [entry["canonical_key"] for entry in due] == ["andare"]


def test_get_due_reviews_excludes_reviewed_tagged_words_that_are_not_due(srs_path):
    analysis = {
        "translation": "to go",
        "verb_analysis": {"is_verb": True, "infinitive": "andare"},
        "tags": ["travel"],
    }
    vocab_store.upsert_word(srs_path, "vado", analysis)
    vocab_store.record_review(srs_path, "andare", "good")
    vocab_store.upsert_word(srs_path, "ciao", {"verb_analysis": None})

    due = vocab_store.get_due_reviews(srs_path, limit=10, force_new_tags=["travel"])

    assert [entry["canonical_key"] for entry in due] == ["ciao"]


def test_get_due_reviews_uses_due_fallback_when_tagged_matches_are_short(srs_path):
    vocab_store.upsert_word(srs_path, "ciao", {"verb_analysis": None, "tags": ["travel"]})
    vocab_store.upsert_word(srs_path, "grazie", {"verb_analysis": None})
    vocab_store.upsert_word(srs_path, "prego", {"verb_analysis": None})

    due = vocab_store.get_due_reviews(srs_path, limit=3, force_new_tags=["travel"])

    assert [entry["canonical_key"] for entry in due] == ["ciao", "grazie", "prego"]


def test_get_due_reviews_dedupes_multi_tag_union(srs_path):
    vocab_store.upsert_word(
        srs_path,
        "ciao",
        {"verb_analysis": None, "tags": ["travel", "commute"]},
    )

    due = vocab_store.get_due_reviews(
        srs_path,
        limit=10,
        force_new_tags=["travel", "commute"],
    )

    assert [entry["canonical_key"] for entry in due] == ["ciao"]


def test_get_due_reviews_prioritizes_tagged_new_then_tagged_due_then_fallback_due(srs_path):
    vocab_store.upsert_word(
        srs_path,
        "ciao",
        {"verb_analysis": None, "tags": ["travel"]},
    )
    vocab_store.upsert_word(
        srs_path,
        "vado",
        {
            "translation": "to go",
            "verb_analysis": {"is_verb": True, "infinitive": "andare"},
            "tags": ["travel"],
        },
    )
    vocab_store.record_review(srs_path, "andare", "good")
    _update_entry(
        srs_path,
        "andare",
        next_review_at="2026-01-03T00:00:00+00:00",
    )
    vocab_store.upsert_word(
        srs_path,
        "parto",
        {
            "translation": "to leave",
            "verb_analysis": {"is_verb": True, "infinitive": "partire"},
            "tags": ["travel"],
        },
    )
    vocab_store.record_review(srs_path, "partire", "good")
    _update_entry(
        srs_path,
        "partire",
        next_review_at="2026-01-02T00:00:00+00:00",
    )
    vocab_store.upsert_word(srs_path, "grazie", {"verb_analysis": None})
    _update_entry(
        srs_path,
        "grazie",
        next_review_at="2026-01-01T00:00:00+00:00",
    )

    due = vocab_store.get_due_reviews(srs_path, limit=10, force_new_tags=["travel"])

    assert [entry["canonical_key"] for entry in due] == [
        "ciao",
        "partire",
        "andare",
        "grazie",
    ]


def test_get_due_reviews_force_new_tags_respects_limit(srs_path):
    for idx in range(25):
        vocab_store.upsert_word(
            srs_path,
            f"travel-{idx}",
            {"verb_analysis": None, "tags": ["travel"]},
        )

    due = vocab_store.get_due_reviews(srs_path, limit=20, force_new_tags=["travel"])

    assert len(due) == 20


def test_get_due_reviews_filters_by_b1_priority(srs_path):
    for word, priority in [
        ("ciao", "B1_CORE"),
        ("grazie", "B1_PLUS"),
        ("balbettare", "B1_NA"),
    ]:
        vocab_store.upsert_word(srs_path, word, {"verb_analysis": None})
        _update_entry(srs_path, word, priority=priority)

    due = vocab_store.get_due_reviews(
        srs_path,
        limit=10,
        b1_priorities=["B1_CORE", "B1_PLUS"],
    )
    na_due = vocab_store.get_due_reviews(srs_path, limit=10, b1_priorities=["B1_NA"])

    assert {entry["canonical_key"] for entry in due} == {"ciao", "grazie"}
    assert [entry["canonical_key"] for entry in na_due] == ["balbettare"]


def test_get_due_reviews_keeps_untagged_chrome_words_as_tag_fallback(srs_path):
    vocab_store.upsert_word(
        srs_path,
        "lettura",
        {"verb_analysis": None, "tags": ["graded-reader"]},
    )
    _update_entry(srs_path, "lettura", priority="B1_CORE")
    vocab_store.upsert_word(srs_path, "bolletta", {"verb_analysis": None})
    _update_entry(srs_path, "bolletta", priority="B1_CORE")
    vocab_store.upsert_word(srs_path, "oscuro", {"verb_analysis": None})
    _update_entry(srs_path, "oscuro", priority="B1_NA")

    due = vocab_store.get_due_reviews(
        srs_path,
        limit=10,
        force_new_tags=["graded-reader"],
        b1_priorities=["B1_CORE"],
    )

    assert [entry["canonical_key"] for entry in due] == ["lettura", "bolletta"]


def test_get_due_reviews_tag_fallback_min_new_zero_preserves_due_order(srs_path):
    vocab_store.upsert_word(
        srs_path,
        "lettura",
        {"verb_analysis": None, "tags": ["graded-reader"]},
    )
    _update_entry(srs_path, "lettura", priority="B1_CORE")
    vocab_store.upsert_word(srs_path, "nuovo", {"verb_analysis": None})
    _update_entry(
        srs_path,
        "nuovo",
        priority="B1_CORE",
        review_count=0,
        next_review_at="2026-01-01T00:00:00+00:00",
    )
    vocab_store.upsert_word(srs_path, "review", {"verb_analysis": None})
    _update_entry(
        srs_path,
        "review",
        priority="B1_CORE",
        review_count=3,
        next_review_at="2026-01-02T00:00:00+00:00",
    )

    due = vocab_store.get_due_reviews(
        srs_path,
        limit=3,
        force_new_tags=["graded-reader"],
        b1_priorities=["B1_CORE"],
        min_new=0,
    )

    assert [entry["canonical_key"] for entry in due] == ["lettura", "nuovo", "review"]


def test_get_due_reviews_uses_new_word_floor_when_reviews_are_overdue(srs_path):
    for idx in range(20):
        word = f"review-{idx}"
        vocab_store.upsert_word(srs_path, word, {"verb_analysis": None})
        _update_entry(
            srs_path,
            word,
            priority="B1_CORE",
            review_count=3,
            next_review_at=f"2026-01-01T00:{idx:02d}:00+00:00",
        )
    for idx in range(10):
        word = f"new-{idx}"
        vocab_store.upsert_word(srs_path, word, {"verb_analysis": None})
        _update_entry(
            srs_path,
            word,
            priority="B1_CORE",
            review_count=0,
            next_review_at=f"2026-01-10T00:{idx:02d}:00+00:00",
        )

    due = vocab_store.get_due_reviews(
        srs_path,
        limit=20,
        b1_priorities=["B1_CORE"],
        min_new=5,
    )

    assert len(due) == 20
    assert sum(1 for entry in due if entry["review_count"] == 0) == 5


def test_get_due_reviews_min_new_zero_preserves_due_order(srs_path):
    vocab_store.upsert_word(srs_path, "nuovo", {"verb_analysis": None})
    _update_entry(
        srs_path,
        "nuovo",
        priority="B1_CORE",
        review_count=0,
        next_review_at="2026-01-10T00:00:00+00:00",
    )
    for idx in range(3):
        word = f"review-{idx}"
        vocab_store.upsert_word(srs_path, word, {"verb_analysis": None})
        _update_entry(
            srs_path,
            word,
            priority="B1_CORE",
            review_count=3,
            next_review_at=f"2026-01-01T00:0{idx}:00+00:00",
        )

    due = vocab_store.get_due_reviews(
        srs_path,
        limit=3,
        b1_priorities=["B1_CORE"],
        min_new=0,
    )

    assert [entry["canonical_key"] for entry in due] == [
        "review-0",
        "review-1",
        "review-2",
    ]


def test_entry_b1_priority_prefers_top_level_priority_over_metadata(srs_path):
    vocab_store.upsert_word(srs_path, "consegna", {"verb_analysis": None})
    _update_entry(
        srs_path,
        "consegna",
        priority="B1_CORE",
        b1_metadata={"priority": "B1_NA"},
    )

    core_due = vocab_store.get_due_reviews(
        srs_path,
        limit=10,
        b1_priorities=["B1_CORE"],
    )
    na_due = vocab_store.get_due_reviews(
        srs_path,
        limit=10,
        b1_priorities=["B1_NA"],
    )

    assert [entry["canonical_key"] for entry in core_due] == ["consegna"]
    assert na_due == []


def test_entry_b1_priority_does_not_treat_difficulty_as_priority(srs_path):
    assert vocab_store.entry_b1_priority({"b1_difficulty_tag": "easy"}) is None
    assert vocab_store.entry_b1_priority(
        {"b1_metadata": {"b1_difficulty_tag": "medium"}}
    ) is None


def test_entry_b1_priority_uses_metadata_when_top_level_priority_is_invalid(srs_path):
    vocab_store.upsert_word(srs_path, "modulo", {"verb_analysis": None})
    _update_entry(
        srs_path,
        "modulo",
        priority="medium-low",
        b1_metadata={"priority": "B1_CORE"},
    )

    due = vocab_store.get_due_reviews(
        srs_path,
        limit=10,
        b1_priorities=["B1_CORE"],
    )

    assert [entry["canonical_key"] for entry in due] == ["modulo"]


def test_get_due_reviews_invalid_b1_priority_raises(srs_path):
    vocab_store.upsert_word(srs_path, "ciao", {"verb_analysis": None})
    _update_entry(srs_path, "ciao", priority="B1_CORE")

    with pytest.raises(ValueError, match="b1_priorities"):
        vocab_store.get_due_reviews(srs_path, limit=10, b1_priorities=["A2"])


# ─── get_stats ───


def test_get_stats_counts(srs_path):
    vocab_store.upsert_word(srs_path, "ciao", {"verb_analysis": None})
    vocab_store.upsert_word(srs_path, "grazie", {"verb_analysis": None})

    stats = vocab_store.get_stats(srs_path)
    assert stats["total_words"] == 2
    assert stats["due_now"] == 2  # Both immediately due
    assert stats["never_reviewed"] == 2


def test_list_tags_orders_by_frequency(srs_path):
    vocab_store.upsert_word(srs_path, "ciao", {"verb_analysis": None, "tags": ["greeting"]})
    vocab_store.upsert_word(
        srs_path, "grazie", {"verb_analysis": None, "tags": ["greeting", "politeness"]}
    )

    tags = vocab_store.list_tags(srs_path)
    assert tags == ["greeting", "politeness"]


def test_list_legacy_tags_orders_by_frequency(legacy_path):
    with open(legacy_path, "w") as f:
        json.dump(
            [
                {"data": {"original_text": "ciao", "tags": ["Class", "food"]}},
                {"data": {"original_text": "grazie", "tags": ["class"]}},
            ],
            f,
        )

    tags = vocab_store.list_legacy_tags(legacy_path)
    assert tags == ["class", "food"]


def test_merge_tag_lists_preserves_ranked_first_occurrence():
    tags = vocab_store.merge_tag_lists(
        ["class", "food"],
        ["food", "graded reader", "class"],
    )

    assert tags == ["class", "food", "graded reader"]


# ─── delete_srs_entries ───


def test_delete_removes_orphaned_keys(srs_path):
    analysis = {"translation": "hello", "verb_analysis": None}
    vocab_store.upsert_word(srs_path, "ciao", analysis)

    deleted = [{"data": {"original_text": "ciao", "verb_analysis": None}}]
    remaining = []
    removed = vocab_store.delete_srs_entries(srs_path, deleted, remaining)

    assert removed == 1
    with open(srs_path) as f:
        store = json.load(f)
    assert "ciao" not in store


def test_delete_preserves_shared_keys(srs_path):
    analysis = {"translation": "to go", "verb_analysis": {"is_verb": True, "infinitive": "andare"}}
    vocab_store.upsert_word(srs_path, "vado", analysis)
    vocab_store.upsert_word(srs_path, "andare", analysis)

    # Delete one legacy entry but keep the other
    deleted = [
        {
            "data": {
                "original_text": "vado",
                "verb_analysis": {"is_verb": True, "infinitive": "andare"},
            }
        }
    ]
    remaining = [
        {
            "data": {
                "original_text": "andare",
                "verb_analysis": {"is_verb": True, "infinitive": "andare"},
            }
        }
    ]
    removed = vocab_store.delete_srs_entries(srs_path, deleted, remaining)

    assert removed == 0  # Key preserved because remaining entry maps to same key
    with open(srs_path) as f:
        store = json.load(f)
    assert "andare" in store


# ─── patch_vocab ───


def test_patch_vocab_updates_translation(srs_path):
    vocab_store.upsert_word(
        srs_path,
        "andare",
        {"translation": "to go", "verb_analysis": {"is_verb": True, "infinitive": "andare"}},
    )
    entry, err = vocab_store.patch_vocab(srs_path, "andare", {"translation": "to walk"})
    assert err is None
    assert entry["translation"] == "to walk"
    with open(srs_path) as f:
        store = json.load(f)
    assert store["andare"]["translation"] == "to walk"


def test_patch_vocab_renames_key(srs_path):
    vocab_store.upsert_word(
        srs_path,
        "andare",
        {"translation": "to go", "verb_analysis": {"is_verb": True, "infinitive": "andare"}},
    )
    entry, err = vocab_store.patch_vocab(srs_path, "andare", {"new_canonical_key": "camminare"})
    assert err is None
    assert entry["canonical_key"] == "camminare"
    with open(srs_path) as f:
        store = json.load(f)
    assert "camminare" in store
    assert "andare" not in store


def test_patch_vocab_rename_updates_nested_surface_forms(srs_path):
    vocab_store.upsert_word(
        srs_path,
        "riescere",
        {
            "translation": "to manage",
            "verb_analysis": {"is_verb": True, "infinitive": "riescere"},
        },
    )

    entry, err = vocab_store.patch_vocab(srs_path, "riescere", {"new_canonical_key": "riuscire"})

    assert err is None
    assert entry["canonical_key"] == "riuscire"
    assert entry["original_texts"] == ["riuscire"]
    assert entry["verb_analysis"]["infinitive"] == "riuscire"
    with open(srs_path) as f:
        store = json.load(f)
    assert "riescere" not in store
    assert store["riuscire"]["original_texts"] == ["riuscire"]


def test_patch_vocab_updates_user_note(srs_path):
    vocab_store.upsert_word(
        srs_path,
        "andare",
        {"translation": "to go", "user_note": "old note"},
    )

    entry, err = vocab_store.patch_vocab(srs_path, "andare", {"user_note": "new note"})

    assert err is None
    assert entry["notes"][-1]["text"] == "new note"


def test_patch_vocab_clears_user_note(srs_path):
    vocab_store.upsert_word(
        srs_path,
        "andare",
        {"translation": "to go", "user_note": "old note"},
    )

    entry, err = vocab_store.patch_vocab(srs_path, "andare", {"user_note": ""})

    assert err is None
    assert entry["notes"] == []


def test_patch_vocab_rename_and_translation(srs_path):
    vocab_store.upsert_word(
        srs_path,
        "andare",
        {"translation": "to go", "verb_analysis": {"is_verb": True, "infinitive": "andare"}},
    )
    entry, err = vocab_store.patch_vocab(
        srs_path, "andare", {"new_canonical_key": "camminare", "translation": "to walk"}
    )
    assert err is None
    assert entry["canonical_key"] == "camminare"
    assert entry["translation"] == "to walk"


def test_patch_vocab_not_found(srs_path):
    entry, err = vocab_store.patch_vocab(srs_path, "nonexistent", {"translation": "x"})
    assert entry is None
    assert err == "not_found"


def test_patch_vocab_collision(srs_path):
    vocab_store.upsert_word(
        srs_path,
        "andare",
        {"translation": "to go", "verb_analysis": {"is_verb": True, "infinitive": "andare"}},
    )
    vocab_store.upsert_word(
        srs_path,
        "fare",
        {"translation": "to do", "verb_analysis": {"is_verb": True, "infinitive": "fare"}},
    )
    entry, err = vocab_store.patch_vocab(srs_path, "andare", {"new_canonical_key": "fare"})
    assert entry is None
    assert err == "conflict"
    with open(srs_path) as f:
        store = json.load(f)
    assert "andare" in store  # Original entry preserved


def test_apply_b1_metadata_merges_without_touching_schedule(srs_path):
    entry = vocab_store.upsert_word(
        srs_path,
        "treno",
        {"translation": "train", "verb_analysis": None, "tags": ["travel"]},
    )
    before_next_review = entry["next_review_at"]

    result = vocab_store.apply_b1_metadata(
        srs_path,
        [
            {
                "canonical_key": "treno",
                "b1_metadata": {
                    "b1_exam_priority": True,
                    "b1_category": "travel_and_transport",
                    "b1_subcategory": "transport",
                    "b1_difficulty_tag": "B1_core",
                    "b1_exam_frequency": 5,
                    "b1_priority_reason": "Core travel word.",
                    "b1_priority_confidence": 0.92,
                    "b1_priority_source": "test",
                    "b1_priority_reviewed_at": "2026-04-23T00:00:00+00:00",
                },
            }
        ],
    )

    assert result["applied"] == ["treno"]
    with open(srs_path) as f:
        store = json.load(f)
    assert store["treno"]["tags"] == ["travel"]
    assert store["treno"]["next_review_at"] == before_next_review
    assert store["treno"]["b1_metadata"]["b1_exam_priority"] is True
    assert store["treno"]["b1_metadata"]["b1_category"] == "travel_logistics"
    assert store["treno"]["b1_category"] == "travel_logistics"
    assert store["treno"]["priority"] == "B1_CORE"


def test_apply_b1_metadata_applies_na_and_skips_missing_words(srs_path):
    vocab_store.upsert_word(srs_path, "ciao", {"translation": "hello", "verb_analysis": None})

    result = vocab_store.apply_b1_metadata(
        srs_path,
        [
            {
                "canonical_key": "ciao",
                "b1_metadata": {
                    "priority": "B1_NA",
                    "b1_exam_priority": False,
                    "b1_category": "uncategorized",
                },
            },
            {"canonical_key": "missing", "b1_metadata": {"b1_exam_priority": True}},
        ],
    )

    assert result["applied"] == ["ciao"]
    assert result["skipped"] == [
        {"canonical_key": "missing", "reason": "not_found"},
    ]
    with open(srs_path) as f:
        store = json.load(f)
    assert store["ciao"]["priority"] == "B1_NA"
    assert store["ciao"]["production_srs"]["status"] == "deferred"


# ─── migrate_from_legacy ───


def test_migrate_creates_entries(legacy_path, srs_path):
    legacy = [
        {
            "timestamp": "2026-01-15T10:00:00+00:00",
            "data": {
                "original_text": "vado",
                "translation": "I go",
                "verb_analysis": {"is_verb": True, "infinitive": "andare"},
                "tags": ["travel"],
                "user_note": "from article",
            },
        },
        {
            "timestamp": "2026-01-20T10:00:00+00:00",
            "data": {
                "original_text": "Andare",
                "translation": "to go",
                "verb_analysis": {"is_verb": True, "infinitive": "andare"},
                "tags": ["commute"],
            },
        },
        {
            "timestamp": "2026-02-01T10:00:00+00:00",
            "data": {
                "original_text": "ciao",
                "translation": "hello",
                "verb_analysis": {"is_verb": False},
            },
        },
    ]
    with open(legacy_path, "w") as f:
        json.dump(legacy, f)

    count = vocab_store.migrate_from_legacy(legacy_path, srs_path)
    assert count == 2  # "andare" (merged) + "ciao"

    with open(srs_path) as f:
        store = json.load(f)
    assert store["andare"]["lookup_count"] == 2
    assert "vado" in store["andare"]["original_texts"]
    assert "Andare" in store["andare"]["original_texts"]
    assert store["andare"]["tags"] == ["travel", "commute"]
    assert store["andare"]["notes"] == [
        {"text": "from article", "added_at": "2026-01-15T10:00:00+00:00"}
    ]
    assert store["ciao"]["lookup_count"] == 1


def test_migrate_is_idempotent(legacy_path, srs_path):
    legacy = [
        {
            "timestamp": "2026-01-15T10:00:00+00:00",
            "data": {
                "original_text": "ciao",
                "translation": "hello",
                "verb_analysis": {"is_verb": False},
            },
        },
    ]
    with open(legacy_path, "w") as f:
        json.dump(legacy, f)

    count1 = vocab_store.migrate_from_legacy(legacy_path, srs_path)
    assert count1 == 1

    count2 = vocab_store.migrate_from_legacy(legacy_path, srs_path)
    assert count2 == 0  # Already migrated


def test_migrate_skips_missing_original_text(legacy_path, srs_path):
    legacy = [
        {
            "timestamp": "2026-01-15T10:00:00+00:00",
            "data": {
                "translation": "hello",
            },
        },
    ]
    with open(legacy_path, "w") as f:
        json.dump(legacy, f)

    count = vocab_store.migrate_from_legacy(legacy_path, srs_path)
    assert count == 0


# ─── production fields (§1.5.2) ───


def test_new_entry_has_production_fields(srs_path):
    """New entries created via upsert include production_srs and canonical enums."""
    entry = vocab_store.upsert_word(srs_path, "parlare", {"translation": "to speak"})
    assert "production_srs" in entry
    assert entry["production_srs"]["status"] == "new"
    assert entry["production_srs"]["interval_days"] == 1.0
    assert entry["production_srs"]["graduation_eligible"] is False
    assert entry["priority"] == "B1_CORE"
    assert entry["b1_category"] == "daily_routine"
    assert entry["priority_score"] is None
    assert entry["generation_status"] == "missing"


def test_legacy_entry_gets_production_defaults_on_read(srs_path):
    """Legacy entries without production fields get safe defaults when read."""
    legacy_entry = {
        "canonical_key": "mangiare",
        "original_texts": ["mangiare"],
        "translation": "to eat",
        "lookup_count": 3,
        "review_count": 1,
        "interval_days": 2.0,
        "ease_factor": 2.5,
        "next_review_at": "2026-01-01T00:00:00Z",
        "consecutive_correct": 1,
    }
    with open(srs_path, "w") as f:
        json.dump({"mangiare": legacy_entry}, f)

    store = vocab_store._read_srs_file(srs_path)
    entry = store["mangiare"]
    assert entry["production_srs"]["status"] == "new"
    assert entry["production_srs"]["consecutive_correct"] == 0
    assert entry["priority"] == "B1_CORE"
    assert entry["b1_category"] == "food_and_restaurants"
    assert entry["generation_status"] == "missing"
    assert entry["interval_days"] == 2.0


def test_production_priority_migrated_to_priority_score(srs_path):
    """Legacy `production_priority` field is renamed to `priority_score` on read."""
    entry_with_old_name = {
        "canonical_key": "correre",
        "production_priority": 0.85,
    }
    with open(srs_path, "w") as f:
        json.dump({"correre": entry_with_old_name}, f)

    store = vocab_store._read_srs_file(srs_path)
    entry = store["correre"]
    assert entry["priority_score"] == 0.85
    assert "production_priority" not in entry


def test_existing_production_srs_not_overwritten(srs_path):
    """Entries that already have production_srs keep their values."""
    existing = {
        "canonical_key": "dormire",
        "production_srs": {
            "status": "good",
            "interval_days": 4.0,
            "ease_factor": 2.7,
            "next_due_at": "2026-05-01T00:00:00Z",
            "consecutive_correct": 3,
            "graduation_eligible": True,
            "review_count": 5,
        },
        "priority_score": 0.6,
        "generation_status": "complete",
    }
    with open(srs_path, "w") as f:
        json.dump({"dormire": existing}, f)

    store = vocab_store._read_srs_file(srs_path)
    entry = store["dormire"]
    assert entry["production_srs"]["status"] == "good"
    assert entry["production_srs"]["interval_days"] == 4.0
    assert entry["production_srs"]["consecutive_correct"] == 3
    assert entry["priority_score"] == 0.6
    assert entry["generation_status"] == "complete"
    # Fields added by _ensure_production_fields that weren't in the existing entry
    assert entry["production_srs"]["first_fluent_success_at"] is None
    assert entry["production_srs"]["last_again_at"] is None


def test_canonical_enum_constants_are_consistent():
    """Verify canonical enum sets match spec §1.5.2."""
    assert "new" in vocab_store.PRODUCTION_STATUS_VALUES
    assert "mastered" in vocab_store.PRODUCTION_STATUS_VALUES
    assert "deferred" in vocab_store.PRODUCTION_STATUS_VALUES
    assert len(vocab_store.PRODUCTION_STATUS_VALUES) == 6

    assert "A2" in vocab_store.PRIORITY_VALUES
    assert "B1_CORE" in vocab_store.PRIORITY_VALUES
    assert "B1_NA" in vocab_store.PRIORITY_VALUES
    assert len(vocab_store.PRIORITY_VALUES) == 4

    assert "local" in vocab_store.EVALUATION_SOURCE_VALUES
    assert "llm" in vocab_store.EVALUATION_SOURCE_VALUES
    assert len(vocab_store.EVALUATION_SOURCE_VALUES) == 4
