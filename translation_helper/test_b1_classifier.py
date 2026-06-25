"""Tests for automatic B1 production classification."""

import b1_classifier


def _entry(key, translation="", example=""):
    return {
        "canonical_key": key,
        "translation": translation,
        "example_sentence": example,
        "production_srs": {"status": "new"},
    }


def test_classifies_core_functional_word():
    metadata = b1_classifier.classify_entry(_entry("appena", "as soon as"))
    assert metadata["priority"] == "B1_CORE"
    assert metadata["b1_category"] == "daily_routine"
    assert metadata["b1_exam_priority"] is True


def test_classifies_core_making_plans_word_with_article():
    metadata = b1_classifier.classify_entry(_entry("l'appuntamento", "the appointment"))
    assert metadata["priority"] == "B1_CORE"
    assert metadata["b1_category"] == "making_plans"
    assert metadata["b1_exam_priority"] is True


def test_classifies_core_food_service_word():
    metadata = b1_classifier.classify_entry(_entry("acqua", "water"))
    assert metadata["priority"] == "B1_CORE"
    assert metadata["b1_category"] == "food_and_restaurants"
    assert metadata["b1_exam_priority"] is True


def test_classifies_calibrated_plus_word():
    metadata = b1_classifier.classify_entry(_entry("corraggio", "courage"))
    assert metadata["priority"] == "B1_PLUS"
    assert metadata["b1_exam_priority"] is True


def test_classifies_calibrated_na_phrase():
    metadata = b1_classifier.classify_entry(_entry("rotondetta", "small roundabout"))
    assert metadata["priority"] == "B1_NA"
    assert metadata["b1_category"] == "uncategorized"


def test_normalize_metadata_accepts_mixed_case_llm_priority():
    metadata = b1_classifier.normalize_metadata(
        {
            "priority": "B1_plus",
            "b1_difficulty_tag": "B1 plus",
            "b1_category": "food_and_dining",
            "b1_priority_reason": "Useful stretch restaurant vocabulary.",
        }
    )

    assert metadata["priority"] == "B1_PLUS"
    assert metadata["b1_difficulty_tag"] == "B1_PLUS"
    assert metadata["b1_exam_priority"] is True
    assert metadata["b1_exam_frequency"] == 3
    assert metadata["b1_category"] == "food_and_restaurants"


def test_force_reclassify_ignores_existing_metadata():
    entry = _entry("stretta", "narrow")
    entry["b1_metadata"] = {
        "priority": "B1_CORE",
        "b1_category": "travel_logistics",
    }

    metadata = b1_classifier.classify_entry(entry, force_reclassify=True)

    assert metadata["priority"] == "B1_NA"
    assert metadata["b1_category"] == "uncategorized"


def test_examples_do_not_drive_default_classification():
    entry = _entry(
        "di lusso",
        "luxury",
        "Ho prenotato un hotel di lusso vicino alla stazione.",
    )

    metadata = b1_classifier.classify_entry(entry, force_reclassify=True)

    assert metadata["priority"] == "B1_NA"


def test_audit_word_reports_current_and_proposed_metadata():
    entry = _entry("stretta", "narrow")
    entry["b1_metadata"] = {
        "priority": "B1_CORE",
        "b1_category": "travel_logistics",
    }

    row = b1_classifier.audit_word(entry)

    assert row["current_priority"] == "B1_CORE"
    assert row["proposed_priority"] == "B1_NA"
    assert row["changed"] is True
    assert "b1_primer.md" in row["alignment_basis"]


def test_applies_metadata_to_top_level_fields():
    entry = _entry("menubrio", "menu")
    b1_classifier.apply_metadata_to_entry(
        entry,
        {
            "priority": "B1_NA",
            "b1_category": "uncategorized",
            "b1_exam_priority": False,
        },
    )
    assert entry["priority"] == "B1_NA"
    assert entry["b1_category"] == "uncategorized"
    assert entry["production_srs"]["status"] == "deferred"


def test_apply_metadata_handles_explicit_none_fields():
    entry = _entry("ciao", "hello")
    entry["b1_metadata"] = None
    entry["production_srs"] = None

    b1_classifier.apply_metadata_to_entry(entry, {"priority": "B1_NA"})

    assert entry["b1_metadata"]["priority"] == "B1_NA"
    assert entry["production_srs"]["status"] == "deferred"


def test_normalizes_legacy_category_alias():
    entry = _entry("treno", "train")
    b1_classifier.apply_metadata_to_entry(
        entry,
        {
            "b1_exam_priority": True,
            "b1_category": "travel_and_transport",
            "b1_difficulty_tag": "B1_core",
        },
    )
    assert entry["priority"] == "B1_CORE"
    assert entry["b1_category"] == "travel_logistics"


def test_unknown_categories_normalize_to_uncategorized():
    assert b1_classifier.normalize_category("travel and transportation") == "travel_logistics"
    assert b1_classifier.normalize_category("basic_verbs") == "daily_routine"
    assert b1_classifier.normalize_category("not_a_real_category") == "uncategorized"


def test_low_confidence_na_needs_second_pass():
    entry = _entry("dappertutto", "everywhere")
    b1_classifier.apply_metadata_to_entry(entry, b1_classifier.classify_entry(entry))
    assert entry["priority"] == "B1_NA"
    assert b1_classifier.needs_second_pass(entry) is True


def test_manual_override_does_not_need_second_pass():
    entry = _entry("dappertutto", "everywhere")
    b1_classifier.apply_metadata_to_entry(
        entry,
        {
            "priority": "B1_NA",
            "b1_category": "uncategorized",
            "b1_priority_confidence": 1.0,
            "b1_priority_source": b1_classifier.MANUAL_PRIORITY_SOURCE,
        },
    )
    assert b1_classifier.needs_second_pass(entry) is False


def test_promoting_na_restores_new_production_status():
    entry = _entry("dappertutto", "everywhere")
    b1_classifier.apply_metadata_to_entry(entry, {"priority": "B1_NA"})
    assert entry["production_srs"]["status"] == "deferred"

    b1_classifier.apply_metadata_to_entry(
        entry,
        {
            "priority": "B1_CORE",
            "b1_category": "daily_routine",
            "b1_exam_priority": True,
        },
    )

    assert entry["priority"] == "B1_CORE"
    assert entry["production_srs"]["status"] == "new"
