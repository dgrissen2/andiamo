"""Request/result orchestration for ``/review/exercises``.

The Flask route owns HTTP concerns. This module owns the pure request normalization,
spec selection, and generation loop, with server helpers injected so the existing
validation and LLM behavior stay unchanged while ``server.py`` gets smaller.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ReviewExerciseRequest:
    data: dict
    trace_id: str
    client_trace_id: str
    debug: bool


@dataclass(frozen=True)
class ReviewExerciseBuildResult:
    body: dict
    keys: list[str]
    active_b1_priorities: list[str]
    tense_pool: list[str]


@dataclass(frozen=True)
class ReviewExerciseGenerationDeps:
    max_target_count: int
    default_target_count: int
    load_srs_store: Callable[[], dict]
    normalize_tenses: Callable[[Any], tuple[list[str], list[str], bool, bool]]
    normalize_b1_priorities: Callable[[Any], list[str]]
    load_mistake_stats: Callable[[list[str]], dict]
    load_curriculum: Callable[[], dict]
    compile_exercise_spec: Callable[[str, Any, dict, list[str], str | None], tuple[Any, Any]]
    is_conjugation_spec: Callable[[Any], bool]
    required_tense_quota: Callable[[list[str], int], list[str]]
    assign_preposition_slot_targets: Callable[[list[Any], int], None]
    assign_conjugation_blank_targets: Callable[[list[Any], int, list[str]], None]
    build_prompt: Callable[[list[tuple[str, float]], dict], str]
    generate_for_spec: Callable[..., tuple[dict | None, Any, list[dict]]]
    logger: Any


def _skip_dict(skip: Any) -> dict:
    if hasattr(skip, "as_dict"):
        return skip.as_dict()
    if isinstance(skip, dict):
        return skip
    return {}


def build_review_exercises(
    request: ReviewExerciseRequest,
    deps: ReviewExerciseGenerationDeps,
    *,
    debug_log: Callable[..., None],
) -> ReviewExerciseBuildResult:
    data = request.data

    key_requests: list[tuple[str, str]] = []
    seen_keys: set[str] = set()
    raw_target_count = data.get("target_count", deps.default_target_count)
    debug_log(
        "request_received",
        payload_keys=sorted(data.keys()),
        raw_key_count=len(data["canonical_keys"]),
        raw_target_count=raw_target_count,
        requested_tenses=data.get("tenses"),
        requested_b1_priorities=data.get("b1_priorities"),
    )
    target_count_invalid = False
    if isinstance(raw_target_count, bool) or not isinstance(raw_target_count, int):
        target_count_invalid = True
        requested_target_count = deps.default_target_count
    else:
        requested_target_count = raw_target_count
    target_count = min(max(1, requested_target_count), deps.max_target_count)
    target_count_clamped = target_count_invalid or requested_target_count != target_count
    max_candidate_count = max(target_count * 3, 20)

    for raw_key in data["canonical_keys"]:
        original_key = str(raw_key or "").strip()
        folded_key = original_key.casefold()
        if folded_key and folded_key not in seen_keys:
            key_requests.append((original_key, folded_key))
            seen_keys.add(folded_key)
        if len(key_requests) >= max_candidate_count:
            break
    debug_log(
        "keys_normalized",
        requested_count=len(key_requests),
        deduped_count=len(seen_keys),
        max_candidate_count=max_candidate_count,
        keys=[folded_key for _, folded_key in key_requests],
    )

    store = deps.load_srs_store()
    folded_store = {
        str(store_key).casefold(): entry
        for store_key, entry in store.items()
        if store_key
    }

    raw_tenses = data.get("tenses")
    tense_pool, rejected_tenses, tense_fallback_used, tense_invalid_type = (
        deps.normalize_tenses(raw_tenses)
    )
    if rejected_tenses or tense_invalid_type or (tense_fallback_used and raw_tenses):
        deps.logger.warning(
            "review_exercises trace=%s client_trace=%s tense_normalization "
            "fallback=%s invalid_type=%s rejected=%s raw_type=%s",
            request.trace_id,
            request.client_trace_id or "-",
            tense_fallback_used,
            tense_invalid_type,
            rejected_tenses,
            type(raw_tenses).__name__,
        )
    debug_log(
        "tense_normalized",
        raw_tenses=raw_tenses,
        enabled_tenses=tense_pool,
        rejected_tenses=rejected_tenses,
        fallback_used=tense_fallback_used,
        invalid_type=tense_invalid_type,
    )
    active_b1_priorities = deps.normalize_b1_priorities(data.get("b1_priorities"))
    debug_log(
        "settings_resolved",
        target_count=target_count,
        requested_target_count=requested_target_count,
        target_count_clamped=target_count_clamped,
        target_count_invalid=target_count_invalid,
        enabled_tenses=tense_pool,
        active_b1_priorities=active_b1_priorities,
    )

    keys = [folded_key for _, folded_key in key_requests]
    mistake_stats = deps.load_mistake_stats(keys)
    top_errors = mistake_stats["top_errors"]
    curriculum = deps.load_curriculum()
    specs: list[Any] = []
    skipped: list[Any] = []
    for original_key, key in key_requests:
        entry = store.get(key) or store.get(original_key) or folded_store.get(key)
        spec, skip = deps.compile_exercise_spec(
            key,
            entry,
            curriculum,
            active_b1_priorities,
            None,
        )
        if spec is not None:
            specs.append(spec)
            debug_log("spec_compiled", spec=spec)
        elif skip is not None:
            skipped.append(skip)
            debug_log("spec_skipped", skip=skip)

    clean_verb_specs = [spec for spec in specs if deps.is_conjugation_spec(spec)]
    for spec, required_tense in zip(
        clean_verb_specs,
        deps.required_tense_quota(tense_pool, len(clean_verb_specs)),
    ):
        spec.required_tense = required_tense
        spec.tense_enforced = True
    deps.assign_preposition_slot_targets(specs, target_count)
    deps.assign_conjugation_blank_targets(specs, target_count, tense_pool)
    debug_log(
        "preposition_slots_assigned",
        assigned_keys=[
            spec.canonical_key
            for spec in specs
            if spec.slot_requirements.get("prefer_preposition_slot")
        ],
        eligible_count=len(specs),
        target_count=target_count,
    )

    response_base = {
        "trace_id": request.trace_id,
        "client_trace_id": request.client_trace_id,
        "requested_count": len(keys),
        "requested_target_count": requested_target_count,
        "target_count": target_count,
        "target_count_clamped": target_count_clamped,
        "target_count_invalid": target_count_invalid,
        "eligible_count": len(specs),
        "generated_count": 0,
        "skipped": [_skip_dict(skip) for skip in skipped],
    }
    if not specs:
        body = {"exercises": [], **response_base}
        debug_log(
            "response_ready",
            requested_count=body.get("requested_count"),
            eligible_count=body.get("eligible_count"),
            generated_count=body.get("generated_count"),
            skipped=body.get("skipped"),
        )
        return ReviewExerciseBuildResult(body, keys, active_b1_priorities, tense_pool)

    requested_keys = {spec.canonical_key for spec in specs}
    exercises: list[dict] = []
    debug_traces: list[dict] = []
    prompt = deps.build_prompt(top_errors, curriculum)
    for spec in specs:
        if len(exercises) >= target_count:
            break
        debug_log(
            "generation_start",
            spec=spec,
            enabled_tenses=tense_pool,
            generated_so_far=len(exercises),
        )
        ex, skip, trace = deps.generate_for_spec(
            spec,
            prompt=prompt,
            enabled_tenses=tense_pool,
            requested_keys=requested_keys,
            trace_id=request.trace_id,
        )
        if ex is not None:
            exercises.append(ex)
        elif skip is not None:
            skipped.append(skip)
        for trace_event in trace:
            debug_log(
                "generation_trace",
                canonical_key=spec.canonical_key,
                trace_event=trace_event,
            )
        debug_log(
            "generation_result",
            canonical_key=spec.canonical_key,
            status="accepted" if ex is not None else "skipped",
            skip=_skip_dict(skip) if skip is not None else None,
            generated_key=ex.get("canonical_key") if isinstance(ex, dict) else None,
            exercise_type=ex.get("type") if isinstance(ex, dict) else None,
            has_preposition_slot=bool(
                isinstance(ex, dict) and ex.get("preposition_blank")
            ),
        )
        if request.debug:
            debug_traces.append({"canonical_key": spec.canonical_key, "trace": trace})

    body = {
        "exercises": exercises,
        "trace_id": request.trace_id,
        "client_trace_id": request.client_trace_id,
        "requested_count": len(keys),
        "requested_target_count": requested_target_count,
        "target_count": target_count,
        "target_count_clamped": target_count_clamped,
        "target_count_invalid": target_count_invalid,
        "eligible_count": len(specs),
        "generated_count": len(exercises),
        "skipped": [_skip_dict(skip) for skip in skipped],
    }
    if request.debug:
        body["debug_traces"] = debug_traces
    debug_log(
        "response_ready",
        requested_count=body.get("requested_count"),
        eligible_count=body.get("eligible_count"),
        generated_count=body.get("generated_count"),
        generated_keys=[
            ex.get("canonical_key") or ex.get("word")
            for ex in exercises
            if isinstance(ex, dict)
        ],
        skipped=body.get("skipped"),
    )
    return ReviewExerciseBuildResult(body, keys, active_b1_priorities, tense_pool)
