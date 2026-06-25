"""B1 production classification and category normalization.

The curriculum is a scenario/function map, not a closed vocabulary list.
These rules are lightweight priors for saved user words so Produce can decide
whether a lexical unit belongs in B1 production practice and which scenario
category should frame it.
"""

from __future__ import annotations

import datetime
import re
from typing import Any

B1_PRIORITY_SOURCE = "b1_classifier:scenario-function-priors:2026-05-05"
MANUAL_PRIORITY_SOURCE = "capture_webapp:manual_override"
SECOND_PASS_PRIORITY_SOURCE = "b1_second_pass:scenario-llm"
B1_AUDIT_SOURCE = "dry_run:b1_primer_alignment"
B1_CLASSIFICATION_BASIS = (
    "translation_helper/prompts/b1_primer.md §13 and §18: B1_core requires "
    "high exam frequency, essential communicative function, everyday scenario fit, "
    "and simple production under pressure; B1_plus is useful stretch language; "
    "B1_NA is malformed, typo-like, too specialized, or not a reusable B1 production unit."
)

PRIORITY_CORE = "B1_CORE"
PRIORITY_PLUS = "B1_PLUS"
PRIORITY_NA = "B1_NA"

CATEGORY_ALIASES = {
    "personal_life": "daily_routine",
    "travel_and_transport": "travel_logistics",
    "food_and_dining": "food_and_restaurants",
    "shopping_and_services": "shopping",
    "health": "health_and_body",
    "free_time_and_social": "opinions_and_preferences",
    "environment_and_society": "opinions_and_preferences",
    "functional_language": "opinions_and_preferences",
    "actions_and_verbs": "daily_routine",
    "basic_verbs": "daily_routine",
    "common_verbs": "daily_routine",
    "food": "food_and_restaurants",
    "health": "health_and_body",
    "problems": "problems_and_solutions",
    "travel": "travel_logistics",
    "travel_and_transportation": "travel_logistics",
    "transportation": "travel_logistics",
    "work": "work_and_study",
}

VALID_B1_CATEGORIES = {
    "daily_routine",
    "family_and_relationships",
    "food_and_restaurants",
    # `future_plans` covers intentions/goals; `making_plans` covers arranging,
    # rescheduling, accepting, or declining concrete appointments.
    "future_plans",
    "health_and_body",
    "making_plans",
    "opinions_and_preferences",
    "past_experiences",
    "problems_and_solutions",
    "shopping",
    "travel_logistics",
    "uncategorized",
    "work_and_study",
}

CORE_RULES = [
    {
        "category": "daily_routine",
        "subcategory": "routine_identity_home",
        "terms": [
            "appena",
            "appunto",
            "intorno",
            "ognuno",
            "piuttosto",
            "trascorrere",
            "salutare",
            "riescere",
            "riuscire",
            "smettere",
            "alle 14 circa",
            "parlare",
            "dire",
            "chiedere",
            "fare",
        ],
        "reason": "Common B1 daily-life, time, discourse, and habit language.",
    },
    {
        "category": "health_and_body",
        "subcategory": "symptoms_care_body",
        "terms": ["cura", "schiena", "febbre", "medico", "mi fa male"],
        "reason": "Health/body vocabulary is a recurring B1 service scenario.",
    },
    {
        "category": "work_and_study",
        "subcategory": "work_documents_meetings",
        "terms": [
            "foglio",
            "impiegati",
            "responsabile",
            "discutere",
            "interrompere",
            "consegna",
        ],
        "reason": "Work, study, documents, and service interactions are core B1 domains.",
    },
    {
        "category": "opinions_and_preferences",
        "subcategory": "opinions_connectors",
        "terms": ["anzi", "secondo me", "però", "quindi", "invece", "vorrei"],
        "reason": "Connectors and opinion language are must-master B1 glue.",
    },
    {
        "category": "making_plans",
        "subcategory": "appointments_and_arrangements",
        "terms": ["appuntamento", "incontro", "riunione", "prenotazione"],
        "reason": "Arranging appointments and meetings is core B1 planning language.",
    },
    {
        "category": "travel_logistics",
        "subcategory": "transport_accommodation_problems",
        "terms": [
            "treno",
            "autobus",
            "volo",
            "stazione",
            "aeroporto",
            "hotel",
            "partire",
            "arrivare",
            "prenotare",
            "viaggiare",
            "ritardo",
            "biglietto",
        ],
        "reason": "Travel and service-problem vocabulary is a high-frequency B1 domain.",
    },
    {
        "category": "food_and_restaurants",
        "subcategory": "ordering_food_restaurants",
        "terms": [
            "pasta",
            "acqua",
            "carne",
            "pesce",
            "verdura",
            "dolce",
            "mangiare",
            "bere",
            "cucinare",
            "ordinare",
            "conto",
            "menu",
        ],
        "reason": "Food and restaurant requests are common B1 situations.",
    },
    {
        "category": "shopping",
        "subcategory": "prices_payments_sizes",
        "terms": ["negozio", "prezzo", "sconto", "taglia", "comprare", "pagare", "provare"],
        "reason": "Shopping and service transactions are practical B1 role-play scenarios.",
    },
]

