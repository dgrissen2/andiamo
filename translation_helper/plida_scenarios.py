"""PLIDA B1 listening scenario catalog and usage rotation helpers."""

from __future__ import annotations

import datetime
import fcntl
import json
import os
import random
from contextlib import contextmanager
from typing import Any

CATALOG_PATH = os.path.join(os.path.dirname(__file__), "plida_scenario_catalog.json")
USAGE_FILENAME = "lesson_scenario_usage.json"
USAGE_LOCK_FILENAME = ".lesson_scenario_usage.lock"

REQUIRED_TOP_LEVEL_FIELDS = frozenset({"version", "categories"})
REQUIRED_CATEGORY_FIELDS = frozenset(
    {
        "category_id",
        "label",
        "tier",
        "description",
        "typical_language",
        "listening_targets",
        "subcategories",
    }
)
REQUIRED_SUBCATEGORY_FIELDS = frozenset(
    {
        "subcategory_id",
        "label",
        "scenario_prompt",
        "details",
        "typical_language",
        "listening_targets",
    }
)


class PlidaScenarioError(ValueError):
    """Raised when PLIDA scenario catalog data or selection input is invalid."""


def validate_catalog(data: dict[str, Any]) -> list[str]:
    """Validate the PLIDA scenario catalog shape."""
    errors: list[str] = []
    for field in REQUIRED_TOP_LEVEL_FIELDS:
        if field not in data:
            errors.append(f"missing top-level field: {field}")

    categories = data.get("categories")
    if not isinstance(categories, list):
        errors.append("categories must be a list")
        return errors
    if not categories:
        errors.append("categories must not be empty")

    category_ids: set[str] = set()
    subcategory_ids: set[str] = set()
    for cat_index, category in enumerate(categories):
        if not isinstance(category, dict):
            errors.append(f"categories[{cat_index}] must be an object")
            continue
        for field in REQUIRED_CATEGORY_FIELDS:
            if field not in category:
                errors.append(f"categories[{cat_index}] missing field: {field}")

        category_id = _clean_string(category.get("category_id"))
        if not category_id:
            errors.append(f"categories[{cat_index}] has empty category_id")
        elif category_id in category_ids:
            errors.append(f"duplicate category_id: {category_id}")
        else:
            category_ids.add(category_id)

        for list_field in ("typical_language", "listening_targets"):
            if not isinstance(category.get(list_field), list):
                errors.append(f"categories[{cat_index}].{list_field} must be a list")

        subcategories = category.get("subcategories")
        if not isinstance(subcategories, list):
            errors.append(f"categories[{cat_index}].subcategories must be a list")
            continue
        if not subcategories:
            errors.append(f"categories[{cat_index}].subcategories must not be empty")

        for sub_index, subcategory in enumerate(subcategories):
            _validate_subcategory(
                errors,
                subcategory,
                cat_index,
                sub_index,
                subcategory_ids,
            )

    return errors


def _validate_subcategory(
    errors: list[str],
    subcategory: Any,
    cat_index: int,
    sub_index: int,
    seen_ids: set[str],
) -> None:
    if not isinstance(subcategory, dict):
        errors.append(f"categories[{cat_index}].subcategories[{sub_index}] must be an object")
        return
    for field in REQUIRED_SUBCATEGORY_FIELDS:
        if field not in subcategory:
            errors.append(
                f"categories[{cat_index}].subcategories[{sub_index}] missing field: {field}"
            )

    subcategory_id = _clean_string(subcategory.get("subcategory_id"))
    if not subcategory_id:
        errors.append(
            f"categories[{cat_index}].subcategories[{sub_index}] has empty subcategory_id"
        )
    elif subcategory_id in seen_ids:
        errors.append(f"duplicate subcategory_id: {subcategory_id}")
    else:
        seen_ids.add(subcategory_id)

    for list_field in ("typical_language", "listening_targets"):
        if not isinstance(subcategory.get(list_field), list):
            errors.append(
                f"categories[{cat_index}].subcategories[{sub_index}].{list_field} must be a list"
            )


