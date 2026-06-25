from __future__ import annotations

import datetime
import json
import random

import plida_scenarios
import pytest


def _catalog(subcategories=None):
    return {
        "version": "test",
        "categories": [
            {
                "category_id": "telephone_calls",
                "label": "Telephone calls",
                "tier": "tier_1_extremely_common",
                "description": "Phone tasks",
                "typical_language": ["Vorrei spostare l'appuntamento."],
                "listening_targets": ["time"],
                "subcategories": subcategories
                if subcategories is not None
                else [
                    _subcategory("telephone_calls.change_appointment", "Change appointment"),
                    _subcategory("telephone_calls.leave_message", "Leave message"),
                ],
            }
        ],
    }


def _subcategory(subcategory_id, label):
    return {
        "subcategory_id": subcategory_id,
        "label": label,
        "scenario_prompt": f"Prompt for {label}.",
        "details": "Include a time, reason, and next step.",
        "typical_language": ["Mi puo richiamare?"],
        "listening_targets": ["next action"],
    }


def test_catalog_validation_requires_globally_unique_subcategory_ids():
    catalog = _catalog(
        [
            _subcategory("telephone_calls.repeat", "First"),
            _subcategory("telephone_calls.repeat", "Second"),
        ]
    )

    errors = plida_scenarios.validate_catalog(catalog)

    assert "duplicate subcategory_id: telephone_calls.repeat" in errors


def test_list_category_summaries_does_not_include_prompt_details():
    summaries = plida_scenarios.list_category_summaries(_catalog())

    assert summaries == [
        {
            "category_id": "telephone_calls",
            "label": "Telephone calls",
            "tier": "tier_1_extremely_common",
            "description": "Phone tasks",
            "subcategory_count": 2,
        }
    ]
    assert "scenario_prompt" not in summaries[0]


def test_select_and_record_prefers_never_used_subcategory(tmp_path):
    catalog = _catalog(
        [
            _subcategory("telephone_calls.used", "Used"),
            _subcategory("telephone_calls.never", "Never"),
        ]
    )
    catalog_path = tmp_path / "catalog.json"
    catalog_path.write_text(json.dumps(catalog), encoding="utf-8")
    usage_path = tmp_path / plida_scenarios.USAGE_FILENAME
    usage_path.write_text(
        json.dumps(
            {
                "telephone_calls.used": {
                    "category_id": "telephone_calls",
                    "last_used_at": "2026-06-01T00:00:00+00:00",
                    "use_count": 4,
                }
            }
        ),
        encoding="utf-8",
    )

    result = plida_scenarios.select_and_record_scenario(
        "telephone_calls",
        str(tmp_path),
        catalog_path=str(catalog_path),
        rng=random.Random(0),
        now=datetime.datetime(2026, 6, 4, tzinfo=datetime.timezone.utc),
    )

    assert result["topic"] == "Telephone calls: Never"
    assert result["plida_scenario_seed"]["subcategory_id"] == "telephone_calls.never"
    usage = json.loads(usage_path.read_text(encoding="utf-8"))
    assert usage["telephone_calls.never"]["use_count"] == 1


def test_select_tolerates_malformed_usage_file(tmp_path):
    catalog_path = tmp_path / "catalog.json"
    catalog_path.write_text(json.dumps(_catalog()), encoding="utf-8")
    (tmp_path / plida_scenarios.USAGE_FILENAME).write_text("{bad-json", encoding="utf-8")

    result = plida_scenarios.select_and_record_scenario(
        "telephone_calls",
        str(tmp_path),
        catalog_path=str(catalog_path),
        rng=random.Random(1),
    )

    assert result["topic"].startswith("Telephone calls: ")


def test_select_rejects_empty_subcategory_list(tmp_path):
    catalog_path = tmp_path / "catalog.json"
    catalog_path.write_text(json.dumps(_catalog([])), encoding="utf-8")

    with pytest.raises(plida_scenarios.PlidaScenarioError, match="catalog invalid"):
        plida_scenarios.select_and_record_scenario(
            "telephone_calls",
            str(tmp_path),
            catalog_path=str(catalog_path),
        )