PLUS_RULES = [
    {
        "category": "daily_routine",
        "subcategory": "home_description",
        "terms": [
            "affacciare",
            "angolino",
            "arredare",
            "soffice",
            "sorriso",
            "un tappeto",
        ],
        "reason": "Useful home/description language, but more specific than core B1.",
    },
    {
        "category": "work_and_study",
        "subcategory": "formal_work_study",
        "terms": [
            "accrescere",
            "concludere",
            "correggere",
            "reparto",
            "rivolgere",
            "sbrigare",
        ],
        "reason": "Useful formal work/study/admin language suitable as B1 stretch.",
    },
    {
        "category": "problems_and_solutions",
        "subcategory": "problems_accidents_emotions",
        "terms": [
            "accorrere",
            "colmo",
            "corraggio",
            "coraggio",
            "gridare",
            "improvviso",
            "rovinare",
            "sbattere",
            "stupito",
            "urlare",
        ],
        "reason": "Good problem/narrative language, usually stretch rather than core.",
    },
    {
        "category": "opinions_and_preferences",
        "subcategory": "feelings_style_hypothesis",
        "terms": [
            "fuori moda",
            "geloso",
            "godere",
            "piacevole",
            "raffinate",
            "supporre",
        ],
        "reason": "Useful opinion/emotion/style language beyond the safest B1 core.",
    },
    {
        "category": "travel_logistics",
        "subcategory": "travel_location_seasons",
        "terms": ["estive", "raggiungere", "sponda"],
        "reason": "Useful travel/location/season language, but not must-master.",
    },
    {
        "category": "family_and_relationships",
        "subcategory": "people_relationships",
        "terms": ["mezza età", "le fa vedere", "suona il campanello"],
        "reason": "Plausible home/family scene language, but phrase-shaped or specific.",
    },
]

NA_TERMS = {
    "balbettare",
    "bufo omini",
    "menubrio",
    "pacca affetuosa",
    "rotondetta",
    "sospirare",
    "strillare",
    "stupore",
    "tenuti in perfetto ordine",
    "ti che la pagherai",
    "volge lo sguardo",
}


def normalize_category(category: str | None) -> str:
    if not category:
        return "uncategorized"
    category_key = str(category).strip().lower().replace("-", "_").replace(" ", "_")
    normalized = CATEGORY_ALIASES.get(category_key, category_key)
    return normalized if normalized in VALID_B1_CATEGORIES else "uncategorized"


def classify_entry(
    entry: dict[str, Any],
    *,
    force_reclassify: bool = False,
) -> dict[str, Any]:
    """Classify a saved word as B1_CORE, B1_PLUS, or B1_NA.

    This is deliberately descriptive and heuristic. Unknown words default to
    B1_NA until user review or stronger scenario evidence says otherwise.
    """
    existing = entry.get("b1_metadata") or {}
    if (
        not force_reclassify
        and existing.get("priority") in {PRIORITY_CORE, PRIORITY_PLUS, PRIORITY_NA}
    ):
        return _normalize_metadata(existing)

    original_texts = entry.get("original_texts") or []
    if isinstance(original_texts, str):
        original_texts = [original_texts]
    if not isinstance(original_texts, list):
        original_texts = []
    blob = _text_blob(
        entry.get("canonical_key"),
        entry.get("translation"),
        entry.get("original_text"),
        " ".join(original_texts),
    )

    reviewed_at = datetime.datetime.now(datetime.timezone.utc).isoformat()
    canonical = str(entry.get("canonical_key") or entry.get("original_text") or "")
    if canonical.lower().strip() in NA_TERMS:
        return _metadata(
            priority=PRIORITY_NA,
            category="uncategorized",
            subcategory="not_applicable",
            frequency=0,
            confidence=0.9,
            reason=(
                "B1 primer alignment: calibrated as B1_NA because this is not a "
                "reusable, high-frequency exam production unit."
            ),
            reviewed_at=reviewed_at,
        )

    for priority, rules in ((PRIORITY_CORE, CORE_RULES), (PRIORITY_PLUS, PLUS_RULES)):
        best_rule, matches = _best_rule(blob, rules)
        if best_rule:
            frequency = 5 if priority == PRIORITY_CORE else 3
            confidence = min(0.96, 0.66 + 0.08 * len(matches))
            return _metadata(
                priority=priority,
                category=best_rule["category"],
                subcategory=best_rule["subcategory"],
                frequency=frequency,
                confidence=confidence,
                reason=f"{best_rule['reason']} Matched: {', '.join(matches[:4])}.",
                reviewed_at=reviewed_at,
            )

    return _metadata(
        priority=PRIORITY_NA,
        category="uncategorized",
        subcategory="not_applicable",
        frequency=0,
        confidence=0.55,
        reason=(
            "B1 primer alignment: does not show strong evidence of high exam frequency, "
            "essential communicative function, everyday scenario fit, and simple "
            "production under pressure."
        ),
        reviewed_at=reviewed_at,
    )