def load_catalog(path: str | None = None) -> dict[str, Any]:
    """Load and validate the PLIDA scenario catalog."""
    catalog_path = path or CATALOG_PATH
    with open(catalog_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    errors = validate_catalog(data)
    if errors:
        raise PlidaScenarioError(f"PLIDA scenario catalog invalid: {'; '.join(errors)}")
    return data


def list_category_summaries(catalog: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Return safe parent-category metadata for app dropdowns."""
    data = catalog or load_catalog()
    summaries = []
    for category in data.get("categories", []):
        summaries.append(
            {
                "category_id": category["category_id"],
                "label": category["label"],
                "tier": category["tier"],
                "description": category["description"],
                "subcategory_count": len(category.get("subcategories") or []),
            }
        )
    return summaries


def select_and_record_scenario(
    category_id: str,
    data_dir: str,
    catalog_path: str | None = None,
    rng: random.Random | None = None,
    now: datetime.datetime | None = None,
) -> dict[str, Any]:
    """Select a least-recent PLIDA subscenario and record its usage atomically."""
    category_id = _clean_string(category_id)
    if not category_id:
        raise PlidaScenarioError("plida_scenario_category_id is required")

    catalog = load_catalog(catalog_path)
    category = _get_category(catalog, category_id)
    if category is None:
        raise PlidaScenarioError(f"Unknown PLIDA scenario category: {category_id}")

    subcategories = category.get("subcategories") or []
    if not subcategories:
        raise PlidaScenarioError(f"PLIDA scenario category has no subcategories: {category_id}")

    os.makedirs(data_dir, exist_ok=True)
    usage_path = os.path.join(data_dir, USAGE_FILENAME)
    lock_path = os.path.join(data_dir, USAGE_LOCK_FILENAME)
    chooser = rng or random
    selected_at = _iso_timestamp(now)

    with _usage_lock(lock_path):
        usage = _load_usage(usage_path)
        subcategory = _select_subcategory(subcategories, usage, chooser)
        usage[subcategory["subcategory_id"]] = {
            "category_id": category["category_id"],
            "subcategory_label": subcategory["label"],
            "last_used_at": selected_at,
            "use_count": int(usage.get(subcategory["subcategory_id"], {}).get("use_count", 0)) + 1,
        }
        _write_usage(usage_path, usage)

    return build_generation_seed(category, subcategory)


def build_generation_seed(category: dict[str, Any], subcategory: dict[str, Any]) -> dict[str, Any]:
    """Build resolved topic, prompt description, and stable metadata."""
    topic = f"{category['label']}: {subcategory['label']}"
    description = "\n".join(
        [
            "PLIDA B1 listening scenario seed.",
            f"Parent category: {category['label']} ({category['tier']}).",
            f"Category focus: {category['description']}",
            f"Selected subscenario: {subcategory['scenario_prompt']}",
            f"Concrete details to include: {subcategory['details']}",
            "Typical language to include naturally: "
            + "; ".join(_strings(subcategory.get("typical_language"))),
            "Listening comprehension targets to test: "
            + "; ".join(_strings(subcategory.get("listening_targets"))),
            "Make one key answer depend on a sentence near the end of the recording.",
        ]
    )
    return {
        "topic": topic,
        "description": description,
        "plida_scenario_seed": {
            "source": "plida_scenario_catalog",
            "category_id": category["category_id"],
            "category_label": category["label"],
            "tier": category["tier"],
            "subcategory_id": subcategory["subcategory_id"],
            "subcategory_label": subcategory["label"],
            "scenario_prompt": subcategory["scenario_prompt"],
            "listening_targets": _strings(subcategory.get("listening_targets")),
            "typical_language": _strings(subcategory.get("typical_language")),
        },
    }


def _select_subcategory(
    subcategories: list[dict[str, Any]],
    usage: dict[str, Any],
    chooser,
) -> dict[str, Any]:
    never_used = [
        subcategory
        for subcategory in subcategories
        if subcategory["subcategory_id"] not in usage
    ]
    if never_used:
        return chooser.choice(never_used)

    sorted_subcategories = sorted(
        subcategories,
        key=lambda item: (
            str(usage.get(item["subcategory_id"], {}).get("last_used_at") or ""),
            int(usage.get(item["subcategory_id"], {}).get("use_count") or 0),
            item["subcategory_id"],
        ),
    )
    candidate_count = min(3, len(sorted_subcategories))
    return chooser.choice(sorted_subcategories[:candidate_count])


def _get_category(catalog: dict[str, Any], category_id: str) -> dict[str, Any] | None:
    for category in catalog.get("categories", []):
        if category.get("category_id") == category_id:
            return category
    return None


def _load_usage(path: str) -> dict[str, Any]:
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (json.JSONDecodeError, OSError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_usage(path: str, usage: dict[str, Any]) -> None:
    tmp_path = path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(usage, f, ensure_ascii=False, indent=2)
    os.replace(tmp_path, path)


@contextmanager
def _usage_lock(path: str):
    fd = open(path, "w")
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        fd.close()


def _iso_timestamp(now: datetime.datetime | None = None) -> str:
    value = now or datetime.datetime.now(datetime.timezone.utc)
    if value.tzinfo is None:
        value = value.replace(tzinfo=datetime.timezone.utc)
    return value.astimezone(datetime.timezone.utc).isoformat()


def _clean_string(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _strings(values: Any) -> list[str]:
    if not isinstance(values, list):
        return []
    return [str(value).strip() for value in values if str(value).strip()]
