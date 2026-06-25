"""Shared OpenAI-backed generation for production practice content.

This module is the single default generator for individual production assets,
cluster prompts, and Reading Boost payloads. Test code can inject fake payloads
by monkeypatching these functions; production defaults should never emit stub
or placeholder practice content.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import llm_usage
from openai import OpenAI

DEFAULT_MODEL = "gpt-4o"
PRODUCTION_CONTENT_SCHEMA_VERSION = "b1_closed_variations_v2"
STUB_MARKERS = (
    "[STUB",
    "Replace this stub",
    "Io uso ",
    "Say '",
    "Use these words:",
)
VAGUE_PROMPT_MARKERS = (
    "describe what",
    "explain what",
    "express a",
    "talk about",
    "tell me about",
    "what you will do",
    "what you would do",
)
OVERCOMPLEX_MARKERS = (
    "tutto quello che",
    "ciò che",
)
MAX_TARGET_WORDS_PER_CUE = 3

MIN_VARIATIONS = 3
DEFAULT_ACTIVE_TENSES = ["presente", "passato prossimo", "imperfetto"]
PERSON_VARIATION_TARGETS = [
    "1st_person_singular",
    "3rd_person_singular",
    "1st_person_plural_or_polite",
]


def _base_dir() -> Path:
    return Path(__file__).resolve().parent


def _load_text(path: Path, limit: int | None = None) -> str:
    text = path.read_text(encoding="utf-8")
    if limit is not None and len(text) > limit:
        return text[:limit]
    return text


def _load_curriculum() -> dict[str, Any]:
    path = _base_dir() / "b1_curriculum.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _category_context(curriculum: dict[str, Any], category_id: str | None) -> dict[str, Any] | None:
    if not category_id:
        return None
    for category in curriculum.get("categories", []):
        if isinstance(category, dict) and category.get("category_id") == category_id:
            return category
    return None


def _primer_excerpt() -> str:
    path = _base_dir() / "prompts" / "b1_primer.md"
    try:
        return _load_text(path, limit=8000)
    except OSError:
        return ""


def _call_openai_json(instructions: str, prompt: str) -> dict[str, Any]:
    client = OpenAI()
    response = llm_usage.logged_responses(
        client,
        feature="production_card_assets",
        provider="openai",
        model=os.environ.get("PRODUCTION_CONTENT_MODEL", DEFAULT_MODEL),
        instructions=instructions,
        input=prompt,
        text={"format": {"type": "json_object"}},
    )
    try:
        payload = json.loads(response.output_text)
    except json.JSONDecodeError as exc:
        raise ValueError("OpenAI production content response was not valid JSON") from exc
    if not isinstance(payload, dict):
        raise ValueError("OpenAI production content response must be a JSON object")
    return payload


def _walk_strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        strings: list[str] = []
        for child in value.values():
            strings.extend(_walk_strings(child))
        return strings
    if isinstance(value, list):
        strings = []
        for child in value:
            strings.extend(_walk_strings(child))
        return strings
    return []


def validate_no_stub_markers(payload: dict[str, Any]) -> None:
    """Reject placeholder text before it can reach the user."""
    for text in _walk_strings(payload):
        if any(marker in text for marker in STUB_MARKERS):
            raise ValueError(f"Generated content contains placeholder marker: {text[:80]}")


def has_current_schema_version(payload: Any) -> bool:
    return (
        isinstance(payload, dict)
        and payload.get("schema_version") == PRODUCTION_CONTENT_SCHEMA_VERSION
    )


def _validate_specific_english_cue(prompt_en: Any) -> None:
    if not isinstance(prompt_en, str) or not prompt_en.strip():
        raise ValueError("prompt_en must be a non-empty string")
    lower = prompt_en.strip().casefold()
    cue_body = lower
    for prefix in ("now say:", "now say", "say that", "say:"):
        if cue_body.startswith(prefix):
            cue_body = cue_body[len(prefix) :].lstrip(" :")
            break
    if any(
        lower.startswith(marker) or cue_body.startswith(marker)
        for marker in VAGUE_PROMPT_MARKERS
    ):
        raise ValueError(f"prompt_en is too open-ended: {prompt_en[:80]}")
    if not (
        lower.startswith("say that")
        or lower.startswith("say:")
        or lower.startswith("now say")
    ):
        raise ValueError(f"prompt_en must be a closed 'Say...' cue: {prompt_en[:80]}")


def _validate_b1_complexity_text(value: Any, field: str) -> None:
    if not isinstance(value, str):
        return
    lower = value.casefold()
    if any(marker in lower for marker in OVERCOMPLEX_MARKERS):
        raise ValueError(f"{field} contains over-complex B1 structure: {value[:80]}")


def _validate_target_words(value: Any) -> None:
    if value is None:
        return
    if not isinstance(value, list) or not all(isinstance(item, str) and item for item in value):
        raise ValueError("target_words must be a list of non-empty strings")
    if len(value) > MAX_TARGET_WORDS_PER_CUE:
        raise ValueError(
            f"target_words must contain at most {MAX_TARGET_WORDS_PER_CUE} words"
        )


def validate_production_assets(payload: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalize individual production asset payloads."""
    validate_no_stub_markers(payload)
    if not has_current_schema_version(payload):
        raise ValueError("production assets have stale schema_version")
    required = ("anchor_sentence_it", "anchor_sentence_en", "variations")
    missing = [field for field in required if field not in payload]
    if missing:
        raise ValueError(f"production assets missing fields: {missing}")
    if not isinstance(payload["anchor_sentence_it"], str) or not payload["anchor_sentence_it"]:
        raise ValueError("anchor_sentence_it must be a non-empty string")
    if not isinstance(payload["anchor_sentence_en"], str) or not payload["anchor_sentence_en"]:
        raise ValueError("anchor_sentence_en must be a non-empty string")
    _validate_b1_complexity_text(payload["anchor_sentence_it"], "anchor_sentence_it")
    if not isinstance(payload["variations"], list) or len(payload["variations"]) < MIN_VARIATIONS:
        raise ValueError(f"variations must contain at least {MIN_VARIATIONS} items")
    for variation in payload["variations"]:
        if not isinstance(variation, dict):
            raise ValueError("each variation must be an object")
        _validate_specific_english_cue(variation.get("prompt_en"))
        if not variation.get("target_it"):
            raise ValueError("each variation needs target_it")
        _validate_b1_complexity_text(variation.get("target_it"), "target_it")
        _validate_target_words(variation.get("target_words"))
        if not variation.get("tense"):
            raise ValueError("each variation needs a tense")
        if not variation.get("person"):
            raise ValueError("each variation needs a person")
    payload.setdefault("b1_category", "general")
    payload.setdefault("scenario_tags", [])
    payload.setdefault("difficulty", "medium")
    payload.setdefault("priority_score", 0.5)
    return payload