def apply_metadata_to_entry(entry: dict[str, Any], metadata: dict[str, Any]) -> dict[str, Any]:
    """Copy B1 metadata to both nested metadata and top-level Produce fields."""
    normalized = _normalize_metadata(metadata)
    existing_metadata = entry.get("b1_metadata") or {}
    entry["b1_metadata"] = {**existing_metadata, **normalized}
    entry["priority"] = normalized["priority"]
    entry["b1_category"] = normalized["b1_category"]
    entry["b1_exam_priority"] = normalized["b1_exam_priority"]
    entry["b1_subcategory"] = normalized.get("b1_subcategory", "")
    entry["b1_difficulty_tag"] = normalized.get("b1_difficulty_tag", normalized["priority"])
    entry["b1_exam_frequency"] = normalized.get("b1_exam_frequency", 0)
    entry["b1_priority_reason"] = normalized.get("b1_priority_reason", "")
    entry["b1_priority_confidence"] = normalized.get("b1_priority_confidence", 0.0)
    entry["b1_priority_source"] = normalized.get("b1_priority_source", B1_PRIORITY_SOURCE)
    entry["b1_priority_reviewed_at"] = normalized.get("b1_priority_reviewed_at")
    if entry["priority"] == PRIORITY_NA:
        production_srs = entry.get("production_srs") or {}
        entry["production_srs"] = production_srs
        if production_srs.get("status") in (None, "new"):
            production_srs["status"] = "deferred"
    else:
        production_srs = entry.get("production_srs") or {}
        entry["production_srs"] = production_srs
        if production_srs.get("status") == "deferred":
            production_srs["status"] = "new"
    return entry


def ensure_entry_classified(entry: dict[str, Any]) -> dict[str, Any]:
    priority = entry.get("priority")
    category = entry.get("b1_category")
    if priority in {PRIORITY_CORE, PRIORITY_PLUS, PRIORITY_NA} and category:
        entry["b1_category"] = normalize_category(category)
        return entry
    metadata = entry.get("b1_metadata")
    if isinstance(metadata, dict) and metadata:
        return apply_metadata_to_entry(entry, metadata)
    return apply_metadata_to_entry(entry, classify_entry(entry))


def needs_second_pass(entry: dict[str, Any]) -> bool:
    """Return True for low-confidence heuristic NA entries worth LLM review."""
    metadata = entry.get("b1_metadata") or {}
    source = entry.get("b1_priority_source") or metadata.get("b1_priority_source", "")
    priority = entry.get("priority") or metadata.get("priority")
    confidence = entry.get("b1_priority_confidence", metadata.get("b1_priority_confidence", 0.0))
    try:
        confidence_value = float(confidence or 0.0)
    except (TypeError, ValueError):
        confidence_value = 0.0
    if source == MANUAL_PRIORITY_SOURCE:
        return False
    if priority != PRIORITY_NA:
        return False
    if entry.get("b1_second_pass_status") == "pending":
        return False
    return confidence_value <= 0.6


def classify_word(
    word: dict[str, Any],
    *,
    force_reclassify: bool = False,
) -> dict[str, Any]:
    metadata = classify_entry(
        word,
        force_reclassify=force_reclassify,
    )
    return {
        "canonical_key": word.get("canonical_key", ""),
        "translation": word.get("translation", ""),
        "tags": word.get("tags", []),
        "b1_metadata": metadata,
    }


