"""Tests for b1_curriculum.py — B1 curriculum loader and validator."""

import json

import b1_curriculum
import pytest


@pytest.fixture
def valid_curriculum():
    return {
        "version": "2026-04-27",
        "categories": [
            {
                "category_id": "making_plans",
                "label": "Making and changing plans",
                "subcategories": ["postponing"],
                "common_scenarios": ["Ask a friend"],
                "communicative_functions": ["request"],
                "grammar_functions": ["present tense"],
                "register_notes": ["informal"],
            }
        ],
    }


# ─── validate_curriculum ───


def test_valid_curriculum(valid_curriculum):
    errors = b1_curriculum.validate_curriculum(valid_curriculum)
    assert errors == []


def test_missing_version():
    errors = b1_curriculum.validate_curriculum({"categories": []})
    assert any("version" in e for e in errors)


def test_missing_categories():
    errors = b1_curriculum.validate_curriculum({"version": "1"})
    assert any("categories" in e for e in errors)


def test_empty_categories():
    data = {"version": "1", "categories": []}
    errors = b1_curriculum.validate_curriculum(data)
    assert any("empty" in e for e in errors)


def test_missing_category_field(valid_curriculum):
    del valid_curriculum["categories"][0]["label"]
    errors = b1_curriculum.validate_curriculum(valid_curriculum)
    assert any("label" in e for e in errors)


def test_duplicate_category_id():
    data = {
        "version": "1",
        "categories": [
            {
                "category_id": "dup",
                "label": "A",
                "subcategories": [],
                "common_scenarios": [],
                "communicative_functions": [],
                "grammar_functions": [],
                "register_notes": [],
            },
            {
                "category_id": "dup",
                "label": "B",
                "subcategories": [],
                "common_scenarios": [],
                "communicative_functions": [],
                "grammar_functions": [],
                "register_notes": [],
            },
        ],
    }
    errors = b1_curriculum.validate_curriculum(data)
    assert any("duplicate" in e for e in errors)


def test_non_list_subcategories(valid_curriculum):
    valid_curriculum["categories"][0]["subcategories"] = "not a list"
    errors = b1_curriculum.validate_curriculum(valid_curriculum)
    assert any("subcategories" in e and "list" in e for e in errors)


# ─── load_curriculum ───


def test_load_default_curriculum():
    data = b1_curriculum.load_curriculum()
    assert len(data["categories"]) == 12
    ids = b1_curriculum.get_category_ids(data)
    assert "making_plans" in ids
    assert "future_plans" in ids


def test_load_invalid_raises(tmp_path):
    path = str(tmp_path / "bad.json")
    with open(path, "w") as f:
        json.dump({"version": "1"}, f)
    with pytest.raises(b1_curriculum.CurriculumValidationError):
        b1_curriculum.load_curriculum(path)


# ─── get_category ───


def test_get_category():
    data = b1_curriculum.load_curriculum()
    cat = b1_curriculum.get_category(data, "making_plans")
    assert cat is not None
    assert cat["label"] == "Making and changing plans"


def test_get_category_not_found():
    data = b1_curriculum.load_curriculum()
    assert b1_curriculum.get_category(data, "nonexistent") is None