def validate_cluster_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Validate cluster or Reading Boost payload shape."""
    validate_no_stub_markers(payload)
    if not has_current_schema_version(payload):
        raise ValueError("cluster payload has stale schema_version")
    cluster_type = payload.get("cluster_type")
    if cluster_type == "reading_boost":
        required = ("reading", "comprehension", "production_followup", "gloss")
        missing = [field for field in required if field not in payload]
        if missing:
            raise ValueError(f"reading boost payload missing fields: {missing}")
        followup = payload.get("production_followup")
        if followup is None:
            raise ValueError("reading boost followup must be an object")
        if not isinstance(followup, dict):
            raise ValueError("reading boost followup must be an object")
        _validate_specific_english_cue(followup.get("prompt_en"))
        if not followup.get("target_it"):
            raise ValueError("reading boost followup needs target_it")
        _validate_b1_complexity_text(followup.get("target_it"), "target_it")
        return payload
    prompts = payload.get("prompts")
    if not isinstance(prompts, list) or not prompts:
        raise ValueError("cluster payload must include a non-empty prompts list")
    for prompt in prompts:
        if not isinstance(prompt, dict) or not prompt.get("prompt_en"):
            raise ValueError("each cluster prompt needs prompt_en")
        _validate_specific_english_cue(prompt.get("prompt_en"))
        if not prompt.get("target_it"):
            raise ValueError("each cluster prompt needs target_it")
        _validate_b1_complexity_text(prompt.get("target_it"), "target_it")
        target_words = (
            prompt["target_words"] if "target_words" in prompt else payload.get("target_words")
        )
        _validate_target_words(target_words)
        if cluster_type == "scenario" and not (prompt.get("scenario") or payload.get("scenario")):
            raise ValueError("scenario cluster prompts need scenario context")
    return payload


def validate_cluster_payload_for_request(
    payload: dict[str, Any],
    *,
    cluster_type: str,
    target_words: list[str] | None = None,
) -> dict[str, Any]:
    """Validate cluster payload using request context when cached data is sparse."""
    normalized = dict(payload)
    normalized.setdefault("cluster_type", cluster_type)
    if target_words is not None:
        normalized.setdefault("target_words", target_words)
    return validate_cluster_payload(normalized)


def generate_production_assets(
    entry: dict[str, Any],
    settings: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Generate production assets for one lexical unit with OpenAI."""
    key = entry.get("canonical_key", "")
    translation = entry.get("translation", "")
    curriculum = _load_curriculum()
    category_id = entry.get("b1_category") or entry.get("cluster_id")
    category_context = _category_context(curriculum, category_id)
    active_tenses = _active_tenses(settings)
    instructions = (
        "You create concise Italian B1 production practice assets. The B1 "
        "curriculum is a scenario/function description, not a closed vocabulary "
        "list: use the learner's target word, and add only natural supporting "
        "words that fit the described B1 scenario. Generate practical sentences "
        "a learner could say in an exam, public office, family, work, travel, "
        "health, shopping, restaurant, plans, opinion, past-experience, or "
        "future-plan situation. Respect active_tenses exactly where possible. "
        "For variations, keep the same communicative idea but change tense and "
        "person/conjugation (io, lui/lei, noi or polite Lei). Default to B1_CORE "
        "supporting language; B1_PLUS words require a simpler B1_CORE paraphrase "
        "frame. Return only JSON. Do not emit placeholders, generic filler, or "
        "instructions to replace content."
    )
    prompt = json.dumps(
        {
            "task": "production_assets",
            "output_contract": "Return exactly one JSON object matching required_schema.",
            "word": key,
            "translation": translation,
            "existing_entry": entry,
            "settings": settings or {},
            "active_tenses": active_tenses,
            "person_variation_targets": PERSON_VARIATION_TARGETS,
            "b1_category_context": category_context,
            "curriculum": curriculum,
            "b1_primer_excerpt": _primer_excerpt(),
            "required_schema": {
                "schema_version": PRODUCTION_CONTENT_SCHEMA_VERSION,
                "anchor_sentence_it": "Italian sentence using the word naturally",
                "anchor_sentence_en": "English translation",
                "variations": [
                    {
                        "type": "variation",
                        "prompt_en": "English production cue",
                        "target_it": "One acceptable Italian answer",
                        "tense": "one active tense used in target_it",
                        "person": (
                            "1st_person_singular|3rd_person_singular|"
                            "1st_person_plural_or_polite"
                        ),
                        "target_words": [key],
                    }
                ],
                "b1_category": category_id or "curriculum category id",
                "scenario_tags": ["short tags"],
                "difficulty": "B1_CORE|B1_PLUS",
                "priority_score": 0.0,
            },
            "hard_constraints": [
                f"Set schema_version to {PRODUCTION_CONTENT_SCHEMA_VERSION!r}.",
                f"Return at least {MIN_VARIATIONS} variations.",
                "Every variation must include tense and person.",
                "Use active_tenses for tense variation; do not invent unrelated grammar.",
                "Do not reveal Italian before the app asks the learner to produce it.",
                "Use closed English prompts and Italian targets.",
                "Every variation prompt_en must start with 'Now say...', 'Say that...', or 'Say:'.",
                "Avoid vague prompts like 'Describe what...', 'Explain what...', and 'Express a scenario...'.",
                "The base anchor and variations should be practical B1 sentences, not grammar puzzles.",
                (
                    "Make prompts specific enough to grade: include the key facts "
                    "the learner should express."
                ),
                "Keep each target sentence to one main idea; at most one short when/if/that clause.",
                "Avoid 'tutto quello che', 'ciò che', and nested relative clauses.",
            ],
        },
        ensure_ascii=False,
    )
    result = _call_openai_json(instructions, prompt)
    result["schema_version"] = PRODUCTION_CONTENT_SCHEMA_VERSION
    return validate_production_assets(result)