def audit_word(word: dict[str, Any]) -> dict[str, Any]:
    """Return a dry-run B1 classification comparison without mutating the word."""
    current = _normalize_metadata(word.get("b1_metadata") or {})
    proposed = classify_entry(
        word,
        force_reclassify=True,
    )
    return {
        "canonical_key": word.get("canonical_key", ""),
        "italian": word.get("italian_text") or word.get("original_text") or word.get("canonical_key", ""),
        "translation": word.get("translation", ""),
        "tags": word.get("tags", []),
        "current_priority": current["priority"],
        "current_category": current["b1_category"],
        "current_source": current.get("b1_priority_source", ""),
        "audit_source": B1_AUDIT_SOURCE,
        "proposed_priority": proposed["priority"],
        "proposed_category": proposed["b1_category"],
        "proposed_confidence": proposed.get("b1_priority_confidence", 0.0),
        "proposed_justification": proposed.get("b1_priority_reason", ""),
        "alignment_basis": B1_CLASSIFICATION_BASIS,
        "changed": (
            current["priority"] != proposed["priority"]
            or current["b1_category"] != proposed["b1_category"]
        ),
    }


def normalize_metadata(metadata: dict[str, Any]) -> dict[str, Any]:
    """Public wrapper for normalizing external/manual classifier metadata."""
    return _normalize_metadata(metadata)


def _normalize_priority_label(value: Any) -> str | None:
    label = str(value or "").strip().upper()
    if not label:
        return None
    label = re.sub(r"[\s-]+", "_", label)
    aliases = {
        "A2": PRIORITY_CORE,
        "CORE": PRIORITY_CORE,
        "B1CORE": PRIORITY_CORE,
        "B1_CORE": PRIORITY_CORE,
        "PLUS": PRIORITY_PLUS,
        "B1PLUS": PRIORITY_PLUS,
        "B1_PLUS": PRIORITY_PLUS,
        "NA": PRIORITY_NA,
        "N_A": PRIORITY_NA,
        "B1NA": PRIORITY_NA,
        "B1_NA": PRIORITY_NA,
    }
    return aliases.get(label)


def _normalize_metadata(metadata: dict[str, Any]) -> dict[str, Any]:
    priority = _normalize_priority_label(metadata.get("priority"))
    if not priority:
        difficulty = str(metadata.get("b1_difficulty_tag") or "").upper()
        if metadata.get("b1_exam_priority"):
            priority = PRIORITY_CORE if "CORE" in difficulty else PRIORITY_PLUS
        else:
            priority = PRIORITY_NA
    category = normalize_category(metadata.get("b1_category"))
    return {
        "priority": priority,
        "b1_exam_priority": priority in {PRIORITY_CORE, PRIORITY_PLUS},
        "b1_category": category,
        "b1_subcategory": metadata.get("b1_subcategory", ""),
        "b1_difficulty_tag": _normalize_priority_label(metadata.get("b1_difficulty_tag"))
        or priority,
        "b1_exam_frequency": metadata.get("b1_exam_frequency", 5 if priority == PRIORITY_CORE else 3 if priority == PRIORITY_PLUS else 0),
        "b1_priority_reason": metadata.get("b1_priority_reason", ""),
        "b1_priority_confidence": metadata.get("b1_priority_confidence", 0.0),
        "b1_priority_source": metadata.get("b1_priority_source", B1_PRIORITY_SOURCE),
        "b1_priority_reviewed_at": metadata.get("b1_priority_reviewed_at"),
    }


def _metadata(
    *,
    priority: str,
    category: str,
    subcategory: str,
    frequency: int,
    confidence: float,
    reason: str,
    reviewed_at: str,
) -> dict[str, Any]:
    return {
        "priority": priority,
        "b1_exam_priority": priority in {PRIORITY_CORE, PRIORITY_PLUS},
        "b1_category": normalize_category(category),
        "b1_subcategory": subcategory,
        "b1_difficulty_tag": priority,
        "b1_exam_frequency": frequency,
        "b1_priority_reason": reason,
        "b1_priority_confidence": round(confidence, 2),
        "b1_priority_source": B1_PRIORITY_SOURCE,
        "b1_priority_reviewed_at": reviewed_at,
    }


def _text_blob(*values: object) -> str:
    return " ".join(str(value or "").lower() for value in values)


def _term_matches(blob: str, term: str) -> bool:
    term = term.lower()
    if " " in term or "'" in term or "’" in term:
        return term in blob
    return bool(re.search(rf"(^|[^a-zàèéìòù]){re.escape(term)}([^a-zàèéìòù]|$)", blob))


def _best_rule(blob: str, rules: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, list[str]]:
    best_rule = None
    best_matches: list[str] = []
    for rule in rules:
        matches = [term for term in rule["terms"] if _term_matches(blob, term)]
        if len(matches) > len(best_matches):
            best_rule = rule
            best_matches = matches
    return best_rule, best_matches