def generate_cluster_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Generate cluster or Reading Boost content with the shared OpenAI path."""
    curriculum = _load_curriculum()
    category_id = (payload.get("extra") or {}).get("category")
    category_context = _category_context(curriculum, category_id)
    active_tenses = _active_tenses(payload.get("extra") or payload)
    instructions = (
        "You create Italian B1 practice content from target words and curriculum "
        "context. The curriculum gives scenario/function guidance, not an "
        "exhaustive word list. Cluster words only when they naturally support "
        "the same B1 scenario/function. Use practical B1 exam situations and "
        "respect active_tenses. Scenario prompts should ask the learner to "
        "produce on demand with closed English cues, not open prompts. "
        "Return only JSON matching the requested schema. Do not emit placeholder "
        "or stub text."
    )
    prompt = json.dumps(
        {
            "task": "cluster_or_reading_boost",
            "output_contract": "Return exactly one JSON object matching the requested JSON schema.",
            "request": payload,
            "active_tenses": active_tenses,
            "person_variation_targets": PERSON_VARIATION_TARGETS,
            "b1_category_context": category_context,
            "curriculum": curriculum,
            "b1_primer_excerpt": _primer_excerpt(),
            "schemas": {
                "cluster": {
                    "cluster_type": payload.get("cluster_type", "production"),
                    "target_words": payload.get("target_words", []),
                    "prompts": [
                        {
                            "type": "scenario_production",
                            "scenario": "Concrete B1 situation that connects the target words",
                            "prompt_en": "Closed English cue starting with 'Say that...' or 'Now say...'",
                            "target_it": (
                                "One acceptable Italian answer using at least two "
                                "target words when natural"
                            ),
                            "tense": "one active tense used in target_it",
                            "person": (
                                "1st_person_singular|3rd_person_singular|"
                                "1st_person_plural_or_polite"
                            ),
                        }
                    ],
                },
                "reading_boost": {
                    "cluster_type": "reading_boost",
                    "target_words": payload.get("target_words", []),
                    "title": "Short title",
                    "reading": "B1 Italian passage",
                    "gloss": [{"it": "word", "en": "meaning"}],
                    "comprehension": [
                        {
                            "q": "English comprehension question",
                            "choices": ["A", "B"],
                            "answer_index": 0,
                        }
                    ],
                    "production_followup": {
                        "prompt_en": "Closed English cue starting with 'Say that...' or 'Now say...'",
                        "target_it": "Acceptable Italian answer",
                        "tense": "one active tense used in target_it",
                        "person": (
                            "1st_person_singular|3rd_person_singular|"
                            "1st_person_plural_or_polite"
                        ),
                    },
                },
            },
            "hard_constraints": [
                f"Set schema_version to {PRODUCTION_CONTENT_SCHEMA_VERSION!r}.",
                "Use target words that belong together in the same curriculum category.",
                "Use 2-3 target words in a cue when natural; never more than 3.",
                "Do not ask open-ended prompts like 'Describe what...', 'Explain what...', or 'What will you do...'.",
                "Use closed cues: 'Say that tomorrow you will taste the tortellini at the restaurant.'",
                (
                    "If supporting words are needed, choose B1_CORE-style everyday "
                    "words from scenario/function guidance."
                ),
                "Respect active_tenses and vary person/conjugation in prompts where possible.",
                "Keep each target sentence to one main idea; at most one short when/if/that clause.",
                "Avoid 'tutto quello che', 'ciò che', and nested relative clauses.",
                "Avoid literary, malformed, or niche phrase fragments as production targets.",
            ],
        },
        ensure_ascii=False,
    )
    result = _call_openai_json(instructions, prompt)
    result["schema_version"] = PRODUCTION_CONTENT_SCHEMA_VERSION
    return validate_cluster_payload(result)


def _active_tenses(settings: dict[str, Any] | None) -> list[str]:
    if not isinstance(settings, dict):
        return list(DEFAULT_ACTIVE_TENSES)
    raw = settings.get("active_tenses") or settings.get("tenses") or []
    if not isinstance(raw, list):
        return list(DEFAULT_ACTIVE_TENSES)
    tenses = [str(t).strip() for t in raw if str(t).strip()]
    return tenses or list(DEFAULT_ACTIVE_TENSES)
