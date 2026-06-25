from __future__ import annotations

import datetime
import fcntl
import functools
import json
import logging
import os
import random
import re
import shutil
import threading
import time
import uuid
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass, field

import b1_classifier
import b1_curriculum
import audio_importer
import conjugator
import lesson_generator
import lesson_quiz_generator
import llm_usage
import plida_scenarios
import produce_conjugation
import srs as srs_module
import server_auth
import server_b1_routes
import server_import_jobs
import server_request_policy
import server_review_generation
import server_review_routes
import server_shell_routes
import vocab_store
from flask import Flask, jsonify, request, send_file
from flask_cors import CORS
from groq import Groq
from idempotency import IdempotencyStore
from openai import OpenAI

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)

app = Flask(__name__)
DEFAULT_MAX_CONTENT_BYTES = 10 * 1024 * 1024
AUDIO_IMPORT_MAX_REQUEST_BYTES = audio_importer.MAX_IMPORT_AUDIO_BYTES + 1024 * 1024
DEFAULT_ANALYZE_GROQ_MODEL = "meta-llama/llama-4-scout-17b-16e-instruct"
DEFAULT_B1_CLASSIFIER_MODEL = "llama-3.1-8b-instant"
app.config["MAX_CONTENT_LENGTH"] = AUDIO_IMPORT_MAX_REQUEST_BYTES
CORS(app)  # Enable CORS for Chrome Extension

GENERIC_SERVER_ERROR = "Request failed. Please try again."
LESSON_GENERATION_ERROR = "Lesson generation failed. Please try again."
PRECOMPUTE_HEALTH_ERROR = "Precompute health unavailable"
VOCAB_CONFLICT_ERROR = "Canonical key already exists"

PUBLIC_EXACT_PATHS = server_auth.PUBLIC_EXACT_PATHS
PUBLIC_PATH_PREFIXES = server_auth.PUBLIC_PATH_PREFIXES


def _is_public_shell_path(path: str) -> bool:
    return server_auth.is_public_shell_path(path)


@app.before_request
def _require_server_passcode_for_private_routes():
    """Central fail-closed auth gate for every non-shell endpoint."""
    if request.blueprint == "production":
        return None
    return server_auth.require_private_route_passcode(
        path=request.path,
        method=request.method,
        config=app.config,
        headers=request.headers,
        fallback_passcodes=(SERVER_PASSCODE, LESSON_API_KEY),
    )


@app.before_request
def _guard_non_import_upload_size():
    """Keep legacy endpoints at 10MB while allowing audio import multipart bodies."""
    content_length = request.content_length
    if server_request_policy.allows_large_body(request.path):
        return None
    if content_length is None:
        if request.method in {"POST", "PUT", "PATCH"}:
            return jsonify({"error": "Content-Length required"}), 411
        return None
    if content_length > DEFAULT_MAX_CONTENT_BYTES:
        return jsonify({"error": "Request body too large"}), 413
    return None


def _sanitize_internal_error_message(exc: Exception) -> str:
    """Return a short diagnostic message without common secret/path leaks."""
    message = " ".join(str(exc).split())
    if not message:
        return ""

    for key, value in os.environ.items():
        if (
            any(marker in key.upper() for marker in ("KEY", "TOKEN", "SECRET", "PASSWORD"))
            and isinstance(value, str)
            and len(value) >= 8
        ):
            message = message.replace(value, "<redacted-secret>")

    message = re.sub(r"\b(?:sk|gsk|rk)-[A-Za-z0-9_-]{8,}\b", "<redacted-secret>", message)
    message = re.sub(
        r"(?<!:)/(?:Users|data|app|tmp|var|home|workspace)/[^ \t\r\n\"']+",
        "<redacted-path>",
        message,
    )
    return message[:500]


def _generation_diagnostic(failed_stage: str, exc: Exception) -> dict[str, str]:
    return {
        "failed_stage": failed_stage,
        "exception_type": type(exc).__name__,
        "exception_message": _sanitize_internal_error_message(exc),
    }


def _internal_error_response(context: str, exc: Exception):
    logger.error("%s: %s", context, exc, exc_info=True)
    return jsonify({"error": GENERIC_SERVER_ERROR}), 500

_groq_client: Groq | None = None


def _get_groq_client() -> Groq:
    """Create the Groq client only when a local LLM route actually needs it."""
    global _groq_client
    if _groq_client is not None:
        return _groq_client
    api_key = os.environ.get("GROQ_API_KEY")
    if not api_key:
        raise RuntimeError(
            "GROQ_API_KEY is not set. Set it in the environment or in the repo .env "
            "file before using local LLM endpoints."
        )
    _groq_client = Groq(api_key=api_key)
    return _groq_client


def _groq_chat(feature: str, **kwargs):
    """Groq chat completion with per-call usage/cost logging (see llm_usage)."""
    return llm_usage.logged_chat(
        _get_groq_client(), feature=feature, provider="groq", data_dir=DATA_DIR, **kwargs
    )

# Data directory for persistence (Fly.io volume or local)
DATA_DIR = os.environ.get("DATA_DIR", ".")
if not os.path.exists(DATA_DIR):
    os.makedirs(DATA_DIR)

SAVED_VOCAB_FILE = os.path.join(DATA_DIR, "saved_vocab.json")
SRS_VOCAB_FILE = os.path.join(DATA_DIR, "srs_vocab.json")
VOCAB_LOCK_FILE = os.path.join(DATA_DIR, ".vocab.lock")
MISTAKES_FILE = os.path.join(DATA_DIR, "mistakes.jsonl")
MISTAKES_LOCK_FILE = os.path.join(DATA_DIR, ".mistakes.lock")
LESSON_LEARNINGS_FILE = os.path.join(DATA_DIR, "lesson_learnings.json")
STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")
EXTENSION_DIR = os.path.join(os.path.dirname(__file__), "extension")
PRODUCTION_ATTEMPTS_DIR = os.path.join(DATA_DIR, "production_attempts")
os.makedirs(PRODUCTION_ATTEMPTS_DIR, exist_ok=True)

IDEMPOTENCY_LOCK_FILE = os.path.join(DATA_DIR, ".idempotency.lock")
_idempotency_store = IdempotencyStore(DATA_DIR, lock_path=IDEMPOTENCY_LOCK_FILE)
_idempotency_store.rebuild_from_attempts(PRODUCTION_ATTEMPTS_DIR)
# P.4: drop uniqueness entries older than 14 days at startup so the map
# does not grow unbounded across worker restarts.
try:
    _pruned = _idempotency_store.prune_uniqueness_map(ttl_days=14)
    if _pruned:
        logger.info("idempotency: pruned %d stale uniqueness entries", _pruned)
except Exception as _e:
    logger.warning("idempotency: prune skipped: %s", _e)

# Production cost ledger (§1.5.7)
import cost_ledger as cost_mod  # noqa: E402

_cost_ledger = cost_mod.CostLedger(DATA_DIR)

# Run idempotent migration from legacy vocab to SRS store at startup
vocab_store.migrate_from_legacy(SAVED_VOCAB_FILE, SRS_VOCAB_FILE)

@contextmanager
def vocab_file_lock():
    """Exclusive file lock for saved_vocab.json read-modify-write operations."""
    fd = open(VOCAB_LOCK_FILE, "w")
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        fd.close()


@contextmanager
def _mistakes_lock():
    """Exclusive file lock for mistakes.jsonl append operations."""
    fd = open(MISTAKES_LOCK_FILE, "w")
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        fd.close()


def _atomic_write_json(path: str, data) -> None:
    """Write JSON atomically via tmp file + os.replace."""
    tmp_path = path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp_path, path)


def _b1_payload(entry: dict | None) -> dict:
    """Return the compact B1 classification shape used by web capture/console UIs."""
    if not entry:
        return {}
    metadata = entry.get("b1_metadata") or {}
    priority = entry.get("priority") or metadata.get("priority")
    category = entry.get("b1_category") or metadata.get("b1_category")
    if not priority and not category:
        return {}
    return {
        "priority": priority,
        "b1_exam_priority": entry.get("b1_exam_priority", metadata.get("b1_exam_priority")),
        "b1_category": category,
        "b1_subcategory": entry.get("b1_subcategory", metadata.get("b1_subcategory", "")),
        "b1_difficulty_tag": entry.get(
            "b1_difficulty_tag", metadata.get("b1_difficulty_tag", priority)
        ),
        "b1_exam_frequency": entry.get(
            "b1_exam_frequency", metadata.get("b1_exam_frequency", 0)
        ),
        "b1_priority_reason": entry.get(
            "b1_priority_reason", metadata.get("b1_priority_reason", "")
        ),
        "b1_priority_confidence": entry.get(
            "b1_priority_confidence", metadata.get("b1_priority_confidence", 0.0)
        ),
        "b1_priority_source": entry.get(
            "b1_priority_source", metadata.get("b1_priority_source", "")
        ),
        "b1_second_pass_status": entry.get("b1_second_pass_status"),
        "b1_second_pass_error": entry.get("b1_second_pass_error"),
    }


def _manual_b1_metadata(entry: dict, priority: str) -> dict:
    """Build reviewed B1 metadata for a manual Core/Plus/NA override."""
    existing = entry.get("b1_metadata") or {}
    category = entry.get("b1_category") or existing.get("b1_category") or "uncategorized"
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    return {
        "priority": priority,
        "b1_exam_priority": priority in {"B1_CORE", "B1_PLUS"},
        "b1_category": category,
        "b1_subcategory": entry.get("b1_subcategory") or existing.get("b1_subcategory", ""),
        "b1_difficulty_tag": priority,
        "b1_exam_frequency": 5 if priority == "B1_CORE" else 3 if priority == "B1_PLUS" else 0,
        "b1_priority_reason": "Manual capture webapp override.",
        "b1_priority_confidence": 1.0,
        "b1_priority_source": "capture_webapp:manual_override",
        "b1_priority_reviewed_at": now_iso,
    }


def _csv_arg(name: str) -> list[str] | None:
    raw = request.args.get(name, "")
    values = [value.strip() for value in raw.split(",") if value.strip()]
    return values or None


def _bounded_int_arg(name: str, default: int, minimum: int, maximum: int) -> int:
    raw = request.args.get(name)
    if raw is None:
        value = default
    else:
        text = str(raw).strip()
        if not re.fullmatch(r"[+-]?\d+", text):
            raise ValueError(f"{name} must be an integer")
        value = int(text)
    return min(max(value, minimum), maximum)


def _clean_collection_text(value: object) -> str:
    return " ".join(str(value or "").strip().split())


def _compact_collection_text(value: str) -> str:
    return re.sub(r"[\W_]+", "", value.lower())


def _analysis_collection_text(selected_text: str, analysis: dict) -> str:
    """Choose the Italian word that should enter SRS/B1 classification."""
    selected = _clean_collection_text(selected_text)
    cloze_word = _clean_collection_text(analysis.get("cloze_word"))
    translation = _clean_collection_text(analysis.get("translation"))

    # English selections analyzed into Italian currently return the Italian target
    # as both translation and cloze_word. Classify/save that target, not the
    # selected English surface.
    if (
        cloze_word
        and translation
        and _compact_collection_text(cloze_word) == _compact_collection_text(translation)
    ):
        return cloze_word

    return selected or cloze_word or translation


def _sync_legacy_saved_vocab(canonical_key: str, updates: dict) -> int:
    """Mirror user-visible word/translation edits into saved_vocab.json."""
    if not os.path.exists(SAVED_VOCAB_FILE):
        return 0

    new_key = updates.get("new_canonical_key", "").strip()
    new_translation = updates.get("translation", "").strip()
    has_user_note = "user_note" in updates
    user_note = str(updates.get("user_note") or "").strip()
    try:
        with open(SAVED_VOCAB_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return 0

    changed = 0
    for row in data if isinstance(data, list) else []:
        payload = row.get("data") if isinstance(row, dict) else None
        if not isinstance(payload, dict):
            continue
        original_text = str(payload.get("original_text") or "").strip()
        verb = payload.get("verb_analysis")
        matches = original_text == canonical_key
        if isinstance(verb, dict) and verb.get("infinitive") == canonical_key:
            matches = True

        if not matches:
            continue
        if new_key and original_text == canonical_key:
            payload["original_text"] = new_key
            changed += 1
        if new_key and isinstance(verb, dict) and verb.get("infinitive") == canonical_key:
            verb["infinitive"] = new_key
            changed += 1
        if new_translation:
            payload["translation"] = new_translation
            changed += 1
        if has_user_note:
            payload["user_note"] = user_note
            changed += 1

    if changed:
        _atomic_write_json(SAVED_VOCAB_FILE, data)
    return changed


_b1_second_pass_lock = threading.Lock()
_b1_second_pass_inflight: set[str] = set()


def _load_b1_curriculum_excerpt(limit: int = 10000) -> str:
    path = os.path.join(os.path.dirname(__file__), "b1_curriculum.json")
    try:
        with open(path, "r", encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return ""
    return text[:limit]


@functools.lru_cache(maxsize=1)
def _extract_b1_primer_classification_excerpt() -> str:
    """Extract the stable rubric sections used for B1 priority classification."""
    start_marker = "# 13. DIFFICULTY TAGGING SYSTEM"
    end_marker = "# 19. READY-TO-USE PROMPT BLUEPRINTS"
    start = _B1_PRIMER_TEXT.find(start_marker)
    end = _B1_PRIMER_TEXT.find(end_marker)
    if start >= 0 and end > start:
        return _B1_PRIMER_TEXT[start:end].strip()
    logger.warning("B1 primer classification markers not found; using full primer excerpt")
    return _B1_PRIMER_TEXT[:12000]


def classify_b1_with_llm(entry: dict) -> dict:
    """Run the same LLM B1 audit used by the bulk upload/review workflow."""
    rows = audit_b1_batch_with_llm([entry])
    if not rows:
        raise ValueError("LLM audit returned no rows")
    row = rows[0]
    payload = {
        "priority": row.get("proposed_priority", b1_classifier.PRIORITY_NA),
        "b1_category": row.get("proposed_category", "uncategorized"),
        "b1_subcategory": row.get("proposed_subcategory", ""),
        "b1_priority_reason": row.get("proposed_justification", ""),
        "b1_priority_confidence": row.get("proposed_confidence", 0.0),
    }
    payload["b1_priority_source"] = b1_classifier.SECOND_PASS_PRIORITY_SOURCE
    payload["b1_priority_reviewed_at"] = datetime.datetime.now(
        datetime.timezone.utc
    ).isoformat()
    return b1_classifier.normalize_metadata(payload)


def _b1_classifier_model() -> str:
    return os.environ.get("B1_CLASSIFIER_MODEL", DEFAULT_B1_CLASSIFIER_MODEL)


def _b1_audit_key_candidates(value: object) -> list[str]:
    """Return conservative matching keys for LLM rows that normalize articles."""
    key = " ".join(str(value or "").strip().casefold().split())
    if not key:
        return []
    candidates = [key]
    for prefix in (
        "l'",
        "l’",
        "il ",
        "lo ",
        "la ",
        "i ",
        "gli ",
        "le ",
        "un ",
        "uno ",
        "una ",
        "un'",
        "un’",
    ):
        if key.startswith(prefix) and len(key) > len(prefix):
            candidates.append(key[len(prefix) :].strip())
            break
    return candidates


def _build_llm_audit_row(entry: dict, metadata: dict, model: str) -> dict:
    row = b1_classifier.audit_word(entry)
    current_priority = row.get("current_priority")
    current_category = row.get("current_category")
    row.update(
        {
            "audit_source": "llm_audit:groq",
            "model": model,
            "audit_question": (
                "Is this likely to be useful on a B1 Italian exam, or is it too "
                "obscure, malformed, literary, or specialized?"
            ),
            "proposed_priority": metadata.get("priority", b1_classifier.PRIORITY_NA),
            "proposed_category": metadata.get("b1_category", "uncategorized"),
            "proposed_subcategory": metadata.get("b1_subcategory", ""),
            "proposed_confidence": metadata.get("b1_priority_confidence", 0.0),
            "proposed_justification": metadata.get("b1_priority_reason", ""),
        }
    )
    row["changed"] = (
        current_priority != row["proposed_priority"]
        or current_category != row["proposed_category"]
    )
    return row


def audit_b1_batch_with_llm(entries: list[dict]) -> list[dict]:
    """Ask Groq to audit B1 exam likelihood for a batch of vocabulary items."""
    if not entries:
        return []
    model = _b1_classifier_model()
    primer_classification_excerpt = _extract_b1_primer_classification_excerpt()
    items = [
        {
            "canonical_key": entry.get("canonical_key"),
            "italian": entry.get("original_text") or entry.get("canonical_key"),
            "translation": entry.get("translation"),
            "tags": entry.get("tags", []),
            "example_sentence": entry.get("example_sentence"),
            "example_translation": entry.get("example_translation"),
            "current_priority": (entry.get("b1_metadata") or {}).get("priority")
            or entry.get("priority"),
            "current_category": (entry.get("b1_metadata") or {}).get("b1_category")
            or entry.get("b1_category"),
        }
        for entry in entries
    ]
    prompt = {
        "task": "audit_italian_vocabulary_for_b1_exam_likelihood",
        "question_for_each_item": (
            "Is this Italian word or phrase likely to be useful on a B1 Italian "
            "exam or citizenship-style oral/writing task, or is it too obscure, "
            "malformed, literary, specialized, or low-value for reusable B1 production?"
        ),
        "classification_basis": b1_classifier.B1_CLASSIFICATION_BASIS,
        "b1_primer_classification_excerpt": primer_classification_excerpt,
        "allowed_b1_categories": sorted(b1_classifier.VALID_B1_CATEGORIES),
        "items": items,
        "output_schema": {
            "rows": [
                {
                    "canonical_key": "same key from input",
                    "priority": "B1_CORE|B1_PLUS|B1_NA",
                    "b1_category": "existing curriculum category id or uncategorized",
                    "b1_subcategory": "short functional/scenario label",
                    "b1_priority_reason": (
                        "one sentence answering whether it is likely B1-exam useful "
                        "or too obscure, with concrete rationale"
                    ),
                    "b1_priority_confidence": 0.0,
                }
            ]
        },
        "decision_rules": [
            "Judge the vocabulary item itself, not merely whether its example sentence mentions a B1 scenario.",
            "B1_CORE: high-likelihood reusable B1 exam vocabulary for everyday tasks, travel, services, work/study, health, food, shopping, opinions, plans, narration, requests, problems, or common connectors.",
            "B1_PLUS: plausible and useful B1 stretch vocabulary, but less essential, more precise, formal, idiomatic, or less likely to be needed in a basic exam response.",
            "B1_NA: typo/malformed, too obscure, too literary, too specialized, or not worth productive practice for B1 exam preparation.",
            "Do not mark common B1 verbs/nouns as NA just because they are absent from a small local rule list.",
            "For b1_category, choose exactly one value from allowed_b1_categories.",
            "Calibrate: evitare = B1_CORE; il bagaglio/bagaglio = B1_CORE; balbettare = B1_NA; rotondetta = B1_NA.",
        ],
    }
    response = _groq_chat(
        "b1_audit",
        model=model,
        messages=[
            {
                "role": "system",
                "content": (
                    "You are an Italian B1 exam vocabulary auditor. For each item, "
                    "answer the exam-likelihood question directly. Return only JSON."
                ),
            },
            {"role": "user", "content": json.dumps(prompt, ensure_ascii=False)},
        ],
        response_format={"type": "json_object"},
        temperature=0,
    )
    payload = json.loads(response.choices[0].message.content)
    raw_rows = payload.get("rows")
    if raw_rows is None and any(
        key in payload for key in ("canonical_key", "priority", "b1_category")
    ):
        raw_rows = [payload]
    elif isinstance(raw_rows, dict):
        raw_rows = [raw_rows]
    if not isinstance(raw_rows, list):
        raise ValueError("LLM audit response must include rows")
    by_key = {}
    normalized_rows = []
    for row in raw_rows:
        if not isinstance(row, dict):
            normalized_rows.append(None)
            continue
        metadata = b1_classifier.normalize_metadata(row)
        normalized_rows.append(metadata)
        for candidate in _b1_audit_key_candidates(row.get("canonical_key")):
            by_key.setdefault(candidate, metadata)

    rows = []
    for index, entry in enumerate(entries):
        key = str(entry.get("canonical_key") or "").strip()
        metadata = next(
            (
                by_key[candidate]
                for candidate in _b1_audit_key_candidates(key)
                if candidate in by_key
            ),
            None,
        )
        if metadata is None and len(normalized_rows) == len(entries):
            metadata = normalized_rows[index]
        if metadata is None:
            raise ValueError(f"LLM audit response missing row for {key}")
        rows.append(_build_llm_audit_row(entry, metadata, model))
    return rows


def _set_b1_second_pass_status(canonical_key: str, status: str, error: str | None = None) -> dict:
    with vocab_store._file_lock(VOCAB_LOCK_FILE):
        store = vocab_store._read_srs_file(SRS_VOCAB_FILE)
        entry = store.get(canonical_key)
        if entry is None:
            return {}
        entry["b1_second_pass_status"] = status
        if error:
            entry["b1_second_pass_error"] = error[:300]
        else:
            entry.pop("b1_second_pass_error", None)
        store[canonical_key] = entry
        vocab_store._write_srs_file(SRS_VOCAB_FILE, store)
        return entry


def _run_b1_second_pass_for_key(canonical_key: str) -> None:
    try:
        store = vocab_store._read_srs_file(SRS_VOCAB_FILE)
        entry = store.get(canonical_key)
        if not entry:
            return
        source = entry.get("b1_priority_source") or (entry.get("b1_metadata") or {}).get(
            "b1_priority_source"
        )
        if source == b1_classifier.MANUAL_PRIORITY_SOURCE or entry.get("priority") != "B1_NA":
            return

        metadata = classify_b1_with_llm(entry)
        with vocab_store._file_lock(VOCAB_LOCK_FILE):
            store = vocab_store._read_srs_file(SRS_VOCAB_FILE)
            current = store.get(canonical_key)
            if not current:
                return
            current_source = current.get("b1_priority_source") or (
                current.get("b1_metadata") or {}
            ).get("b1_priority_source")
            if current_source == b1_classifier.MANUAL_PRIORITY_SOURCE:
                return
            b1_classifier.apply_metadata_to_entry(current, metadata)
            current["b1_second_pass_status"] = "complete"
            current.pop("b1_second_pass_error", None)
            store[canonical_key] = current
            vocab_store._write_srs_file(SRS_VOCAB_FILE, store)
    except Exception as e:
        logger.warning("B1 second-pass classifier failed for %s: %s", canonical_key, e)
        _set_b1_second_pass_status(canonical_key, "failed", str(e))
    finally:
        with _b1_second_pass_lock:
            _b1_second_pass_inflight.discard(canonical_key)


def _start_b1_second_pass_async(canonical_key: str) -> None:
    thread = threading.Thread(
        target=_run_b1_second_pass_for_key,
        args=(canonical_key,),
        name=f"b1-second-pass-{canonical_key[:20]}",
        daemon=True,
    )
    thread.start()


def _maybe_enqueue_b1_second_pass(entry: dict) -> dict:
    """Mark low-confidence NA entries pending and start background review."""
    if not entry or not b1_classifier.needs_second_pass(entry):
        return entry
    canonical_key = entry.get("canonical_key")
    if not canonical_key:
        return entry
    with _b1_second_pass_lock:
        if canonical_key in _b1_second_pass_inflight:
            return entry
        _b1_second_pass_inflight.add(canonical_key)
    updated = _set_b1_second_pass_status(canonical_key, "pending") or entry
    _start_b1_second_pass_async(canonical_key)
    return updated


LESSONS_DIR = os.path.join(DATA_DIR, "lessons")
os.makedirs(LESSONS_DIR, exist_ok=True)

SERVER_PASSCODE = os.environ.get("ANDIAMO_SERVER_PASSCODE") or os.environ.get(
    "LESSON_API_KEY", ""
)
LESSON_API_KEY = SERVER_PASSCODE
JOBS_DIR = os.path.join(DATA_DIR, "jobs")
os.makedirs(JOBS_DIR, exist_ok=True)

# Register production Blueprint and inject shared resources via app.config
from server_production import production_bp  # noqa: E402

app.config["SRS_VOCAB_FILE"] = SRS_VOCAB_FILE
app.config["VOCAB_LOCK_FILE"] = VOCAB_LOCK_FILE
app.config["PRODUCTION_ATTEMPTS_DIR"] = PRODUCTION_ATTEMPTS_DIR
app.config["IDEMPOTENCY_STORE"] = _idempotency_store
app.config["COST_LEDGER"] = _cost_ledger
app.config["ANDIAMO_SERVER_PASSCODE"] = SERVER_PASSCODE
app.config["LESSON_API_KEY"] = LESSON_API_KEY
app.config["DATA_DIR"] = DATA_DIR
app.register_blueprint(production_bp)
server_shell_routes.register_shell_routes(
    app,
    static_dir=STATIC_DIR,
    extension_dir=EXTENSION_DIR,
)

SYSTEM_PROMPT = """
You are an expert Italian language teacher. 
Analyze the user's selected Italian text (word or phrase).
Return a JSON object with:
- "translation": English translation.
- "example_sentence": A simple Italian example sentence using the word/phrase.
- "example_translation": English translation of the example.
- "cloze_word": The exact word or phrase from example_sentence that represents the analyzed word in context — as it actually appears in the sentence (e.g. for "godere" with sentence "Godono della loro libertà.", return "Godono"). Must appear as a standalone token exactly once in example_sentence.
- "verb_analysis": If it's a verb (or contains a verb), provide an object with:
    - "is_verb": boolean
    - "infinitive": string (e.g. "andare")
    - "tense_description": string (e.g. "Present Indicative", "Passato Prossimo")
    - "irregular_present": string or null (If irregular in present, explain briefy e.g. "vado, vai, va...", otherwise null).
    - "past_participle": string (e.g. "andato", "fatto", "stato")
    - "passato_prossimo_auxiliary": "avere", "essere", or "both" (if applicable, otherwise null).
    - "passato_prossimo_example": string (e.g. "Sono andato")
If it is NOT a verb, set "verb_analysis" to null or minimal info.
"""

B1_PRIORITY_SOURCE = "translation_helper/prompts/b1_primer.md"
B1_DOMAIN_RULES = [
    {
        "category": "personal_life",
        "subcategory": "identity_family_routine",
        "difficulty_tag": "B1_core",
        "exam_frequency": 5,
        "terms": [
            "nome",
            "età",
            "eta",
            "lavoro",
            "famiglia",
            "casa",
            "essere",
            "avere",
            "vivere",
            "abitare",
            "lavorare",
            "stanco",
            "felice",
            "mi chiamo",
            "ho anni",
            "vivo a",
        ],
        "reason": "Core B1 identity, family, home, and daily-routine language.",
    },
    {
        "category": "travel_and_transport",
        "subcategory": "transport_accommodation_problems",
        "difficulty_tag": "B1_core",
        "exam_frequency": 5,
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
            "binario",
            "coincidenza",
            "a che ora parte",
            "quanto costa",
            "vorrei prenotare",
        ],
        "reason": "Travel and service-problem vocabulary is a high-frequency B1 exam domain.",
    },
    {
        "category": "food_and_dining",
        "subcategory": "ordering_food_restaurants",
        "difficulty_tag": "B1_core",
        "exam_frequency": 4,
        "terms": [
            "pasta",
            "carne",
            "pesce",
            "verdura",
            "dolce",
            "mangiare",
            "bere",
            "cucinare",
            "ordinare",
            "conto",
            "consiglia",
            "vorrei ordinare",
            "il conto",
            "per favore",
        ],
        "reason": "Food, ordering, and polite restaurant requests are common B1 situations.",
    },
    {
        "category": "work_and_study",
        "subcategory": "work_education_exams",
        "difficulty_tag": "B1_core",
        "exam_frequency": 5,
        "terms": [
            "ufficio",
            "azienda",
            "università",
            "universita",
            "esame",
            "studiare",
            "cercare",
            "trovare",
            "colloquio",
            "cerco lavoro",
            "studio",
            "lavoro in",
        ],
        "reason": "Work, study, and exam language is central to B1 speaking and writing tasks.",
    },
    {
        "category": "shopping_and_services",
        "subcategory": "prices_payments_sizes",
        "difficulty_tag": "B1_core",
        "exam_frequency": 4,
        "terms": [
            "negozio",
            "prezzo",
            "sconto",
            "taglia",
            "comprare",
            "pagare",
            "provare",
            "carta",
            "quanto viene",
            "posso pagare",
            "vorrei provare",
        ],
        "reason": "Shopping and service transactions are practical B1 role-play scenarios.",
    },
    {
        "category": "health",
        "subcategory": "symptoms_doctor",
        "difficulty_tag": "B1_core",
        "exam_frequency": 4,
        "terms": [
            "testa",
            "schiena",
            "febbre",
            "medico",
            "stare",
            "sentire",
            "curare",
            "mi fa male",
            "ho la febbre",
            "dal medico",
        ],
        "reason": "Health symptoms and doctor interactions are recurring B1 service topics.",
    },
    {
        "category": "free_time_and_social",
        "subcategory": "hobbies_opinions_plans",
        "difficulty_tag": "B1_core",
        "exam_frequency": 4,
        "terms": [
            "sport",
            "musica",
            "film",
            "hobby",
            "giocare",
            "guardare",
            "uscire",
            "tempo libero",
            "mi piace",
        ],
        "reason": "Free-time and social preference language supports B1 personal prompts.",
    },
    {
        "category": "environment_and_society",
        "subcategory": "environment_basic_opinion",
        "difficulty_tag": "B1_plus",
        "exam_frequency": 3,
        "terms": [
            "inquinamento",
            "rifiuti",
            "ambiente",
            "riciclare",
            "risparmiare",
            "proteggere l'ambiente",
            "proteggere l’ambiente",
        ],
        "reason": "Environment terms appear in B1 opinion tasks but are usually less core than everyday services.",
    },
    {
        "category": "functional_language",
        "subcategory": "opinions_requests_clarification_connectors",
        "difficulty_tag": "B1_core",
        "exam_frequency": 5,
        "terms": [
            "secondo me",
            "penso che",
            "credo che",
            "sono d'accordo",
            "sono d’accordo",
            "hai ragione",
            "non sono d'accordo",
            "non sono d’accordo",
            "potrebbe",
            "può aiutarmi",
            "puo aiutarmi",
            "vorrei",
            "non ho capito",
            "può ripetere",
            "puo ripetere",
            "perché",
            "perche",
            "però",
            "pero",
            "quindi",
            "invece",
            "di solito",
            "ieri",
            "domani",
            "ormai",
            "magari",
        ],
        "reason": "Functional phrases, connectors, and time expressions are must-master B1 glue.",
    },
]


def _text_blob(*values: object) -> str:
    """Build a lowercase search blob for conservative B1 rule matching."""
    return " ".join(str(value or "").lower() for value in values)


def _term_matches(blob: str, term: str) -> bool:
    if " " in term or "'" in term or "’" in term:
        return term in blob
    return bool(re.search(rf"(^|[^a-zàèéìòù]){re.escape(term)}([^a-zàèéìòù]|$)", blob))


def _classify_b1_priority(word: dict, *, force_reclassify: bool = False) -> dict:
    """Classify a word against the local B1 primer-derived domain rules."""
    return b1_classifier.classify_word(word, force_reclassify=force_reclassify)


def _filter_b1_words(data: dict) -> list[dict]:
    if isinstance(data.get("entries"), list):
        return [entry for entry in data["entries"] if isinstance(entry, dict)]

    selected_tags = {
        tag.strip().lower() for tag in data.get("tags", []) if isinstance(tag, str) and tag.strip()
    }
    selected_keys = {
        key.strip()
        for key in data.get("canonical_keys", [])
        if isinstance(key, str) and key.strip()
    }
    words = vocab_store.list_words(SRS_VOCAB_FILE, "all")
    if selected_tags:
        words = [
            word
            for word in words
            if selected_tags & {tag.lower() for tag in word.get("tags", [])}
        ]
    if selected_keys:
        words = [word for word in words if word.get("canonical_key") in selected_keys]
    return words


server_review_routes.register_review_routes(
    app,
    server_review_routes.ReviewRouteDeps(
        saved_vocab_file=lambda: SAVED_VOCAB_FILE,
        srs_vocab_file=lambda: SRS_VOCAB_FILE,
        vocab_lock_file=lambda: VOCAB_LOCK_FILE,
        b1_sections=lambda: _B1_SECTIONS,
        logger=logger,
        internal_error_response=_internal_error_response,
        atomic_write_json=_atomic_write_json,
        vocab_file_lock=vocab_file_lock,
        b1_payload=_b1_payload,
        analyze_text_with_llm=lambda text: _analyze_text_with_llm(text),
        analysis_collection_text=lambda text, result: _analysis_collection_text(text, result),
        classify_b1_with_llm=lambda entry: classify_b1_with_llm(entry),
        maybe_enqueue_b1_second_pass=lambda entry: _maybe_enqueue_b1_second_pass(entry),
        load_prompt=lambda name: _load_prompt(name),
        groq_chat=lambda feature, **kwargs: _groq_chat(feature, **kwargs),
        sync_legacy_saved_vocab=lambda canonical_key, updates: _sync_legacy_saved_vocab(
            canonical_key,
            updates,
        ),
        csv_arg=lambda name: _csv_arg(name),
        bounded_int_arg=lambda name, default, minimum, maximum: _bounded_int_arg(
            name,
            default,
            minimum,
            maximum,
        ),
        vocab_conflict_error=VOCAB_CONFLICT_ERROR,
    ),
)


@app.route("/health", methods=["GET"])
def health():
    try:
        import cluster_precompute

        precompute = cluster_precompute.get_health(DATA_DIR)
    except Exception as e:
        logger.warning("Precompute health unavailable: %s", e, exc_info=True)
        precompute = {
            "status": "unavailable",
            "error": PRECOMPUTE_HEALTH_ERROR,
            "queue_depth": None,
            "last_run_ts_ms": None,
            "last_status": "unavailable",
        }
    return jsonify({"status": "ok", "precompute": precompute}), 200



def _analyze_text_with_llm(text: str) -> dict:
    """Analyze Italian text, falling back to OpenAI if Groq refuses the request."""
    try:
        return _analyze_text_with_groq(text)
    except Exception as groq_error:
        logger.warning("/analyze Groq failed for '%s'; trying OpenAI: %s", text, groq_error)
        try:
            return _analyze_text_with_openai(text)
        except Exception as openai_error:
            logger.error("/analyze OpenAI fallback failed for '%s': %s", text, openai_error)
            raise groq_error


def _analyze_text_with_groq(text: str) -> dict:
    response = _groq_chat(
        "analyze",
        model=os.environ.get("ANALYZE_GROQ_MODEL", DEFAULT_ANALYZE_GROQ_MODEL),
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"Analyze this Italian text: '{text}'"},
        ],
        response_format={"type": "json_object"},
    )
    content = response.choices[0].message.content.strip()
    try:
        return json.loads(content)
    except json.JSONDecodeError as e:
        logger.error("JSON parse error in Groq /analyze. Raw content: %s", content[:500])
        raise ValueError(f"Failed to parse Groq response: {str(e)}") from e


def _analyze_text_with_openai(text: str) -> dict:
    fallback_client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))
    response = llm_usage.logged_chat(
        fallback_client,
        feature="analyze_fallback",
        provider="openai",
        data_dir=DATA_DIR,
        model=os.environ.get("ANALYZE_OPENAI_MODEL", "gpt-4o-mini"),
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"Analyze this Italian text: '{text}'"},
        ],
        response_format={"type": "json_object"},
    )
    content = response.choices[0].message.content.strip()
    try:
        return json.loads(content)
    except json.JSONDecodeError as e:
        logger.error("JSON parse error in OpenAI /analyze. Raw content: %s", content[:500])
        raise ValueError(f"Failed to parse OpenAI response: {str(e)}") from e



# ============ SRS REVIEW ENDPOINTS ============



def _load_prompt(name: str) -> str:
    """Load a prompt template from the prompts/ directory."""
    path = os.path.join(os.path.dirname(__file__), "prompts", name)
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def _parse_b1_sections(text: str) -> dict[str, str]:
    """Parse b1_primer.md into a dict keyed by section number (int → str body)."""
    import re

    sections: dict[str, str] = {}
    current_num = None
    current_lines: list[str] = []

    for line in text.splitlines():
        m = re.match(r"^#\s+(\d+)\.\s+", line)
        if m:
            if current_num is not None:
                sections[current_num] = "\n".join(current_lines).strip()
            current_num = int(m.group(1))
            current_lines = [line]
        elif current_num is not None:
            current_lines.append(line)

    if current_num is not None:
        sections[current_num] = "\n".join(current_lines).strip()

    return sections


# Load B1 primer at startup — parsed into section-keyed dict
_B1_PRIMER_TEXT = ""
_B1_SECTIONS: dict[int, str] = {}
try:
    _B1_PRIMER_TEXT = _load_prompt("b1_primer.md")
    _B1_SECTIONS = _parse_b1_sections(_B1_PRIMER_TEXT)
    logger.info("B1 primer loaded: %d sections", len(_B1_SECTIONS))
except Exception as _e:
    logger.warning("B1 primer not loaded: %s", _e)



server_b1_routes.register_b1_routes(
    app,
    server_b1_routes.B1RouteDeps(
        srs_vocab_file=lambda: SRS_VOCAB_FILE,
        vocab_lock_file=lambda: VOCAB_LOCK_FILE,
        filter_b1_words=lambda data: _filter_b1_words(data),
        classify_b1_priority=lambda word, **kwargs: _classify_b1_priority(word, **kwargs),
        audit_b1_batch_with_llm=lambda entries: audit_b1_batch_with_llm(entries),
        b1_classifier_model=lambda: _b1_classifier_model(),
        manual_b1_metadata=lambda entry, priority: _manual_b1_metadata(entry, priority),
        set_b1_second_pass_status=lambda canonical_key, status: _set_b1_second_pass_status(
            canonical_key,
            status,
        ),
        b1_second_pass_lock=_b1_second_pass_lock,
        b1_second_pass_inflight=_b1_second_pass_inflight,
        b1_payload=_b1_payload,
        internal_error_response=_internal_error_response,
    ),
)


def _load_mistake_stats(words: list[str], window: int = 50) -> dict:
    """Read the last `window` entries from mistakes.jsonl for the given words.

    Returns a dict with:
      - error_counts: {error_type: count} for entries matching `words`
      - top_errors: list of (error_type, score) above 0.30 threshold, sorted desc
      - top_tenses: list of tenses most frequent in conjugation errors
    """
    if not os.path.exists(MISTAKES_FILE):
        return {"error_counts": {}, "top_errors": [], "top_tenses": []}

    word_set = {w.lower() for w in words}
    try:
        with open(MISTAKES_FILE, "r", encoding="utf-8") as f:
            lines = f.readlines()
    except OSError:
        return {"error_counts": {}, "top_errors": [], "top_tenses": []}

    # Last `window` entries across all words (global recency window)
    recent = []
    for line in reversed(lines):
        line = line.strip()
        if not line:
            continue
        try:
            recent.append(json.loads(line))
        except json.JSONDecodeError:
            continue
        if len(recent) >= window:
            break

    # Filter to the requested word set
    relevant = [r for r in recent if r.get("word", "").lower() in word_set]

    if not relevant:
        return {"error_counts": {}, "top_errors": [], "top_tenses": []}

    total = len(relevant)
    error_counts: dict[str, int] = {}
    tense_counts: dict[str, int] = {}
    for r in relevant:
        et = r.get("error_type", "word_order")
        error_counts[et] = error_counts.get(et, 0) + 1
        if et == "conjugation" and r.get("tense"):
            t = r["tense"]
            tense_counts[t] = tense_counts.get(t, 0) + 1

    # Smoothed score: count / max(total, 10) — avoids spiking on tiny samples
    denom = max(total, 10)
    top_errors = [
        (et, round(cnt / denom, 3))
        for et, cnt in sorted(error_counts.items(), key=lambda x: -x[1])
        if cnt / denom >= 0.30
    ]
    top_tenses = sorted(tense_counts, key=lambda t: -tense_counts[t])

    return {"error_counts": error_counts, "top_errors": top_errors, "top_tenses": top_tenses}


# Italian preposition whitelist for the `?` placeholder chip in review exercises.
# Contains ONLY simple bare prepositions and preposizioni articolate. Complex /
# adverbial preps (`attraverso`, `dopo`, `senza`, `durante`, …) and time-elided
# forms (`d'estate`, `d'inverno`) are intentionally excluded — they are content
# words with concrete meaning, not prep-pairing pedagogy targets. Hiding them
# turns the exercise into vocabulary guessing AND can hide the SRS-tagged target
# word the user is reviewing.
ITALIAN_PREPOSITIONS = {
    # Simple bare prepositions
    "di",
    "a",
    "da",
    "in",
    "con",
    "su",
    "per",
    "tra",
    "fra",
    # Preposizioni articolate — di + art
    "del",
    "dello",
    "della",
    "dell'",
    "dei",
    "degli",
    "delle",
    # Preposizioni articolate — a + art
    "al",
    "allo",
    "alla",
    "all'",
    "ai",
    "agli",
    "alle",
    # Preposizioni articolate — da + art
    "dal",
    "dallo",
    "dalla",
    "dall'",
    "dai",
    "dagli",
    "dalle",
    # Preposizioni articolate — in + art
    "nel",
    "nello",
    "nella",
    "nell'",
    "nei",
    "negli",
    "nelle",
    # Preposizioni articolate — su + art
    "sul",
    "sullo",
    "sulla",
    "sull'",
    "sui",
    "sugli",
    "sulle",
    # Preposizioni articolate — con + art (modern-Italian-still-used set;
    # `collo`/`cogli`/`colle` are archaic and collide with common nouns
    # ("collo"=neck, "colle"=hill) — excluded.)
    "col",
    "coi",
    "colla",
}
_PROTECTED_PREPOSITION_BIGRAMS = {
    ("a", "memoria"),
    ("a", "piedi"),
    ("a", "posto"),
    ("con", "cura"),
    ("in", "bici"),
    ("in", "macchina"),
    ("in", "piedi"),
}
_PROTECTED_PREP_CHIP_PREFIX = "__protected_prep__:"

# ── Verb → governed preposition reference (Verbi+preposizioni_B1) ──────────────
# Drives the ? preposition slot toward verb-governed prepositions. When a verb
# that governs a preposition appears in a generated sentence, its governed
# preposition (the server already blanks free prepositions) is the answer the
# learner must supply. The reference is the authority used to steer generation.
_PREP_BASE_BY_SURFACE = {
    "di": "di", "del": "di", "dello": "di", "della": "di", "dell'": "di",
    "dei": "di", "degli": "di", "delle": "di",
    "a": "a", "al": "a", "allo": "a", "alla": "a", "all'": "a",
    "ai": "a", "agli": "a", "alle": "a",
    "da": "da", "dal": "da", "dallo": "da", "dalla": "da", "dall'": "da",
    "dai": "da", "dagli": "da", "dalle": "da",
    "in": "in", "nel": "in", "nello": "in", "nella": "in", "nell'": "in",
    "nei": "in", "negli": "in", "nelle": "in",
    "su": "su", "sul": "su", "sullo": "su", "sulla": "su", "sull'": "su",
    "sui": "su", "sugli": "su", "sulle": "su",
    "con": "con", "col": "con", "coi": "con", "colla": "con",
    "per": "per", "tra": "tra", "fra": "fra",
}


def _base_preposition(slot: str) -> str:
    return _PREP_BASE_BY_SURFACE.get(str(slot or "").strip().casefold(), str(slot or "").strip().casefold())


def _load_verb_preposition_governance() -> dict:
    path = os.path.join(os.path.dirname(__file__), "verb_prepositions_b1.json")
    by_verb: dict[str, dict] = {}
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        logger.warning("Verb-preposition governance unavailable: %s", e)
        return by_verb
    for entry in data.get("patterns", []):
        verb = str(entry.get("verb") or "").strip().casefold()
        slot = str(entry.get("slot") or "").strip().casefold()
        if not verb or not slot:
            continue
        rec = by_verb.setdefault(verb, {"base_preps": [], "examples": []})
        base = _base_preposition(slot)
        if base not in rec["base_preps"]:
            rec["base_preps"].append(base)
        rec["examples"].append({"slot": slot, "after": entry.get("after") or []})
    return by_verb


_VERB_PREP_GOVERNANCE = _load_verb_preposition_governance()
# Compact "verb→prep" hint list injected into the generation prompt so the model
# prefers verb+governed-preposition constructions whose preposition we then blank.
_VERB_PREP_PROMPT_PAIRS = sorted(
    f"{verb} {'/'.join(rec['base_preps'])}"
    for verb, rec in _VERB_PREP_GOVERNANCE.items()
)
# Concrete "verb + governed-preposition + complement" phrases (e.g. "parlare del
# mio lavoro", "contare su di te"). Per-card the steerer hands the model ONE of
# these as a ready template — concrete suggestions get far better compliance than
# a generic "use a verb that governs a preposition", and rotating through them
# diversifies the tested preposition beyond the ubiquitous "a".
_VERB_PREP_SUGGESTIONS = sorted(
    {
        " ".join([verb, ex["slot"], *(ex.get("after") or [])]).strip()
        for verb, rec in _VERB_PREP_GOVERNANCE.items()
        for ex in rec.get("examples", [])
        if ex.get("slot")
    }
)


def _governed_base_preps(verb_infinitive: str) -> list[str]:
    """Base prepositions a verb governs (by infinitive), or [] if not in the set."""
    rec = _VERB_PREP_GOVERNANCE.get(str(verb_infinitive or "").strip().casefold())
    return list(rec["base_preps"]) if rec else []


# Supporting (decoupled) conjugation blanks should drill a content verb, not a
# bare copula/possession ("La zuppa è ...", "Ho una macchina"). When essere/avere
# is the reported infinitive it is always that low-value use (compound-tense
# auxiliaries report the content verb's infinitive instead), so we skip it for the
# supporting path only. Reviewed-verb conjugation of essere/avere still proceeds.
_SUPPORTING_CONJ_SKIP_LEMMAS = {"essere", "avere"}


# Clitic pronouns that may sit between a conjugated verb and its governed
# preposition without breaking adjacency (rare, but e.g. "fidati di" vs "ti fidi
# di"). Articles/nouns are NOT here: hitting one means any later preposition is a
# noun-modifier (genitive), not verb-governed, so detection stops.
_VERB_ADJACENT_CLITICS = {"mi", "ti", "si", "ci", "vi", "lo", "la", "li", "le", "ne", "gli"}


def _governed_prep_surface_tokens(
    s: dict,
    ans_words: list[str],
    conj_tokens: list[str],
    inf: str | None,
) -> set[str]:
    """Surface prepositions a *verb* governs — never a genitive noun-modifier.

    The discriminator is position, not a word list: a verb-governed/selected
    preposition sits immediately after the verb (``vado AL cinema``, ``parlo DI
    calcio``, ``torno DA Roma``, ``attaccato AL molo``), whereas a genitive
    noun-modifier follows a *noun* (``paesaggio DELLA Toscana``, ``recensione DEL
    film``). So we blank the first preposition right after the sentence's main verb
    and stop at the first non-preposition content word. This catches verbs beyond
    the 49-entry reference (the reference still steers generation + confirms
    Signal 2) while structurally excluding genitives.

    1. Main-verb adjacency: first preposition immediately after ``conj_tokens``
       (skipping only an intervening clitic pronoun).
    2. Model-marked governance: the model sets ``governed_by`` + ``governed_preposition``,
       confirmed by the reference. Catches a governing verb that is not the
       reported main verb.

    Returns normalized surface tokens (e.g. ``{"al"}``, ``{"di"}``).
    """
    surfaces: set[str] = set()
    norm_words = [_normalize_prep_token(w) for w in ans_words]

    # Signal 1: first preposition directly after the main verb (verb-adjacent).
    if conj_tokens:
        verb_idx = _find_verb_match_indices(ans_words, conj_tokens)
        if verb_idx:
            for j in range(max(verb_idx) + 1, len(norm_words)):
                tok = norm_words[j]
                if tok in ITALIAN_PREPOSITIONS:
                    surfaces.add(tok)
                    break
                if tok not in _VERB_ADJACENT_CLITICS:
                    break  # article/noun/adverb → any later prep is a genitive

    # Signal 2: model-marked governance, confirmed by the reference.
    gov_prep = _normalize_prep_token(s.get("governed_preposition") or "")
    gov_by = str(s.get("governed_by") or "").strip().casefold()
    if (
        gov_prep
        and gov_by
        and gov_prep in ITALIAN_PREPOSITIONS
        and gov_prep in norm_words
        and _base_preposition(gov_prep) in set(_governed_base_preps(gov_by))
    ):
        surfaces.add(gov_prep)

    return surfaces

# Compound tenses for which the LLM must return a multi-token `conjugated_verb`
# (auxiliary + past participle, e.g., "aveva mangiato"). Auxiliary-only responses
# in these tenses are strict-dropped — the matcher cannot recover the participle.
COMPOUND_TENSES = {
    "passato prossimo",
    "trapassato prossimo",
    "futuro anteriore",
    "condizionale passato",
    "congiuntivo passato",
    "congiuntivo trapassato",
}

DEFAULT_RECOGNITION_TENSES = [
    "presente",
    "passato prossimo",
    "imperfetto",
    "futuro semplice",
]
# Tenses the model reliably *produces* with a surface form that matches the label
# it reports. For decoupled (supporting-verb) conjugation we trust s["tense"] for
# the hint without re-deriving the form, so we only allow it for these simple
# tenses. With advanced tenses (condizionale/congiuntivo) the model often keeps a
# presente form but labels it advanced → a hint/answer mismatch; in that case we
# skip the supporting blank and keep the plain word_order card.
# casefold() matches _fold_text() for these clean labels (no punctuation/extra
# spaces) and avoids a forward reference to _fold_text at module load.
_SUPPORTING_CONJ_RELIABLE_TENSES = {t.casefold() for t in DEFAULT_RECOGNITION_TENSES}
RECOGNITION_FALLBACK_TENSES = DEFAULT_RECOGNITION_TENSES + [
    "condizionale presente",
]
KNOWN_RECOGNITION_TENSES = DEFAULT_RECOGNITION_TENSES + [
    "condizionale presente",
    "trapassato prossimo",
    "imperativo",
    "congiuntivo presente",
    "congiuntivo imperfetto",
]
RECOGNITION_MIN_WORDS = 5
RECOGNITION_MAX_WORDS = 8
RECOGNITION_PHRASE_MAX_WORDS = 9
# Phrase targets need at least two context words and a little length slack inside
# the 9-word cap. Longer captures skip until the source SRS item is split.
RECOGNITION_MAX_PHRASE_TARGET_TOKENS = 5
PREPOSITION_SLOT_TARGET_FRACTION = 2  # ~half of items steered to a governed-prep ?
CONJUGATION_BLANK_TARGET_FRACTION = 2  # ~half of word_order items also get a conj blank
# Upper bound on exercises generated per /review/exercises call. Matches the app's
# MAX_REVIEW_BATCH_SIZE so the app-wide review batch size is honored end-to-end
# (a session that reviews N words can get N exercises). Default stays 20.
REVIEW_EXERCISE_MAX_TARGET_COUNT = 60
REVIEW_EXERCISE_LLM_MODEL = os.environ.get(
    "REVIEW_EXERCISE_LLM_MODEL",
    "llama-3.3-70b-versatile",
)
B1_PRIORITY_OPTIONS = {"B1_CORE", "B1_PLUS", "B1_NA"}
DEFAULT_ACTIVE_B1_PRIORITIES = ["B1_CORE", "B1_PLUS"]
TARGET_SHAPE_CLEAN_VERB = "clean_infinitive_verb"
TARGET_SHAPE_SINGLE_TOKEN = "single_lexical_token"
TARGET_SHAPE_FIXED_PHRASE = "fixed_phrase"
EXERCISE_KIND_CONJUGATION = "conjugation"
EXERCISE_KIND_WORD_ORDER = "word_order"
TENSE_POLICY_SELECTED = "selected_tense_used"
TENSE_POLICY_FALLBACK = "fallback_used"
TENSE_POLICY_FIXED_PHRASE = "fixed_phrase_preserved"
TENSE_POLICY_VALUES = {
    TENSE_POLICY_SELECTED,
    TENSE_POLICY_FALLBACK,
    TENSE_POLICY_FIXED_PHRASE,
}
FALLBACK_REASON_SELECTED_TENSE_UNNATURAL = "selected_tense_unnatural_for_target"
FALLBACK_REASON_FIXED_PHRASE = "would_mutate_fixed_phrase"
FALLBACK_REASON_NO_VALID_SENTENCE = "no_valid_b1_sentence_after_retry"
VISIBILITY_CONJUGATED_TARGET = "conjugated_target_for_clean_verb"
VISIBILITY_EXACT_TOKEN = "exact_token_visible"
VISIBILITY_EXACT_PHRASE = "exact_phrase_visible"
_KNOWN_MALFORMED_RECOGNITION_KEYS = {
    "assagio",  # typo for "assaggio"; fail closed until the SRS item is corrected.
    "menubrio",  # malformed capture; fail closed until the SRS item is corrected.
    "marenda",  # typo for "merenda"; fail closed until the SRS item is corrected.
    "orgogleoso",  # typo for "orgoglioso"; fail closed until the SRS item is corrected.
    "alibita",  # typo-like capture for "allibita"; fail closed until corrected.
    "bufo omini",  # malformed capture; fail closed until corrected.
    "corraggio",  # typo for "coraggio"; fail closed until the SRS item is corrected.
    "pacca affetuosa",  # typo for "pacca affettuosa"; fail closed until corrected.
    "per sè",  # wrong accent for "per sé"; fail closed until the SRS item is corrected.
    "sconviniente",  # typo-like form; fail closed until the SRS item is corrected.
    "sodisfatto",  # typo for "soddisfatto"; fail closed until the SRS item is corrected.
    "ti che la pagherai",  # malformed capture of "te la farò pagare"/similar.
}
_KNOWN_MISSING_ACCENT_PHRASE_VARIANTS = {
    # Fail closed until the SRS item is corrected to "è tutto a posto".
    "e tutto a posto",
}
# Exact broad category names/slugs are not concrete B1 scenario anchors.
# Concrete labels such as "Return a defective item" or "Discuss study
# difficulties" should pass; placeholders such as "work_and_study" should not.
_GENERIC_SCENARIO_LABELS = {
    "b1 scenario",
    "daily_routine",
    "expressing opinions",
    "expressing opinions and preferences",
    "family and social interactions",
    "family_and_relationships",
    "family_and_social_life",
    "food and dining",
    "food_and_dining",
    "food_and_restaurants",
    "future_plans",
    "general",
    "general b1",
    "general_b1",
    "generic",
    "health and minor medical issues",
    "health_and_body",
    "health_core",
    "home_and_housing",
    "lavoro e studio",
    "making plans",
    "making_plans",
    "opinions and preferences",
    "opinions_and_preferences",
    "past_experiences",
    "problems_and_solutions",
    "shopping",
    "travel_logistics",
    "uncategorized",
    "work and study",
    "work_and_study",
}
_GENERIC_SCENARIO_LABEL_KEYS = {
    re.sub(r"[\s_]+", " ", label).strip()
    for label in _GENERIC_SCENARIO_LABELS
}
_MALFORMED_PRIORITY_REASON_RE = re.compile(
    r"\b(?:malformed|misspell\w*|typo(?:-like)?)\b",
    re.IGNORECASE,
)
_NOT_MALFORMED_PRIORITY_REASON_RE = re.compile(
    r"\bnot\s+(?:a\s+)?(?:malformed|misspell\w*|misspelled|typo(?:-like)?)\b",
    re.IGNORECASE,
)


@dataclass
class ExerciseSkip:
    canonical_key: str
    stage: str
    reason_code: str
    field: str = ""
    retryable: bool = False

    def as_dict(self) -> dict:
        return {
            "canonical_key": self.canonical_key,
            "stage": self.stage,
            "reason_code": self.reason_code,
            "field": self.field,
            "retryable": self.retryable,
        }


@dataclass
class ExerciseSpec:
    canonical_key: str
    target_text: str
    target_shape: str
    exercise_kind: str
    visibility_rule: str
    required_tense: str | None
    tense_enforced: bool
    target_entry: dict
    b1_priority: str
    b1_category: str
    scenario_id: str
    allowed_scenario_labels: list[str] = field(default_factory=list)
    allowed_functions: list[str] = field(default_factory=list)
    register_notes: list[str] = field(default_factory=list)
    recommended_vocab: list[str] = field(default_factory=list)
    reference_example: str = ""
    reference_translation: str = ""
    # Per-spec bounds let phrase exercises use a larger window than clean verbs.
    min_words: int = RECOGNITION_MIN_WORDS
    max_words: int = RECOGNITION_MAX_WORDS
    slot_requirements: dict = field(default_factory=dict)

    def as_context(self) -> dict:
        return {
            "word": self.canonical_key,
            "target_key": self.canonical_key,
            "required_tense": self.required_tense,
            "tense_enforced": self.tense_enforced,
            "scenario_id": self.scenario_id,
            # Internal validators still use the historical allowed_* keys.
            # The LLM payload exposes these as hints instead.
            "allowed_scenarios": self.allowed_scenario_labels,
            "allowed_functions": self.allowed_functions,
            "target_entry": self.target_entry,
            "exercise_kind": self.exercise_kind,
            "visibility_rule": self.visibility_rule,
        }

    def as_llm_item(self) -> dict:
        return {
            "word": self.canonical_key,
            "target_text": self.target_text,
            "type": "verb"
            if self.exercise_kind == EXERCISE_KIND_CONJUGATION
            else "phrase"
            if self.target_shape == TARGET_SHAPE_FIXED_PHRASE
            else "noun",
            "target_shape": self.target_shape,
            "exercise_kind": self.exercise_kind,
            "visibility_rule": self.visibility_rule,
            "required_tense": self.required_tense,
            "tense": self.required_tense,
            "tense_enforced": self.tense_enforced,
            "b1_priority": self.b1_priority,
            "b1_category": self.b1_category,
            "scenario_id": self.scenario_id,
            "category_name_for_context_only": self.b1_category,
            "scenario_hints": self.allowed_scenario_labels,
            "communicative_function_hints": self.allowed_functions,
            "register_notes": self.register_notes,
            "recommended_vocab": self.recommended_vocab,
            "reference_example": self.reference_example,
            "reference_translation": self.reference_translation,
            # The LLM receives the same bounds enforced by validation.
            "min_words": self.min_words,
            "max_words": self.max_words,
            "slot_requirements": self.slot_requirements,
            "style": (
                "short conversational B1 line; one spoken idea; "
                "use at most one advanced tense pattern"
            ),
            "scenario_first_instruction": (
                "Prefer the scenario and function hints when they fit naturally, "
                "but any common B1 exam scenario is acceptable. If tense_enforced "
                "is true, the Italian verb form must match required_tense exactly. "
                "If exercise_kind is conjugation, conjugate the target verb itself "
                "using one enabled tense. If exercise_kind is word_order, use a "
                "natural supporting verb from enabled_tenses and preserve the "
                "target visibility rule. For fixed/idiomatic targets, do not change "
                "the target expression's tense, person, words, clitics, apostrophes, "
                "or accents. First use the exact phrase as the tense-bearing verb "
                "if it naturally carries an enabled tense; otherwise add the "
                "simplest natural visible supporting verb in enabled_tenses. If "
                "that would distort the sentence, preserve the exact phrase "
                "unchanged in a normal B1 sentence. If "
                "slot_requirements.prefer_preposition_slot "
                "is true, include one natural simple/articulated preposition that "
                "the server can turn into a ? blank. For fixed phrases, include "
                "at least two visible context words outside the phrase. Use "
                f"{self.min_words}-{self.max_words} visible words."
            ),
        }

# Free-standing clitic chips that may precede a clitic-prefix chip in the
# scrambled list. When present, we defer matching to avoid stranding the clitic.
_FREE_CLITICS = {"ce", "ne", "mi", "ti", "ci", "vi", "si", "me", "te", "se"}

# Apostrophe-trailing proclitic prefixes attached to a verb form
# (e.g. "l'ho", "m'ha", "gliel'aveva").
_CLITIC_PREFIXES = ("l'", "m'", "t'", "s'", "v'", "n'", "gliel'")

# B1 exercise guardrails: advanced tenses are allowed, but we do not want
# grammar-showcase sentences that stack relative clauses, temporal clauses,
# modal subjunctives, and abstract pronouns into one chip puzzle.
_B1_OVERCOMPLEX_PHRASES = (
    "tutto quello che",
    "ciò che",
)
_B1_SUBORDINATE_MARKERS = {"che", "quando", "mentre", "se", "appena", "perché", "perche"}
_B1_MODAL_SUBJUNCTIVE_INF_RE = re.compile(
    r"\bpotess(?:i|e|imo|ero)\s+\w+(?:are|ere|ire)\b", re.IGNORECASE
)
_SINGLE_INFINITIVE_RE = re.compile(r"^[a-zàèéìòù]+(?:are|ere|ire|rre)$", re.IGNORECASE)
# Reflexive infinitives (affacciarsi, accorgersi, vestirsi). Treated as clean-verb
# conjugation targets, conjugated with a proclitic ("mi affaccio") in the sentence.
_REFLEXIVE_INFINITIVE_RE = re.compile(r"^[a-zàèéìòù]+(?:arsi|ersi|irsi)$", re.IGNORECASE)
# Proclitic pronouns that precede a conjugated verb and must be stripped before
# the single-verb tense recognizer runs (mi/ti/si/ci/vi + the ce/ne/me/te/se set).
_PROCLITIC_TOKENS = frozenset(
    {"mi", "ti", "si", "ci", "vi", "ce", "ne", "me", "te", "se", "lo", "la", "li", "le", "gli"}
)


def _reflexive_base_infinitive(key: str) -> str:
    """Map a reflexive infinitive to its base (-arsi->-are, etc.); else unchanged."""
    k = (key or "").strip().casefold()
    for suffix, base in (("arsi", "are"), ("ersi", "ere"), ("irsi", "ire")):
        if k.endswith(suffix):
            return k[: -len(suffix)] + base
    return k


def _is_reflexive_infinitive_key(key: str) -> bool:
    return bool(_REFLEXIVE_INFINITIVE_RE.fullmatch((key or "").strip().casefold()))


def _strip_leading_proclitics(tokens: list[str]) -> list[str]:
    """Drop up to two leading proclitic pronouns so the verb form can be checked.

    "mi affaccio" -> ["affaccio"]; "me ne vado" -> ["vado"]. Never strips the last
    remaining token, so an all-clitic input is left intact.
    """
    out = list(tokens)
    removed = 0
    while removed < 2 and len(out) > 1 and _fold_text(out[0]) in _PROCLITIC_TOKENS:
        out = out[1:]
        removed += 1
    return out
_B1_GRAMMAR_SHOWCASE_PATTERNS = (
    re.compile(r"\bsar(?:à|a|anno|ebbe)\s+(?:scorso|passato|passati)\b", re.IGNORECASE),
    re.compile(r"\bsarebbe\s+(?:fastidioso|bello|inaspettato)\b", re.IGNORECASE),
    re.compile(r"\baffront\w*\s+(?:le\s+)?(?:sfide|paure|problemi?)\b", re.IGNORECASE),
    re.compile(r"\bsuper\w*\s+(?:le\s+)?paure\b", re.IGNORECASE),
    re.compile(r"\bpossibilit[àa]\s+di\s+vincere\b", re.IGNORECASE),
    re.compile(r"\bprima\s+o\s+poi\b.*\b(?:affront\w*|problema|situazione)\b", re.IGNORECASE),
    re.compile(r"\b(?:sfide|destino|sogni)\b", re.IGNORECASE),
    re.compile(r"\b(?:il|lo|la|un|uno|una)\s+scorso\b", re.IGNORECASE),
)
_B1_VAGUE_NOUNS = {"problema", "problemi", "situazione", "possibilità", "possibilita"}
_B1_CONCRETE_ACTION_ANCHORS = {
    "allergia",
    "allergie",
    "anello",
    "appartamento",
    "appuntamento",
    "attrezzatura",
    "autobus",
    "bagagli",
    "bagaglio",
    "bagno",
    "biglietto",
    "bolletta",
    "borsa",
    "carta",
    "cartina",
    "casa",
    "cena",
    "centro",
    "colazione",
    "collega",
    "colloquio",
    "comune",
    "conto",
    "corso",
    "cucina",
    "documento",
    "esame",
    "farmacia",
    "fermata",
    "hotel",
    "indirizzo",
    "letto",
    "lavoro",
    "lezione",
    "menu",
    "medico",
    "modulo",
    "negozio",
    "orario",
    "pacco",
    "paesaggio",
    "pratica",
    "pratiche",
    "prenotazione",
    "progetto",
    "ricevuta",
    "rimborso",
    "ristorante",
    "rumore",
    "scuola",
    "scontrino",
    "stazione",
    "stanza",
    "tavolo",
    "treno",
    "ufficio",
    "valigia",
    "visita",
}
_B1_LOW_CONTEXT_COPULA_RE = re.compile(
    r"^(?:è|era|sono|siamo|sei|erano|sarà|saranno|c'è|ce)\s+"
    r"(?:(?:stato|stata|stati|state)\s+)?"
    r"(?:(?:un|una|uno|il|la|lo|i|gli|le)\s+)?"
    r"[\wàèéìòù']+(?:\s+[\wàèéìòù']+){0,2}$",
    re.IGNORECASE,
)
_B1_NOUN_COPULA_ADJECTIVE_RE = re.compile(
    r"^(?:(?:il|lo|la|i|gli|le|un|uno|una)\s+)"
    r"(?:(?:mio|mia|miei|mie|tuo|tua|tuoi|tue|suo|sua|suoi|sue|nostro|nostra|nostri|nostre|vostro|vostra|vostri|vostre)\s+)?"
    r"[\wàèéìòù']+(?:\s+[\wàèéìòù']+)?\s+"
    r"(?:è|era|sono|erano|sarà|saranno)\s+"
    r"[\wàèéìòù']+\s*$",
    re.IGNORECASE,
)
_B1_BAD_TARGET_USAGE_PATTERNS = (
    (
        "bad cura frame",
        re.compile(r"\bho\s+bisogno\s+di\s+cura(?:\s+medica)?\b", re.IGNORECASE),
    ),
    (
        "bad intorno collocation",
        re.compile(r"\bvivo\s+intorno\s+(?:a|al|alla|allo|all'|ai|agli|alle)\b", re.IGNORECASE),
    ),
    ("bad sponda del lago collocation", re.compile(r"\bsponda\s+del\s+lago\b", re.IGNORECASE)),
    ("vague foglio frame", re.compile(r"\brichiede\s+un\s+foglio\b", re.IGNORECASE)),
    ("bad consegna time copula", re.compile(r"\bla\s+consegna\s+è\s+(?:alle|a)\b", re.IGNORECASE)),
    ("bad tappeto possession frame", re.compile(r"\bil\s+mio\s+salotto\s+ha\s+un\s+tappeto\b", re.IGNORECASE)),
    ("bad accrescere register", re.compile(r"\baccresciut[oaie]\s+la\s+mia\s+produttivit[àa]\b", re.IGNORECASE)),
    ("ambiguous le fa vedere subject", re.compile(r"\blui\s+le\s+fa\s+vedere\b", re.IGNORECASE)),
    ("bad alle 14 routine", re.compile(r"\bmi\s+sveglio\s+alle\s+14\s+circa\b", re.IGNORECASE)),
    (
        "bad mestiere location frame",
        re.compile(
            r"\b(?:nel|nella|nello|nei|negli|nelle)\s+(?:mio\s+)?mestiere\b",
            re.IGNORECASE,
        ),
    ),
    (
        "definition-like work frame",
        re.compile(
            r"\b(?:il|lo|la|un|uno|una)\s+[\wàèéìòù']+\s+"
            r"(?:è|e|sono)\s+(?:il|lo|la|un|uno|una)\s+mio\s+lavoro\b",
            re.IGNORECASE,
        ),
    ),
)

_REVIEW_TARGET_OVERRIDES = {
    "sponda": {
        "scenario_id": "travel_logistics",
        "allowed_scenarios": ["Describe a walk by a river"],
        "allowed_functions": ["description", "narration"],
        "reference_example": "Cammino lungo la sponda del fiume.",
        "reference_translation": "I walk along the river bank.",
    },
    "raggiungere": {
        "scenario_id": "travel_logistics",
        "allowed_scenarios": ["Describe how you get to the station"],
        "allowed_functions": ["description"],
        "reference_example": "Raggiungo la stazione a piedi oggi.",
        "reference_translation": "I reach the station on foot today.",
    },
    "accrescere": {
        "scenario_id": "work_and_study",
        "allowed_scenarios": ["Talk about a course or lesson"],
        "allowed_functions": ["description", "explanation"],
        "reference_example": "Il corso accresce la mia sicurezza.",
        "reference_translation": "The course increases my confidence.",
    },
    "un tappeto": {
        "scenario_id": "home_and_housing",
        "allowed_scenarios": ["Describe a room at home"],
        "allowed_functions": ["description"],
        "reference_example": "Ho comprato un tappeto per casa.",
        "reference_translation": "I bought a rug for home.",
    },
    "sorriso": {
        "scenario_id": "family_and_relationships",
        "allowed_scenarios": ["Describe how someone feels"],
        "allowed_functions": ["description", "emotion"],
        "reference_example": "Il suo sorriso mi ha rassicurato.",
        "reference_translation": "His smile reassured me.",
    },
    "soffice": {
        "scenario_id": "food_and_restaurants",
        "allowed_scenarios": ["Describe food at a table"],
        "allowed_functions": ["description", "opinion"],
        "reference_example": "Questo pane soffice piace ai bambini.",
        "reference_translation": "This soft bread appeals to the children.",
    },
    "intorno": {
        "scenario_id": "daily_routine",
        "allowed_scenarios": ["Describe your morning walk"],
        "allowed_functions": ["description", "narration"],
        "reference_example": "Cammino intorno al parco ogni mattina.",
        "reference_translation": "I walk around the park every morning.",
    },
    "appena": {
        "scenario_id": "daily_routine",
        "allowed_scenarios": ["Describe your morning routine"],
        "allowed_functions": ["narration", "description"],
        "reference_example": "Appena arrivo, ti chiamo subito.",
        "reference_translation": "As soon as I arrive, I call you right away.",
    },
    "arredare": {
        "scenario_id": "home_and_housing",
        "allowed_scenarios": ["Describe furnishing a room at home"],
        "allowed_functions": ["description", "narration"],
        "reference_example": "Arredavo il salotto con cura.",
        "reference_translation": "I used to furnish the living room with care.",
    },
    "cura": {
        "scenario_id": "health_and_body",
        "allowed_scenarios": ["Discuss treatment with a doctor"],
        "allowed_functions": ["description", "explanation"],
        "reference_example": "La cura inizia domani mattina.",
        "reference_translation": "The treatment starts tomorrow morning.",
    },
    "le fa vedere": {
        "scenario_id": "home_and_housing",
        "allowed_scenarios": ["Show someone a room at home"],
        "allowed_functions": ["description", "narration"],
        "reference_example": "Maria le fa vedere la stanza.",
        "reference_translation": "Maria shows her the room.",
    },
    "foglio": {
        "scenario_id": "public_offices",
        "allowed_scenarios": ["Fill in a form at an office"],
        "allowed_functions": ["description", "request"],
        "reference_example": "Compilo il foglio in comune.",
        "reference_translation": "I fill in the form at city hall.",
    },
    "consegna": {
        "scenario_id": "work_and_study",
        "allowed_scenarios": ["Talk about a delivery deadline"],
        "allowed_functions": ["description", "plan"],
        "reference_example": "La consegna arriva domani mattina.",
        "reference_translation": "The delivery arrives tomorrow morning.",
    },
    "trascorrere": {
        "scenario_id": "making_plans",
        "allowed_scenarios": ["Suggest how to spend the weekend"],
        "allowed_functions": ["suggestion"],
        "reference_example": "Trascorri il weekend con noi.",
        "reference_translation": "Spend the weekend with us.",
    },
    "suona il campanello": {
        "scenario_id": "home_and_housing",
        "allowed_scenarios": ["Answer the door at home"],
        "allowed_functions": ["narration", "description"],
        "reference_example": "Il postino suona il campanello.",
        "reference_translation": "The mail carrier rings the doorbell.",
    },
    "estive": {
        "scenario_id": "travel_logistics",
        "allowed_scenarios": ["Discuss summer travel plans"],
        "allowed_functions": ["description", "plan"],
        "reference_example": "Le vacanze estive iniziano a giugno.",
        "reference_translation": "The summer holidays start in June.",
    },
    "alle 14 circa": {
        "scenario_id": "making_plans",
        "allowed_scenarios": ["Confirm a meeting time"],
        "allowed_functions": ["plan", "description"],
        "reference_example": "Ci incontriamo alle 14 circa.",
        "reference_translation": "We meet around 2 pm.",
    },
}
_B1_BAD_FAMILY_ARTICLE_RE = re.compile(
    r"\b(?:il|lo|la)\s+"
    # `loro` intentionally omitted: Italian requires the article in `il loro padre`.
    r"(?:mio|mia|tuo|tua|suo|sua|nostro|nostra|vostro|vostra)\s+"
    r"(?:padre|madre|fratello|sorella|figlio|figlia|marito|moglie|nonno|nonna|zio|zia|cugino|cugina)\b"
    r"(?:\s+([\wàèéìòù']+))?",
    re.IGNORECASE,
)
_B1_ALLOWED_FAMILY_MEMBER_MODIFIERS = {
    "adottiva",
    "adottivo",
    "anziana",
    "anziano",
    "gemella",
    "gemello",
    "grande",
    "maggiore",
    "minore",
    "piccolo",
    "piccola",
    "preferita",
    "preferito",
}
_B1_FAMILY_MEMBER_CLAUSE_CONTINUATIONS = {
    "abita",
    "era",
    "è",
    "e",
    "fa",
    "ha",
    "lavora",
    "prepara",
    "sta",
    "studia",
    "va",
    "viene",
    "vive",
    "vivono",
}
_B1_INCOMPLETE_FUNCTION_WORD_RE = re.compile(
    r"\b(?:ho|hai|ha|abbiamo|avete|hanno|faccio|fai|fa|facciamo|fate|fanno)\s+"
    r"(?:fatto\s+)?(?:almeno|almeno\s+qualcosa|verso|prima\s+o\s+poi)\b$",
    re.IGNORECASE,
)
_B1_SCORSO_TIME_RE = re.compile(
    r"\b(?:anno|mese|settimana|weekend|giorno|volta|estate|inverno|primavera|autunno)\s+"
    r"scors[oaie]\b",
    re.IGNORECASE,
)
_B1_CONDITIONAL_PRESENT_FORM_RE = re.compile(
    r"\b(?:sar|avr|far|andr|verr|dovr|potr|vorr|sapr|vedr|star|dar|"
    r"[\wàèéìòù']+(?:ar|er|ir))(?:ei|esti|ebbe|emmo|este|ebbero)\b",
    re.IGNORECASE,
)
_B1_FUTURE_SIMPLE_FORM_RE = re.compile(
    r"\b(?:sar|avr|far|andr|verr|dovr|potr|vorr|sapr|vedr|star|dar|"
    r"[\wàèéìòù']+(?:ar|er|ir))(?:ò|o|ai|à|a|emo|ete|anno)\b",
    re.IGNORECASE,
)
_COMMON_PRESENT_FORMS_FOR_TENSE_GUARD = {
    "è",
    "sono",
    "sei",
    "siamo",
    "siete",
    "ho",
    "hai",
    "ha",
    "abbiamo",
    "avete",
    "hanno",
    "sto",
    "stai",
    "sta",
    "stiamo",
    "stanno",
    "vado",
    "vai",
    "va",
    "andiamo",
    "andate",
    "vanno",
}
_B1_IMPERFETTO_FORM_RE = re.compile(
    r"\b[\wàèéìòù']+(?:vo|vi|va|vamo|vate|vano)\b",
    re.IGNORECASE,
)
_B1_CONGIUNTIVO_IMPERFETTO_FORM_RE = re.compile(
    r"\b[\wàèéìòù']+(?:ssi|sse|ssimo|ste|ssero)\b",
    re.IGNORECASE,
)
_B1_CONGIUNTIVO_PRESENTE_FORM_RE = re.compile(
    r"\b[\wàèéìòù']+(?:i|a|iamo|iate|ino)\b",
    re.IGNORECASE,
)
_PASSATO_PROSSIMO_AUXILIARIES = {
    "ho",
    "hai",
    "ha",
    "abbiamo",
    "avete",
    "hanno",
    "sono",
    "sei",
    "è",
    "e",
    "siamo",
    "siete",
}
_TRAPASSATO_PROSSIMO_AUXILIARIES = {
    "avevo",
    "avevi",
    "aveva",
    "avevamo",
    "avevate",
    "avevano",
    "ero",
    "eri",
    "era",
    "eravamo",
    "eravate",
    "erano",
}
_IMPERFETTO_IRREGULARS = _TRAPASSATO_PROSSIMO_AUXILIARIES | {
    "facevo",
    "facevi",
    "faceva",
    "facevamo",
    "facevate",
    "facevano",
}
_CONGIUNTIVO_PRESENTE_IRREGULARS = {
    "sia",
    "siano",
    "abbia",
    "abbiano",
    "vada",
    "vadano",
    "venga",
    "vengano",
    "faccia",
    "facciano",
    "stia",
    "stiano",
    "possa",
    "possano",
    "debba",
    "debbano",
    "voglia",
    "vogliano",
}
_COMMON_PAST_PARTICIPLES = {
    "aperto",
    "chiesto",
    "chiuso",
    "detto",
    "dipinto",
    "fatto",
    "letto",
    "messo",
    "morto",
    "nato",
    "offerto",
    "perso",
    "preso",
    "ripreso",
    "risposto",
    "rimasto",
    "scritto",
    "stato",
    "successo",
    "venuto",
    "visto",
}
_B1_BAD_REFLEXIVE_INFINITIVE_RE = re.compile(
    r"\b(?:mi|ti|si|ci|vi)\s+[\wàèéìòù']+(?:armi|erti|ersi|arci|erci|irci|arsi|ersi|irsi)\b",
    re.IGNORECASE,
)
_B1_TRAILING_AUXILIARY_RE = re.compile(
    r"\b(?:sono|sei|è|e|era|erano|sarà|sara|sarebbe|ho|hai|ha|abbiamo|avete|hanno)$",
    re.IGNORECASE,
)
_B1_TRAILING_MOTION_PARTICIPLE_RE = re.compile(
    r"\b(?:sono|sei|è|e|siamo|siete|era|erano)\s+"
    r"(?:andato|andata|andati|andate|arrivato|arrivata|arrivati|arrivate|"
    r"partito|partita|partiti|partite)$",
    re.IGNORECASE,
)
SUPPLEMENTAL_B1_SCENARIO_FAMILIES = [
    "public offices/documents",
    "post office/bank/payment",
    "phone/email messages",
    "transport disruption",
    "hotel/accommodation problem",
    "returns/refunds/complaints",
    "repairs/services",
    "weather changing plans",
    "personal opinion with reason",
    "short past narrative",
]


def _passes_b1_exercise_complexity_guard(sentence: str) -> bool:
    normalized = " " + re.sub(r"\s+", " ", sentence.casefold()).strip(" .!?,;:") + " "
    if any(phrase in normalized for phrase in _B1_OVERCOMPLEX_PHRASES):
        return False
    if _B1_MODAL_SUBJUNCTIVE_INF_RE.search(normalized):
        return False
    tokens = re.findall(r"\b[\wàèéìòù']+\b", normalized, flags=re.IGNORECASE)
    marker_count = sum(token in _B1_SUBORDINATE_MARKERS for token in tokens)
    return marker_count <= 1


_ITALIAN_WORD_TOKEN_RE = re.compile(r"\b[\wàèéìòù']+\b", re.IGNORECASE)


def _exercise_answer_chips(sentence: str) -> list[str]:
    """Return learner-visible word chips while preserving surface accents."""
    return _ITALIAN_WORD_TOKEN_RE.findall(str(sentence or "").strip())


def _recognition_sentence_word_count(sentence: str) -> int:
    """Count learner-visible words for recognition sentence length limits."""
    return len(_exercise_answer_chips(sentence))


def _recognition_length_rejection_reason(
    sentence: str,
    min_words: int = RECOGNITION_MIN_WORDS,
    max_words: int = RECOGNITION_MAX_WORDS,
) -> str | None:
    return _recognition_length_rejection_reason_for_bounds(
        sentence,
        min_words,
        max_words,
    )


def _recognition_length_rejection_reason_for_spec(
    spec: ExerciseSpec,
    sentence: str,
) -> str | None:
    return _recognition_length_rejection_reason_for_bounds(
        sentence,
        spec.min_words,
        spec.max_words,
    )


def _recognition_length_rejection_reason_for_bounds(
    sentence: str,
    min_words: int,
    max_words: int,
) -> str | None:
    count = _recognition_sentence_word_count(sentence)
    if count < min_words or count > max_words:
        return f"sentence has {count} words; target {min_words}-{max_words}"
    return None


def _load_review_b1_curriculum() -> dict:
    """Load the structured B1 scenario/function curriculum for recognition drills."""
    try:
        return b1_curriculum.load_curriculum()
    except Exception as e:
        logger.warning("Review B1 curriculum unavailable: %s", e)
        return {"version": "unavailable", "categories": []}


def _category_by_id(curriculum: dict, category_id: str | None) -> dict | None:
    if not category_id:
        return None
    return b1_curriculum.get_category(curriculum, category_id)


def _normalize_b1_priorities(values, fallback: list[str] | None = None) -> list[str]:
    """Normalize app Review B1 priority settings for exercise eligibility."""
    if fallback is None:
        fallback = DEFAULT_ACTIVE_B1_PRIORITIES
    if values is None:
        return list(fallback)
    if isinstance(values, str):
        raw_values = values.split(",")
    elif isinstance(values, list):
        raw_values = values
    else:
        raw_values = []

    normalized: list[str] = []
    for value in raw_values:
        priority = str(value or "").strip().upper()
        if priority in B1_PRIORITY_OPTIONS and priority not in normalized:
            normalized.append(priority)
    # NB: explicit empty/all-invalid intentionally returns [] (an empty active set),
    # which makes _compile_exercise_spec skip every word with reason
    # b1_priority_disabled — a deliberate, tested "disable all" capability, not a
    # silent failure (the skip reason is surfaced). The app guarantees >=1 priority
    # (toggleB1Priority blocks emptying) and only None means "use the default".
    return normalized


def _exercise_skip(
    canonical_key: str,
    stage: str,
    reason_code: str,
    *,
    field: str = "",
    retryable: bool = False,
) -> ExerciseSkip:
    return ExerciseSkip(
        canonical_key=canonical_key,
        stage=stage,
        reason_code=reason_code,
        field=field,
        retryable=retryable,
    )


def _entry_b1_priority(entry: dict) -> str:
    return str(vocab_store.entry_b1_priority(entry) or "").strip().upper()


def _entry_b1_category(entry: dict) -> str:
    metadata = entry.get("b1_metadata") or {}
    return str(entry.get("b1_category") or metadata.get("b1_category") or "").strip()


def _entry_b1_priority_reason(entry: dict) -> str:
    metadata = entry.get("b1_metadata") or {}
    return str(
        entry.get("b1_priority_reason") or metadata.get("b1_priority_reason") or ""
    ).casefold()


def _is_obviously_malformed_recognition_key(key: str, entry: dict | None = None) -> bool:
    clean_key = str(key or "").strip().casefold()
    if clean_key in _KNOWN_MALFORMED_RECOGNITION_KEYS:
        return True
    if not entry:
        return False
    reason = _entry_b1_priority_reason(entry)
    reason_without_negated_terms = _NOT_MALFORMED_PRIORITY_REASON_RE.sub(
        "",
        reason,
    )
    return bool(_MALFORMED_PRIORITY_REASON_RE.search(reason_without_negated_terms))


def _is_missing_accent_phrase_variant(key: str) -> bool:
    return str(key or "").strip().casefold() in _KNOWN_MISSING_ACCENT_PHRASE_VARIANTS


def _entry_target_shape_override(entry: dict | None) -> str:
    metadata = (entry or {}).get("b1_metadata") or {}
    override = str(
        (entry or {}).get("target_shape_override")
        or metadata.get("target_shape_override")
        or ""
    ).strip()
    if override in {
        TARGET_SHAPE_CLEAN_VERB,
        TARGET_SHAPE_SINGLE_TOKEN,
        TARGET_SHAPE_FIXED_PHRASE,
    }:
        return override
    return ""


def _phrase_target_token_count(target: str) -> int:
    return len(_word_tokens(target))


def _word_bounds_for_target_shape(target_shape: str, target_text: str) -> tuple[int, int]:
    if target_shape == TARGET_SHAPE_FIXED_PHRASE:
        phrase_tokens = _phrase_target_token_count(target_text)
        return (
            max(RECOGNITION_MIN_WORDS, phrase_tokens + 2),
            RECOGNITION_PHRASE_MAX_WORDS,
        )
    return RECOGNITION_MIN_WORDS, RECOGNITION_MAX_WORDS


def _phrase_token_matches(sentence_token: str, target_token: str) -> bool:
    """A phrase token matches exactly, or via an elided article/preposition chip.

    Lets a phrase target survive when one of its words is hidden behind an elision
    (e.g. target "angolino nascosto" inside "...nell'angolino nascosto").
    """
    return sentence_token == target_token or _elision_stem(sentence_token) == target_token


def _target_phrase_spans(target: str, sentence: str) -> list[tuple[int, int]]:
    target_tokens = _word_tokens(target)
    sentence_tokens = _word_tokens(sentence)
    if not target_tokens or not sentence_tokens:
        return []
    width = len(target_tokens)
    spans: list[tuple[int, int]] = []
    for idx in range(len(sentence_tokens) - width + 1):
        if all(
            _phrase_token_matches(sentence_tokens[idx + j], target_tokens[j])
            for j in range(width)
        ):
            spans.append((idx, idx + width))
    return spans


def _phrase_surface_tokens_for_exact_match(value: str) -> list[str]:
    # Lowercase and trim boundary punctuation, but deliberately preserve accents.
    return [token.casefold().strip(" .!?,;:") for token in _exercise_answer_chips(value)]


def _target_phrase_visibility_rejection_reason(
    target: str,
    sentence: str,
) -> str | None:
    spans = _target_phrase_spans(target, sentence)
    if not spans:
        return "target_not_visible"
    if len(spans) > 1:
        return "target_visibility_ambiguous"
    surface_sensitive = any(ch in target for ch in "àèéìòù'")
    if surface_sensitive:
        start, end = spans[0]
        target_surface = _phrase_surface_tokens_for_exact_match(target)
        sentence_surface = _phrase_surface_tokens_for_exact_match(sentence)
        if len(sentence_surface) != len(_word_tokens(sentence)):
            return "target_not_visible"
        if sentence_surface[start:end] != target_surface:
            return "target_not_visible"
    return None


def _tokens_outside_unique_target_phrase_span(sentence: str, target: str) -> list[str]:
    tokens = _word_tokens(sentence)
    spans = _target_phrase_spans(target, sentence)
    if len(spans) != 1:
        return tokens
    start, end = spans[0]
    return tokens[:start] + tokens[end:]


def _token_is_auxiliary_or_cliticized_auxiliary(token: str, auxiliaries: set[str]) -> bool:
    folded = _fold_text(token)
    if folded in auxiliaries:
        return True
    for prefix in _CLITIC_PREFIXES:
        if folded.startswith(prefix) and folded.removeprefix(prefix) in auxiliaries:
            return True
    return False


def _target_phrase_used_in_external_compound_reason(
    spec: ExerciseSpec,
    sentence: str,
) -> str | None:
    if spec.visibility_rule != VISIBILITY_EXACT_PHRASE:
        return None
    spans = _target_phrase_spans(spec.canonical_key, sentence)
    if len(spans) != 1:
        return None
    tokens = _word_tokens(sentence)
    start, end = spans[0]
    auxiliaries = _PASSATO_PROSSIMO_AUXILIARIES | _TRAPASSATO_PROSSIMO_AUXILIARIES
    adjacent_outside_tokens = tokens[max(0, start - 1) : start] + tokens[end : end + 1]
    for token in tokens[start:end]:
        if not _token_is_auxiliary_or_cliticized_auxiliary(token, auxiliaries):
            continue
        for nearby in adjacent_outside_tokens:
            if _looks_like_past_participle(nearby):
                return "target phrase auxiliary paired with outside participle"
    return None


def _override_value(target_override: dict, field: str, default):
    if field in target_override:
        return target_override[field]
    return default


def _is_b1_recognition_candidate(
    entry: dict,
    curriculum: dict,
    active_b1_priorities: list[str] | None = None,
) -> bool:
    key = str(entry.get("canonical_key") or "").strip().casefold()
    if _is_obviously_malformed_recognition_key(
        key,
        entry,
    ) or _is_missing_accent_phrase_variant(key):
        return False

    active = set(_normalize_b1_priorities(active_b1_priorities))
    priority = _entry_b1_priority(entry)
    if priority not in active:
        return False

    category_id = _entry_b1_category(entry)
    if not category_id or category_id == "uncategorized":
        return False
    return _category_by_id(curriculum, category_id) is not None


def _normalize_grammar_function_tenses(values: list[str]) -> set[str]:
    normalized: set[str] = set()
    for value in values:
        v = str(value).casefold()
        if "present tense" in v or v == "presente":
            normalized.add("presente")
        if "passato prossimo" in v:
            normalized.add("passato prossimo")
        if "imperfetto" in v:
            normalized.add("imperfetto")
        if "future" in v or "futuro" in v:
            normalized.add("futuro semplice")
        if "conditional" in v or "condizionale" in v:
            normalized.add("condizionale presente")
        if "imperative" in v or "imperativo" in v:
            normalized.add("imperativo")
        if "trapassato" in v:
            normalized.add("trapassato prossimo")
        if "subjunctive" in v or "congiuntivo" in v:
            normalized.add("congiuntivo presente")
    return normalized


def _required_tense_quota(tense_pool: list[str], count: int) -> list[str]:
    """Return a balanced per-session required-tense sequence from enabled settings."""
    enabled = [t for t in tense_pool if t in KNOWN_RECOGNITION_TENSES]
    if not enabled:
        enabled = list(DEFAULT_RECOGNITION_TENSES)
    if count <= 0:
        return []

    quota: list[str] = []
    while len(quota) < count:
        quota.extend(enabled)
    return quota[:count]


def _target_shape_for_key(key: str, entry: dict | None) -> str:
    clean_key = str(key or "").strip().casefold()
    target_override = _REVIEW_TARGET_OVERRIDES.get(clean_key, {})
    override = str(
        target_override.get("target_shape_override")
        or _entry_target_shape_override(entry)
        or ""
    ).strip()
    if override in {
        TARGET_SHAPE_CLEAN_VERB,
        TARGET_SHAPE_SINGLE_TOKEN,
        TARGET_SHAPE_FIXED_PHRASE,
    }:
        return override
    va = (entry or {}).get("verb_analysis") or {}
    raw_is_verb = bool(va.get("is_verb"))
    if raw_is_verb and _is_single_infinitive_key(clean_key):
        return TARGET_SHAPE_CLEAN_VERB
    # A reflexive infinitive (-arsi/-ersi/-irsi) is an unambiguous verb signal;
    # drill it as a conjugation ("affacciarsi" -> "mi affaccio") rather than
    # forcing the exact reflexive-infinitive string to appear verbatim.
    if _is_reflexive_infinitive_key(clean_key):
        return TARGET_SHAPE_CLEAN_VERB
    tokens = _word_tokens(clean_key)
    first_token = (tokens or [""])[0]
    has_clitic_apostrophe = any(
        token.startswith(prefix) for token in tokens for prefix in _CLITIC_PREFIXES
    )
    if (
        raw_is_verb
        or " " in clean_key
        or has_clitic_apostrophe
        or "'" in clean_key
        or first_token in _FREE_CLITICS
        or first_token in {"fammi", "fammelo", "dammi", "dimmi"}
    ):
        return TARGET_SHAPE_FIXED_PHRASE
    return TARGET_SHAPE_SINGLE_TOKEN


def _compile_exercise_spec(
    key: str,
    entry: dict | None,
    curriculum: dict,
    active_b1_priorities: list[str],
    required_tense: str | None,
) -> tuple[ExerciseSpec | None, ExerciseSkip | None]:
    clean_key = str(key or "").strip().casefold()
    if not clean_key:
        return None, _exercise_skip(key, "eligibility", "empty_key", field="canonical_key")
    if entry is None:
        return None, _exercise_skip(clean_key, "eligibility", "missing_srs_entry")
    if _is_obviously_malformed_recognition_key(clean_key, entry):
        return None, _exercise_skip(
            clean_key,
            "eligibility",
            "malformed_key",
            field="canonical_key",
        )
    if _is_missing_accent_phrase_variant(clean_key):
        return None, _exercise_skip(
            clean_key,
            "eligibility",
            "missing_accent_variant",
            field="canonical_key",
        )

    priority = _entry_b1_priority(entry)
    if priority not in set(_normalize_b1_priorities(active_b1_priorities)):
        return None, _exercise_skip(
            clean_key,
            "eligibility",
            "b1_priority_disabled",
            field="b1_priority",
        )

    # Category metadata is a prompt hint, not an exercise eligibility gate.
    # Reviewed words are trusted after priority/malformed checks, so unknown or
    # uncategorized entries fall through with empty scenario hints.
    category_id = _entry_b1_category(entry) or "uncategorized"
    category_context = _category_by_id(curriculum, category_id) or {}
    if category_id != "uncategorized" and not category_context:
        logger.warning(
            "Review exercise word=%s uses unknown B1 category=%s as prompt hint",
            clean_key,
            category_id,
        )

    target_shape = _target_shape_for_key(clean_key, entry)
    if (
        target_shape == TARGET_SHAPE_FIXED_PHRASE
        and _phrase_target_token_count(clean_key) > RECOGNITION_MAX_PHRASE_TARGET_TOKENS
    ):
        return None, _exercise_skip(
            clean_key,
            "eligibility",
            "phrase_too_long_for_exercise",
            field="canonical_key",
        )
    if target_shape == TARGET_SHAPE_CLEAN_VERB:
        exercise_kind = EXERCISE_KIND_CONJUGATION
        visibility_rule = VISIBILITY_CONJUGATED_TARGET
        # Review verbs use enabled_tenses as an allowed set. A required_tense is
        # still supported for explicit helper callers, but the route no longer
        # forces a positional tense quota on every clean verb.
        tense_enforced = required_tense in KNOWN_RECOGNITION_TENSES
        if not tense_enforced:
            required_tense = None
    elif target_shape == TARGET_SHAPE_FIXED_PHRASE:
        exercise_kind = EXERCISE_KIND_WORD_ORDER
        visibility_rule = VISIBILITY_EXACT_PHRASE
        required_tense = None
        tense_enforced = False
    else:
        exercise_kind = EXERCISE_KIND_WORD_ORDER
        visibility_rule = VISIBILITY_EXACT_TOKEN
        required_tense = None
        tense_enforced = False
    min_words, max_words = _word_bounds_for_target_shape(target_shape, clean_key)

    target_override = _REVIEW_TARGET_OVERRIDES.get(clean_key, {})
    allowed_scenario_labels = list(
        _override_value(
            target_override,
            "allowed_scenarios",
            category_context.get("common_scenarios", []),
        )
    )
    allowed_functions = list(
        _override_value(
            target_override,
            "allowed_functions",
            category_context.get("communicative_functions", []),
        )
    )
    scenario_id = str(
        _override_value(
            target_override,
            "scenario_id",
            category_id
            if category_context and category_id != "uncategorized"
            else "general_b1",
        )
        or "general_b1"
    )
    reference_example = (
        _override_value(target_override, "reference_example", entry.get("example_sentence"))
        or ""
    )
    reference_translation = (
        _override_value(
            target_override,
            "reference_translation",
            entry.get("example_translation"),
        )
        or ""
    )

    return (
        ExerciseSpec(
            canonical_key=clean_key,
            target_text=str(key or "").strip(),
            target_shape=target_shape,
            exercise_kind=exercise_kind,
            visibility_rule=visibility_rule,
            required_tense=required_tense,
            tense_enforced=tense_enforced,
            target_entry=entry,
            b1_priority=priority,
            b1_category=category_id,
            scenario_id=scenario_id,
            allowed_scenario_labels=allowed_scenario_labels,
            allowed_functions=allowed_functions,
            register_notes=list(category_context.get("register_notes", [])),
            recommended_vocab=list(category_context.get("example_seed_words", [])),
            reference_example=reference_example,
            reference_translation=reference_translation,
            min_words=min_words,
            max_words=max_words,
            slot_requirements={},
        ),
        None,
    )


def _build_review_word_entry(
    key: str,
    entry: dict,
    curriculum: dict,
    tense_pool: list[str],
    required_tense: str,
    active_b1_priorities: list[str] | None = None,
) -> dict | None:
    """Build the LLM input item with B1 category scenario/function context."""
    if required_tense not in tense_pool and required_tense is not None:
        return None
    spec, _skip = _compile_exercise_spec(
        key,
        entry,
        curriculum,
        _normalize_b1_priorities(active_b1_priorities),
        required_tense,
    )
    return spec.as_llm_item() if spec else None


def _assign_preposition_slot_targets(specs: list[ExerciseSpec], target_count: int) -> None:
    """Drive ? preposition blanks toward verb-governed prepositions.

    The server already blanks free prepositions in any sentence, so this mainly
    steers generation: every reviewed verb that governs a preposition gets an
    explicit governed-preposition instruction, and a spread-out subset of the rest
    is asked to include a verb+governed-preposition construction.
    """
    # Reviewed verb itself governs a preposition → always test it.
    for spec in specs:
        governed = _governed_base_preps(spec.canonical_key)
        if governed:
            spec.slot_requirements["prefer_preposition_slot"] = True
            spec.slot_requirements["governed_prepositions"] = governed
            spec.slot_requirements["preposition_slot_instruction"] = (
                f"The verb '{spec.canonical_key}' governs the preposition(s) "
                f"{', '.join(governed)}. Build the sentence so the verb is followed by "
                "its governed preposition (simple or articulated) and keep that "
                "preposition visible so it becomes the ? blank."
            )

    eligible_count = min(len(specs), target_count)
    if eligible_count < PREPOSITION_SLOT_TARGET_FRACTION:
        return
    target_total = max(1, eligible_count // PREPOSITION_SLOT_TARGET_FRACTION)
    stride = max(1, len(specs) // target_total)
    assigned = 0
    index = stride - 1
    while assigned < target_total and index < len(specs):
        spec = specs[index]
        if not spec.slot_requirements.get("prefer_preposition_slot"):
            spec.slot_requirements["prefer_preposition_slot"] = True
            # Hand this card ONE concrete reference pairing, rotated by `assigned`
            # so different cards drill different governed prepositions (di, da, su,
            # con, in — not just "a"). The model integrates it naturally or skips it.
            if _VERB_PREP_SUGGESTIONS:
                suggestion = _VERB_PREP_SUGGESTIONS[assigned % len(_VERB_PREP_SUGGESTIONS)]
                spec.slot_requirements["preposition_slot_instruction"] = (
                    "Include a verb that governs a preposition and keep that governed "
                    f"preposition visible as the ? blank — for example build the sentence "
                    f"around \"{suggestion}\". Set governed_by to the verb's infinitive and "
                    "governed_preposition to the exact surface form. The governing verb "
                    "need not be the target word; skip only if it would be unnatural."
                )
            else:
                spec.slot_requirements["preposition_slot_instruction"] = (
                    "Prefer to include a verb that governs a preposition (e.g. pensare a, "
                    "parlare di/con, riuscire a, contare su, credere a/in, dipendere da) "
                    "followed by its governed preposition, kept visible as the ? blank. The "
                    "governing verb need not be the target word."
                )
        assigned += 1
        index += stride


def _assign_conjugation_blank_targets(
    specs: list[ExerciseSpec], target_count: int, enabled_tenses: list[str] | None
) -> None:
    """Ask a spread-out subset of non-verb (word_order) items to also hide a
    SUPPORTING verb as a conjugation blank — decoupled from the reviewed word, and
    only meaningful when at least one tense is selected (the server will refuse to
    conjugate into a non-selected tense)."""
    if not enabled_tenses:
        return
    word_order_specs = [
        spec for spec in specs if spec.exercise_kind == EXERCISE_KIND_WORD_ORDER
    ]
    if not word_order_specs:
        return
    eligible = min(len(word_order_specs), target_count)
    total = max(1, eligible // CONJUGATION_BLANK_TARGET_FRACTION)
    stride = max(1, len(word_order_specs) // total)
    assigned = 0
    index = stride - 1
    while assigned < total and index < len(word_order_specs):
        spec = word_order_specs[index]
        spec.slot_requirements["prefer_conjugation_blank"] = True
        spec.slot_requirements["conjugation_blank_instruction"] = (
            "Also include one verb conjugated in one of enabled_tenses (it need NOT be "
            "the target word) and return its conjugated_verb, infinitive, subject and "
            "tense; the server blanks that verb for the learner to conjugate. Only use "
            "an enabled tense for that verb."
        )
        assigned += 1
        index += stride


def _scenario_contexts_by_word(word_entries: list[dict]) -> dict[str, dict]:
    return {str(w["word"]).casefold(): w for w in word_entries if w.get("word")}


def _fold_text(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").casefold()).strip(" .!?,;:")


def _word_tokens(value: str) -> list[str]:
    return _ITALIAN_WORD_TOKEN_RE.findall(_fold_text(value))


def _looks_like_past_participle(token: str) -> bool:
    t = token.casefold().strip(" .!?,;:")
    if t in _COMMON_PAST_PARTICIPLES:
        return True
    return bool(re.fullmatch(r"[\wàèéìòù']+(?:ato|ata|ati|ate|uto|uta|uti|ute|ito|ita|iti|ite)", t))


def _has_compound_auxiliary(tokens: list[str]) -> bool:
    return bool(
        len(tokens) >= 2
        and tokens[0] in (_PASSATO_PROSSIMO_AUXILIARIES | _TRAPASSATO_PROSSIMO_AUXILIARIES)
        and any(_looks_like_past_participle(t) for t in tokens[1:])
    )


def _has_expected_participle(tokens: list[str], target_entry: dict | None = None) -> bool:
    va = (target_entry or {}).get("verb_analysis") or {}
    expected = _participle_agreement_forms(va.get("past_participle") or "")
    normalized = {t.casefold().strip(" .!?,;:") for t in tokens}
    if expected and normalized & expected:
        return True
    return any(_looks_like_past_participle(t) for t in tokens)


_COMMON_IMPERFETTO_IRREGULAR_FORMS = {
    "essere": {"ero", "eri", "era", "eravamo", "eravate", "erano"},
    "fare": {"facevo", "facevi", "faceva", "facevamo", "facevate", "facevano"},
    "dire": {"dicevo", "dicevi", "diceva", "dicevamo", "dicevate", "dicevano"},
    "bere": {"bevevo", "bevevi", "beveva", "bevevamo", "bevevate", "bevevano"},
}


def _target_imperfetto_forms(target_entry: dict | None, target_key: str = "") -> set[str]:
    va = (target_entry or {}).get("verb_analysis") or {}
    infinitive = _fold_text(
        str(va.get("infinitive") or (target_key if va.get("is_verb") else "") or "")
    )
    if infinitive in _COMMON_IMPERFETTO_IRREGULAR_FORMS:
        return set(_COMMON_IMPERFETTO_IRREGULAR_FORMS[infinitive])

    theme = ""
    stem = ""
    if infinitive.endswith("are"):
        stem, theme = infinitive[:-3], "a"
    elif infinitive.endswith("ere"):
        stem, theme = infinitive[:-3], "e"
    elif infinitive.endswith("ire"):
        stem, theme = infinitive[:-3], "i"
    if not stem:
        return set()

    return {
        f"{stem}{theme}{ending}"
        for ending in ("vo", "vi", "va", "vamo", "vate", "vano")
    }


def _looks_like_target_imperfetto_form(
    token: str,
    target_entry: dict | None,
    target_key: str = "",
) -> bool:
    return _fold_text(token) in _target_imperfetto_forms(target_entry, target_key)


def _verb_form_matches_required_tense(
    conjugated_verb: str,
    required_tense: str,
    *,
    subject: str = "",
    target_entry: dict | None = None,
    target_key: str = "",
) -> bool:
    """Conservative recognizer for the B1 tense labels this endpoint assigns.

    This is not a full Italian parser; it is a fail-closed sanity check against
    the common LLM failure of returning a tense label that does not match the
    actual primary verb form.
    """
    required = _fold_text(required_tense)
    tokens = _word_tokens(conjugated_verb)
    if not tokens:
        return False
    # Reflexive/object proclitics ("mi affaccio", "mi sono affacciato") would
    # otherwise break the single-verb-form checks below, which expect the verb
    # first. Strip them so reflexive conjugation drills validate in every tense.
    tokens = _strip_leading_proclitics(tokens)
    if not tokens:
        return False
    if len(tokens) == 1 and _SINGLE_INFINITIVE_RE.fullmatch(tokens[0]):
        return False

    first = tokens[0]
    joined = " ".join(tokens)

    if required == "passato prossimo":
        return first in _PASSATO_PROSSIMO_AUXILIARIES and _has_expected_participle(
            tokens[1:],
            target_entry,
        )
    if required == "trapassato prossimo":
        return first in _TRAPASSATO_PROSSIMO_AUXILIARIES and _has_expected_participle(
            tokens[1:],
            target_entry,
        )
    if required == "imperfetto":
        target_forms = _target_imperfetto_forms(target_entry, target_key)
        if target_forms:
            return first in target_forms and len(tokens) == 1
        return bool(
            first in _IMPERFETTO_IRREGULARS
            or _B1_IMPERFETTO_FORM_RE.fullmatch(first)
        ) and len(tokens) == 1
    if required == "futuro semplice":
        return bool(_B1_FUTURE_SIMPLE_FORM_RE.fullmatch(first)) and len(tokens) == 1
    if required == "condizionale presente":
        return bool(_B1_CONDITIONAL_PRESENT_FORM_RE.fullmatch(first)) and len(tokens) == 1
    if required == "congiuntivo imperfetto":
        return bool(_B1_CONGIUNTIVO_IMPERFETTO_FORM_RE.fullmatch(first)) and len(tokens) == 1
    if required == "congiuntivo presente":
        return bool(
            first in _CONGIUNTIVO_PRESENTE_IRREGULARS
            or _B1_CONGIUNTIVO_PRESENTE_FORM_RE.fullmatch(first)
        ) and len(tokens) == 1
    if required == "imperativo":
        subj = _fold_text(subject)
        if subj and subj not in {"tu", "voi", "lei", "loro", "noi"}:
            return False
        return not (
            _has_compound_auxiliary(tokens)
            or _B1_FUTURE_SIMPLE_FORM_RE.search(joined)
            or _B1_CONDITIONAL_PRESENT_FORM_RE.search(joined)
            or first in _IMPERFETTO_IRREGULARS
            or _looks_like_target_imperfetto_form(first, target_entry, target_key)
            or _B1_CONGIUNTIVO_IMPERFETTO_FORM_RE.search(joined)
        )
    if required == "presente":
        return not (
            _has_compound_auxiliary(tokens)
            or _B1_FUTURE_SIMPLE_FORM_RE.search(joined)
            or _B1_CONDITIONAL_PRESENT_FORM_RE.search(joined)
            or first in _IMPERFETTO_IRREGULARS
            or _looks_like_target_imperfetto_form(first, target_entry, target_key)
            or _B1_CONGIUNTIVO_IMPERFETTO_FORM_RE.search(joined)
        )

    return False


def _required_tense_rejection_reason(s: dict, context: dict | None) -> str | None:
    if context is None:
        return None

    required = str(context.get("required_tense") or "").strip().casefold()
    reported = str(s.get("tense") or "").strip().casefold()
    conjugated = str(s.get("conjugated_verb") or "").strip()
    if not required and reported:
        required = reported
    if not required:
        return None
    if reported != required:
        return f"tense={reported!r} does not match required_tense={required!r}"

    if not conjugated:
        return None
    if not _verb_form_matches_required_tense(
        conjugated,
        required,
        subject=str(s.get("subject") or ""),
        target_entry=context.get("target_entry"),
        target_key=str(context.get("target_key") or context.get("word") or ""),
    ):
        return f"conjugated_verb={conjugated!r} does not match required_tense={required!r}"
    return None


def _normalize_selected_tenses(enabled_tenses: list[str] | None) -> list[str]:
    return _normalize_recognition_tenses(enabled_tenses)


def _first_selected_tense(enabled_tenses: list[str] | None) -> str | None:
    selected = _normalize_selected_tenses(enabled_tenses)
    return selected[0] if selected else None


def _apply_default_tense_policy(
    spec: ExerciseSpec,
    row: dict,
    enabled_tenses: list[str] | None,
) -> None:
    # The server is authoritative for tense_policy. The model self-reports it
    # unreliably (e.g. the length-repair prompt hardcodes "selected_tense_used"
    # even when it falls back to presente), so we always recompute from the
    # actual reported tense and the spec mode rather than trusting the row.
    selected = set(_normalize_selected_tenses(enabled_tenses))
    reported_tense = str(row.get("tense") or "").strip()
    selected_tense = reported_tense if reported_tense in selected else _first_selected_tense(enabled_tenses)
    row["selected_tense"] = selected_tense

    if spec.exercise_kind == EXERCISE_KIND_CONJUGATION:
        row["tense_policy"] = TENSE_POLICY_SELECTED
        row["fallback_reason"] = None
        return

    if spec.target_shape == TARGET_SHAPE_FIXED_PHRASE and reported_tense not in selected:
        row["tense_policy"] = TENSE_POLICY_FIXED_PHRASE
        row["fallback_reason"] = FALLBACK_REASON_FIXED_PHRASE
        return

    if reported_tense in selected:
        row["tense_policy"] = TENSE_POLICY_SELECTED
        row["fallback_reason"] = None
        return

    row["tense_policy"] = TENSE_POLICY_FALLBACK
    row["fallback_reason"] = FALLBACK_REASON_SELECTED_TENSE_UNNATURAL


def _tense_policy_validation_errors(
    spec: ExerciseSpec,
    row: dict,
    enabled_tenses: list[str] | None,
) -> list[dict]:
    selected = set(_normalize_selected_tenses(enabled_tenses))
    fallback_tenses = set(RECOGNITION_FALLBACK_TENSES)
    policy = str(row.get("tense_policy") or "").strip()
    reported_tense = str(row.get("tense") or "").strip()
    selected_tense = str(row.get("selected_tense") or "").strip()
    fallback_reason = row.get("fallback_reason")
    errors: list[dict] = []

    if policy not in TENSE_POLICY_VALUES:
        return [_validation_error("invalid_tense_policy", "tense_policy")]

    if selected_tense and selected_tense not in selected:
        errors.append(_validation_error("selected_tense_not_requested", "selected_tense"))

    if policy == TENSE_POLICY_SELECTED:
        if not reported_tense or reported_tense not in selected:
            errors.append(_validation_error("tense_policy_not_selected", "tense_policy"))
        if selected_tense and reported_tense and selected_tense != reported_tense:
            errors.append(_validation_error("selected_tense_mismatch", "selected_tense"))
        if fallback_reason not in (None, ""):
            errors.append(_validation_error("unexpected_fallback_reason", "fallback_reason"))
    elif policy == TENSE_POLICY_FALLBACK:
        if spec.exercise_kind == EXERCISE_KIND_CONJUGATION:
            errors.append(_validation_error("conjugation_cannot_fallback_tense", "tense_policy"))
        if not fallback_reason:
            errors.append(_validation_error("missing_fallback_reason", "fallback_reason"))
        if reported_tense and reported_tense not in fallback_tenses:
            errors.append(_validation_error("fallback_tense_not_allowed", "tense"))
        if reported_tense and reported_tense in selected:
            errors.append(_validation_error("fallback_used_for_selected_tense", "tense_policy"))
    elif policy == TENSE_POLICY_FIXED_PHRASE:
        if spec.target_shape != TARGET_SHAPE_FIXED_PHRASE:
            errors.append(_validation_error("fixed_phrase_policy_for_non_phrase", "tense_policy"))

    return errors


# Italian article/preposition elision prefixes (e.g. l'attesa, un'idea,
# all'angolo). A single-token noun target stays "visible" when it appears as the
# stem of an elided chip — the learner still sees the word inside the chip.
# Clitic prefixes (m', t', s', v', n', gliel') are intentionally excluded so a
# noun target cannot spuriously match a verb clitic stem (e.g. "ho" in "l'ho").
# Elided article/preposition prefixes that precede a *content word* (l'attesa,
# un'idea, all'angolo, dell'orario, d'estate, quest'anno). Deliberately excludes
# existential/clitic forms like c' (c'è) and adverbial dov'/anch'.
_ELISION_PREFIXES = frozenset(
    {
        "l", "un", "d", "all", "dell", "nell", "sull", "dall", "coll",
        "quell", "bell", "sant", "quest",
    }
)
# Minimum stem length so a content noun (attesa, idea, oro) counts but a clitic
# auxiliary stem does not: "l'ho"/"l'ha"/"l'è"/"c'è" yield ho/ha/è (<3 chars), so
# a short auxiliary target can never be spuriously matched inside an elided chip.
_ELISION_MIN_STEM_LEN = 3


def _elision_stem(token: str) -> str | None:
    """Return the content-word stem of an elided article/preposition chip, else None.

    Only article/preposition elisions before a content word qualify. Short
    auxiliary stems (ho, ha, è from l'ho/l'ha/l'è/c'è) are excluded by length so
    they cannot be counted as a visible noun target.
    """
    if "'" not in token:
        return None
    prefix, _, rest = token.partition("'")
    rest = rest.strip()
    if len(rest) >= _ELISION_MIN_STEM_LEN and prefix in _ELISION_PREFIXES:
        return rest
    return None


def _target_visible_in_sentence(word_key: str, sentence: str) -> bool:
    target_tokens = list(_word_tokens(word_key))
    sentence_tokens = _word_tokens(sentence)
    if not target_tokens:
        return False
    if len(target_tokens) == 1:
        target = target_tokens[0]
        if target in sentence_tokens:
            return True
        # A single-token target hidden behind an elided article/preposition
        # (l'attesa, un'attesa, all'attesa) is still visible to the learner.
        return any(_elision_stem(tok) == target for tok in sentence_tokens)

    n = len(target_tokens)
    return any(
        all(
            _phrase_token_matches(sentence_tokens[i + j], target_tokens[j])
            for j in range(n)
        )
        for i in range(len(sentence_tokens) - n + 1)
    )


def _token_sequence_visible_in_sentence(needle: str, sentence: str) -> bool:
    needle_tokens = _word_tokens(needle)
    sentence_tokens = _word_tokens(sentence)
    if not needle_tokens:
        return False
    n = len(needle_tokens)
    return any(sentence_tokens[i : i + n] == needle_tokens for i in range(len(sentence_tokens)))


def _sentence_tokens_without_target(sentence: str, target: str) -> list[str]:
    sentence_tokens = _word_tokens(sentence)
    target_tokens = _word_tokens(target)
    if not sentence_tokens or not target_tokens:
        return sentence_tokens
    cleaned: list[str] = []
    index = 0
    target_len = len(target_tokens)
    while index < len(sentence_tokens):
        if sentence_tokens[index : index + target_len] == target_tokens:
            index += target_len
            continue
        cleaned.append(sentence_tokens[index])
        index += 1
    return cleaned


def _tokens_for_present_tense_guard(tokens: list[str], allowed_tenses: set[str]) -> list[str]:
    compound_auxiliaries: set[str] = set()
    if "passato prossimo" in allowed_tenses:
        compound_auxiliaries |= _PASSATO_PROSSIMO_AUXILIARIES
    if "trapassato prossimo" in allowed_tenses:
        compound_auxiliaries |= _TRAPASSATO_PROSSIMO_AUXILIARIES
    if not compound_auxiliaries:
        return tokens

    guarded_tokens: list[str] = []
    for index, token in enumerate(tokens):
        if token in compound_auxiliaries and any(
            _looks_like_past_participle(later) for later in tokens[index + 1 :]
        ):
            continue
        guarded_tokens.append(token)
    return guarded_tokens


def _disabled_tense_in_sentence_reason(
    spec: ExerciseSpec,
    row: dict,
    enabled_tenses: list[str] | None,
) -> str | None:
    if spec.exercise_kind == EXERCISE_KIND_WORD_ORDER:
        return None
    allowed = set(enabled_tenses or DEFAULT_RECOGNITION_TENSES)
    sentence = str(row.get("sentence") or "")
    if spec.visibility_rule == VISIBILITY_EXACT_PHRASE:
        if len(_target_phrase_spans(spec.canonical_key, sentence)) != 1:
            return None
        tokens = _tokens_outside_unique_target_phrase_span(sentence, spec.canonical_key)
    else:
        target_to_ignore = (
            spec.canonical_key if spec.exercise_kind == EXERCISE_KIND_WORD_ORDER else ""
        )
        tokens = _sentence_tokens_without_target(sentence, target_to_ignore)
    if "presente" not in allowed:
        present_guard_tokens = _tokens_for_present_tense_guard(tokens, allowed)
        present_hits = sorted(set(present_guard_tokens) & _COMMON_PRESENT_FORMS_FOR_TENSE_GUARD)
        if present_hits:
            return f"presente form outside target while disabled: {', '.join(present_hits)}"
    if "passato prossimo" not in allowed and _has_compound_auxiliary(tokens):
        return "passato prossimo form outside target while disabled"
    return None


def _has_concrete_b1_anchor(normalized: str) -> bool:
    tokens = set(_word_tokens(normalized))
    return any(anchor in tokens for anchor in _B1_CONCRETE_ACTION_ANCHORS)


def _scenario_content_guard_rejection_reason(s: dict) -> str | None:
    """Return why a sentence is not a usable B1 exercise, ignoring metadata drift."""
    sentence = str(s.get("sentence") or "")
    normalized = _fold_text(sentence)
    for pattern in _B1_GRAMMAR_SHOWCASE_PATTERNS:
        if pattern.search(normalized):
            return f"grammar-showcase frame: {pattern.pattern}"

    tokens = set(re.findall(r"\b[\wàèéìòù']+\b", normalized, flags=re.IGNORECASE))
    if tokens & _B1_VAGUE_NOUNS and not _has_concrete_b1_anchor(normalized):
        return "vague abstract noun without concrete B1 action anchor"
    for label, pattern in _B1_BAD_TARGET_USAGE_PATTERNS:
        if pattern.search(normalized):
            return label
    if _B1_LOW_CONTEXT_COPULA_RE.search(normalized) and not _has_concrete_b1_anchor(
        normalized
    ):
        return "low-context copula fragment without concrete B1 scenario anchor"
    if _B1_NOUN_COPULA_ADJECTIVE_RE.search(normalized) and not _has_concrete_b1_anchor(
        normalized
    ):
        return "low-context noun-copula-adjective sentence"
    family_article = _B1_BAD_FAMILY_ARTICLE_RE.search(normalized)
    if family_article:
        next_word = (family_article.group(1) or "").casefold()
        if (
            not next_word or next_word in _B1_FAMILY_MEMBER_CLAUSE_CONTINUATIONS
        ) and next_word not in _B1_ALLOWED_FAMILY_MEMBER_MODIFIERS:
            return "article before singular unmodified family member"
    if _B1_INCOMPLETE_FUNCTION_WORD_RE.search(normalized):
        return "incomplete function-word fragment"
    if normalized.endswith(" almeno"):
        return "incomplete almeno fragment"
    if normalized.endswith(" di fronte"):
        return "incomplete di fronte phrase"
    if _B1_TRAILING_AUXILIARY_RE.search(normalized):
        return "incomplete sentence ending with bare auxiliary/copula"
    if _B1_TRAILING_MOTION_PARTICIPLE_RE.search(normalized):
        return "incomplete motion sentence without destination"
    if _B1_BAD_REFLEXIVE_INFINITIVE_RE.search(normalized):
        return "malformed clitic + reflexive infinitive phrase"
    if "scorso" in tokens and not _B1_SCORSO_TIME_RE.search(normalized):
        return "scorso used without a concrete time noun"

    tense = str(s.get("tense") or "").casefold().strip()
    conjugated = _fold_text(str(s.get("conjugated_verb") or ""))
    function_fold = str(s.get("communicative_function") or "").casefold().strip()
    if tense == "futuro semplice" and _B1_CONDITIONAL_PRESENT_FORM_RE.search(conjugated):
        return "futuro semplice label with condizionale form"
    if tense == "condizionale presente" and _B1_FUTURE_SIMPLE_FORM_RE.search(conjugated):
        return "condizionale label with futuro semplice form"
    if tense.startswith("congiuntivo"):
        triggers = (" che ", " magari ", " benche ", " benché ", " sebbene ", " purché ")
        padded = f" {normalized} "
        if not any(trigger in padded for trigger in triggers):
            return "congiuntivo label without conversational trigger"
    if tense == "condizionale presente":
        polite_markers = ("vorrei", "potrei", "potrebbe", "sarebbe possibile", "mi potrebbe")
        concrete_if = " se " in f" {normalized} " and _has_concrete_b1_anchor(normalized)
        willingness = any(
            marker in normalized for marker in ("volentieri", "senza problemi")
        ) and _has_concrete_b1_anchor(normalized)
        if (
            not any(marker in normalized for marker in polite_markers)
            and not concrete_if
            and not willingness
        ):
            return "abstract condizionale without polite request or concrete condition"
    if tense == "imperativo":
        directive_functions = {"request", "suggestion", "advice", "instruction", "command"}
        if function_fold not in directive_functions:
            return "imperative used with non-directive communicative function"
        practical_markers = (
            "prendi",
            "prendete",
            "aspetta",
            "aspettate",
            "vai",
            "vada",
            "guardi",
            "chiama",
            "chiedi",
            "controlla",
            "dimmi",
            "porta",
            "metti",
            "compra",
            "fammi",
            "fate",
            "paga",
            "ripeti",
            "ripeta",
            "segua",
            "trascorri",
        )
        if not any(marker in normalized for marker in practical_markers):
            return "imperative without concrete listener task"
    if tense == "trapassato prossimo":
        sequence_markers = ("già", "ancora", "quando", "prima")
        if not any(marker in normalized for marker in sequence_markers):
            return "trapassato without concrete past sequence marker"

    return None


# Tense-shape naturalness reasons gate whether a *tense* is being used the way a
# B1 exam expects it. They are the lesson for a clean-verb conjugation drill, but
# for word_order recognition the verb is only a carrier for the target word, so a
# perfectly grammatical declarative ("La mensa offrirebbe pasti...") must not be
# dropped just because the conditional is not a polite request. Mode-aware: keep
# these strict for conjugation, ignore them for word_order recognition.
_B1_TENSE_SHAPE_NATURALNESS_REASONS = frozenset(
    {
        "abstract condizionale without polite request or concrete condition",
        "congiuntivo label without conversational trigger",
        "imperative used with non-directive communicative function",
        "imperative without concrete listener task",
        "trapassato without concrete past sequence marker",
        # Tense-label-vs-form honesty checks. For a clean-verb conjugation drill the
        # label must match the form; for word_order recognition the tense label is
        # incidental metadata (and the form classifier false-positives on modal +
        # infinitive condizionale like "potrebbero frequentare"), so don't reject.
        "condizionale label with futuro semplice form",
        "futuro semplice label with condizionale form",
    }
)
# "Thin sentence" structural rules. A bare "[noun] è [adjective]" or vague-subject
# copula ("La situazione è imbarazzante.") is a perfectly usable recognition
# exercise for an adjective/noun target — the target word is the lesson, not the
# richness of the clause. For a clean-verb conjugation drill we keep them strict.
_B1_STRUCTURAL_THIN_REASONS = frozenset(
    {
        "vague abstract noun without concrete B1 action anchor",
        "low-context copula fragment without concrete B1 scenario anchor",
        "low-context noun-copula-adjective sentence",
    }
)
_B1_WORD_ORDER_RELAXED_REASONS = (
    _B1_TENSE_SHAPE_NATURALNESS_REASONS | _B1_STRUCTURAL_THIN_REASONS
)


def _scenario_content_guard_rejection_reason_for_spec(
    spec: ExerciseSpec,
    row: dict,
) -> str | None:
    reason = _scenario_content_guard_rejection_reason(row)
    if not reason:
        return None
    # Tense-shape and thin-sentence rules are clean-verb conjugation concerns. For
    # word_order recognition the target word is the lesson and the supporting clause
    # is incidental, so these never reject. Genuinely broken sentences (grammar
    # showcase, incomplete fragments, bad target usage) stay rejected for all modes.
    if (
        spec.exercise_kind != EXERCISE_KIND_CONJUGATION
        and reason in _B1_WORD_ORDER_RELAXED_REASONS
    ):
        return None
    if (
        spec.visibility_rule != VISIBILITY_EXACT_PHRASE
        or reason
        not in {
            "low-context copula fragment without concrete B1 scenario anchor",
            "low-context noun-copula-adjective sentence",
        }
    ):
        return reason

    sentence = str(row.get("sentence") or "")
    if _target_phrase_visibility_rejection_reason(spec.canonical_key, sentence):
        return reason
    outside_tokens = _tokens_outside_unique_target_phrase_span(sentence, spec.canonical_key)
    if any(token in _B1_CONCRETE_ACTION_ANCHORS for token in outside_tokens):
        return None
    return reason


def _scenario_guard_rejection_reason(s: dict, context: dict | None) -> str | None:
    """Return why a generated row is not B1 scenario/function aligned, if any."""
    if context is None:
        return None

    scenario_id = str(s.get("scenario_id") or "").strip()
    scenario_label = str(s.get("scenario_label") or "").strip()
    function = str(s.get("communicative_function") or "").strip()
    allowed_functions = {
        str(f).strip().casefold() for f in context.get("allowed_functions", []) if f
    }
    allowed_scenarios = {
        str(scenario).strip().casefold()
        for scenario in context.get("allowed_scenarios", [])
        if scenario
    }

    expected_scenario_id = str(context.get("scenario_id") or "").strip()
    if expected_scenario_id and scenario_id.casefold() != expected_scenario_id.casefold():
        return f"invalid scenario_id={scenario_id!r}"
    if not scenario_label:
        return "missing scenario_label"
    if allowed_scenarios and scenario_label.casefold() not in allowed_scenarios:
        return f"invalid scenario_label={scenario_label!r}"
    if not function:
        return "missing communicative_function"
    function_fold = function.casefold()
    if allowed_functions and function_fold not in allowed_functions:
        return f"invalid communicative_function={function!r}"

    return _scenario_content_guard_rejection_reason(s)


def _is_single_infinitive_key(key: str) -> bool:
    """Return True when a vocab key is a clean one-word infinitive drill target."""
    cleaned = (key or "").strip().casefold()
    return bool(_SINGLE_INFINITIVE_RE.fullmatch(cleaned))


def _is_conjugation_drill_target(word_key: str, entry: dict | None) -> bool:
    """Only clean infinitives get the 'hide the conjugated form' exercise path.

    Phrase-like entries such as "fammi vedere", "ce l'ho", "è tutto a posto",
    reflexive infinitives, and already-conjugated forms stay as normal word-order
    exercises so the chip list never expects hidden clitics or helper verbs.
    """
    return _target_shape_for_key(word_key, entry) == TARGET_SHAPE_CLEAN_VERB


def _verb_match_hides_non_auxiliary(
    scrambled: list[str],
    indices: list[int],
    conj_tokens: list[str],
    tense_lower: str,
    allow_leading_proclitic: bool = False,
) -> bool:
    """Detect verb substitutions that would hide helper/clitic words from chips.

    For a reflexive target (allow_leading_proclitic), a single leading reflexive
    proclitic ("mi affaccio") is part of the verb form and is meant to be hidden
    with it, so it is excluded from the non-auxiliary / single-token checks.
    """
    matched = [scrambled[i].lower().rstrip(".!?,") for i in indices]
    effective = matched
    effective_conj = conj_tokens
    if (
        allow_leading_proclitic
        and len(matched) > 1
        and matched[0] in _PROCLITIC_TOKENS
    ):
        effective = matched[1:]
        effective_conj = (
            conj_tokens[1:]
            if conj_tokens and conj_tokens[0] in _PROCLITIC_TOKENS
            else conj_tokens
        )

    if any(token in _FREE_CLITICS for token in effective):
        return True

    for chip, target in zip(effective, effective_conj, strict=False):
        if chip != target and any(chip == prefix + target for prefix in _CLITIC_PREFIXES):
            return True

    return tense_lower not in COMPOUND_TENSES and len(effective_conj) != 1


def _find_verb_match_indices(
    scrambled: list[str],
    conj_tokens: list[str],
    max_span: int = 3,
) -> list[int]:
    """Return indices in `scrambled` to replace with the infinitive.

    Strategy:
    1. Contiguous match (handles "ho mangiato", "aveva partecipato",
       "mi sono svegliato").
    2. Non-contiguous in-order match within `max_span` positions, with
       backtracking over each occurrence of conj_tokens[0] as anchor
       (handles "aveva gia partecipato" without anchoring on a distant
       earlier "aveva" in another clause).
    3. Single-token cliticized fallback (handles "l'ho" → "ho")
       restricted to the apostrophe-prefix patterns above.

    A match is rejected (returns []) if its leftmost matched chip is a
    clitic-prefix variant immediately preceded by a free-standing clitic
    (multi-chip cluster like ["ce", "l'ho", "fatto"]) — replacing only the
    middle chip would strand the leading "ce".

    Returns [] if no match.
    """
    if not conj_tokens:
        return []
    norm = [w.lower().rstrip(".!?,") for w in scrambled]
    n = len(conj_tokens)

    def _matches_anchor(chip: str, target: str) -> bool:
        """Anchor (first conj token) match — exact OR clitic-prefix variant
        (e.g., chip `l'ho` matches target `ho`). Subsequent tokens must
        match exactly: clitics only attach to the auxiliary."""
        if chip == target:
            return True
        return any(chip == cp + target for cp in _CLITIC_PREFIXES)

    def _has_stranded_clitic(indices: list[int]) -> bool:
        if not indices:
            return False
        first = min(indices)
        if first == 0:
            return False
        leftmost = norm[first]
        if not any(leftmost.startswith(cp) for cp in _CLITIC_PREFIXES):
            return False
        return norm[first - 1] in _FREE_CLITICS

    # 1. Contiguous (with clitic-prefix relaxation on the anchor)
    for j in range(len(norm) - n + 1):
        if _matches_anchor(norm[j], conj_tokens[0]) and all(
            norm[j + k] == conj_tokens[k] for k in range(1, n)
        ):
            indices = list(range(j, j + n))
            if _has_stranded_clitic(indices):
                return []
            return indices

    # 2. Non-contiguous, backtrack over anchors
    if n >= 2:
        anchor_positions = [j for j, w in enumerate(norm) if _matches_anchor(w, conj_tokens[0])]
        for anchor in anchor_positions:
            indices = [anchor]
            last = anchor
            ok = True
            for tok in conj_tokens[1:]:
                found = -1
                for j in range(last + 1, len(norm)):
                    if norm[j] == tok:
                        found = j
                        break
                if found < 0 or (found - anchor) > max_span:
                    ok = False
                    break
                indices.append(found)
                last = found
            if ok and (max(indices) - min(indices)) <= max_span:
                if _has_stranded_clitic(indices):
                    return []
                return indices

    # 3. Cliticized fallback for single-token verbs
    if n == 1:
        target = conj_tokens[0]
        for j, w in enumerate(norm):
            if w == target:
                return [j]
            for cl in _CLITIC_PREFIXES:
                if w == cl + target:
                    indices = [j]
                    if _has_stranded_clitic(indices):
                        return []
                    return indices

    return []


def _participle_agreement_forms(pp: str) -> set[str]:
    """Generate -o/-a/-i/-e agreement variants for past participles ending in -o.

    Italian past participles all end in -o for masculine singular; agreement
    swaps the suffix for -a / -i / -e. For participles not ending in -o,
    return only the original form.
    """
    p = (pp or "").strip().lower()
    if not p:
        return set()
    if p.endswith("o"):
        stem = p[:-1]
        return {p, stem + "a", stem + "i", stem + "e"}
    return {p}


_DEFAULT_PREP_DISTRACTORS = {
    "di": ["a", "da", "in"],
    "a": ["di", "da", "in"],
    "da": ["di", "a", "in"],
    "in": ["a", "di", "da"],
    "con": ["a", "di", "da"],
    "su": ["a", "in", "di"],
    "per": ["di", "a", "da"],
    "tra": ["in", "a", "da"],
    "fra": ["in", "a", "da"],
    "al": ["dal", "nel", "sul"],
    "alla": ["dalla", "nella", "sulla"],
    "all'": ["dall'", "nell'", "sull'"],
    "alle": ["dalle", "nelle", "sulle"],
    "agli": ["dagli", "negli", "sugli"],
    "del": ["al", "dal", "nel"],
    "della": ["alla", "dalla", "nella"],
    "dell'": ["all'", "dall'", "nell'"],
    "delle": ["alle", "dalle", "nelle"],
    "degli": ["agli", "dagli", "negli"],
    "nel": ["al", "dal", "sul"],
    "nella": ["alla", "dalla", "sulla"],
    "nell'": ["all'", "dall'", "sull'"],
    "nelle": ["alle", "dalle", "sulle"],
    "negli": ["agli", "dagli", "sugli"],
    "sul": ["al", "dal", "nel"],
    "sulla": ["alla", "dalla", "nella"],
    "sull'": ["all'", "dall'", "nell'"],
    "sulle": ["alle", "dalle", "nelle"],
    "sugli": ["agli", "dagli", "negli"],
}


def _normalize_prep_token(value: str) -> str:
    return str(value or "").strip().casefold().strip(".!?,;:")


def _normalize_chip_token(value: str) -> str:
    # Kept separate from prep-token normalization so chip and grammar-slot
    # rules can diverge later without changing call sites.
    return str(value or "").strip().casefold().strip(".!?,;:")


def _protected_preposition_indices(ans_words: list[str], word_key: str) -> set[int]:
    protected: set[int] = set()
    normalized_words = [_normalize_prep_token(word) for word in ans_words]
    target_tokens = _word_tokens(word_key)
    if target_tokens:
        width = len(target_tokens)
        for idx in range(len(normalized_words) - width + 1):
            if normalized_words[idx : idx + width] == target_tokens:
                for offset, token in enumerate(target_tokens):
                    if token in ITALIAN_PREPOSITIONS:
                        protected.add(idx + offset)
    for idx in range(len(normalized_words) - 1):
        bigram = (normalized_words[idx], normalized_words[idx + 1])
        if bigram in _PROTECTED_PREPOSITION_BIGRAMS:
            protected.add(idx)
    return protected


def _protect_answer_chip(word: str, index: int, protected_indices: set[int]) -> str:
    token = _normalize_chip_token(word)
    if index in protected_indices and _normalize_prep_token(token) in ITALIAN_PREPOSITIONS:
        return f"{_PROTECTED_PREP_CHIP_PREFIX}{_normalize_prep_token(token)}"
    return token


def _unprotect_answer_chip(chip: str) -> str:
    token = str(chip)
    if token.startswith(_PROTECTED_PREP_CHIP_PREFIX):
        return token.removeprefix(_PROTECTED_PREP_CHIP_PREFIX)
    return token


def _prep_distractors(correct: str, distractors: list | None = None) -> list[str]:
    correct_token = _normalize_prep_token(correct)
    seen: set[str] = set()
    cleaned: list[str] = []
    for candidate in distractors or []:
        token = _normalize_prep_token(candidate)
        if token and token in ITALIAN_PREPOSITIONS and token != correct_token and token not in seen:
            cleaned.append(token)
            seen.add(token)
        if len(cleaned) == 3:
            return cleaned

    for candidate in _DEFAULT_PREP_DISTRACTORS.get(correct_token, []):
        token = _normalize_prep_token(candidate)
        if token and token in ITALIAN_PREPOSITIONS and token != correct_token and token not in seen:
            cleaned.append(token)
            seen.add(token)
        if len(cleaned) == 3:
            return cleaned

    for candidate in ("di", "a", "da", "in", "con", "per", "su", "tra"):
        if candidate != correct_token and candidate not in seen:
            cleaned.append(candidate)
            seen.add(candidate)
        if len(cleaned) == 3:
            return cleaned
    return cleaned


def _replace_prep_chip(
    scrambled: list[str],
    preps: dict,
    prep_idx: int,
    token: str,
    distractors: list | None,
) -> int:
    token = _normalize_prep_token(token)
    if token not in ITALIAN_PREPOSITIONS:
        return prep_idx
    for j, chip in enumerate(scrambled):
        if _normalize_prep_token(chip) != token:
            continue
        placeholder = f"<prep:{prep_idx}>"
        scrambled[j] = placeholder
        preps[str(prep_idx)] = {
            "correct": token,
            "distractors": _prep_distractors(token, distractors),
        }
        return prep_idx + 1
    return prep_idx


def _build_conjugation_blank(
    scrambled: list[str],
    s: dict,
    word_key: str,
    target_entry: dict | None,
    inf: str,
    conj_tokens: list[str],
    tense_lower: str,
    *,
    enforce_target_match: bool,
) -> tuple[list[str], str] | None:
    """Hide the conjugated verb and insert its infinitive chip.

    Returns (new_scrambled, verb_form_hint) on success or None to skip. The caller
    decides what None means: for the reviewed verb (enforce_target_match=True) it
    means drop the card; for a decoupled supporting verb it means just keep the
    plain word_order exercise.
    """
    inf_lower = inf.lower()
    is_reflexive_verb = _is_reflexive_infinitive_key(inf_lower)
    if enforce_target_match and inf_lower != word_key.casefold() and (
        _reflexive_base_infinitive(inf_lower)
        != _reflexive_base_infinitive(word_key.casefold())
    ):
        logger.warning(
            "Dropping verb exercise — infinitive=%r does not match target word=%r",
            inf, word_key,
        )
        return None
    if [inf_lower] == conj_tokens:
        logger.warning(
            "Skipping conjugation — conjugated_verb is the bare infinitive (%r)", inf_lower
        )
        return None
    if tense_lower in COMPOUND_TENSES and len(conj_tokens) < 2:
        logger.warning(
            "Skipping conjugation — compound tense %r needs multi-token verb, got %r",
            tense_lower, conj_tokens,
        )
        return None
    indices = _find_verb_match_indices(scrambled, conj_tokens)
    if not indices:
        logger.warning("Skipping conjugation — could not locate conjugated_verb=%r", conj_tokens)
        return None
    if _verb_match_hides_non_auxiliary(
        scrambled, indices, conj_tokens, tense_lower, allow_leading_proclitic=is_reflexive_verb
    ):
        logger.warning("Skipping conjugation — form hides non-auxiliary chip(s) %r", conj_tokens)
        return None
    left_of_match = min(indices) - 1
    if left_of_match >= 0 and scrambled[left_of_match].lower().rstrip(".!?,") in _FREE_CLITICS:
        logger.warning("Skipping conjugation — form leaves a free clitic chip (%r)", conj_tokens)
        return None
    drop_set = set(indices)
    keep = [w for j, w in enumerate(scrambled) if j not in drop_set]
    if any(w.lower().rstrip(".!?,") == inf_lower for w in keep):
        logger.warning("Skipping conjugation — infinitive appears separately (modal scaffold)")
        return None
    insert_at = min(min(indices), len(keep))
    new_scrambled = keep[:insert_at] + [inf] + keep[insert_at:]
    seen = False
    deduped = []
    for w in new_scrambled:
        if w.lower() == inf_lower:
            if seen:
                continue
            seen = True
        deduped.append(w)
    new_scrambled = deduped
    pp = ((target_entry or {}).get("verb_analysis") or {}).get("past_participle") or ""
    pp_forms = _participle_agreement_forms(pp)
    pp_forms.discard(inf_lower)
    if pp_forms:
        new_scrambled = [w for w in new_scrambled if w.lower().rstrip(".!?,") not in pp_forms]
    if len(new_scrambled) < 3:
        logger.warning("Skipping conjugation — chip count fell below 3")
        return None
    verb_form_hint = "(%s, %s)" % (s.get("tense", ""), s.get("subject", ""))
    return new_scrambled, verb_form_hint


def _postprocess_sentence(
    s: dict,
    word_key: str,
    target_entry: dict | None,
    target_is_verb: bool,
    requested_keys: set[str] | None = None,
    rng: random.Random | None = None,
    scenario_context: dict | None = None,
    word_bounds: tuple[int, int] | None = None,
    enabled_tenses: list[str] | None = None,
    allow_supporting_conjugation: bool = False,
) -> dict | None:
    """Convert one LLM sentence dict into an exercise dict, or None if dropped.

    Bug 3 / Bug 1 behavior:
    - Verb substitution is gated on `target_is_verb` — non-verb targets
      keep their support verbs as-is.
    - Compound tenses require multi-token `conjugated_verb`; auxiliary-only
      responses are dropped rather than half-substituted.
    - The matcher (`_find_verb_match_indices`) replaces the broad substring
      fallback that previously matched `l'hotel` → `ho`.
    - Length re-validated after substitution + scrub: drop if chips < 3.
    - LLM `word` outside `requested_keys` is dropped (when caller supplies it).
    - Required string fields (`sentence`, `word`) and optional string fields
      (`conjugated_verb`, `infinitive`) are type-guarded — non-string values
      drop the sentence cleanly.
    """
    shuffler = rng if rng is not None else random

    # Field type guards: drop on type mismatch before downstream code touches them.
    for fld in ("sentence", "word"):
        v = s.get(fld)
        if not isinstance(v, str) or not v.strip():
            logger.warning(
                "Dropping sentence — required field %r missing/non-string/empty: %r",
                fld,
                v,
            )
            return None
    for fld in ("conjugated_verb", "infinitive"):
        v = s.get(fld)
        if v is not None and not isinstance(v, str):
            logger.warning(
                "Dropping sentence — optional field %r is non-string: %r",
                fld,
                v,
            )
            return None

    if not word_key:
        logger.warning("Dropping sentence — empty word_key (LLM omitted 'word')")
        return None

    if requested_keys is not None and word_key not in requested_keys:
        logger.warning(
            "Dropping sentence — LLM returned off-list word=%r",
            word_key,
        )
        return None

    scenario_rejection = _scenario_guard_rejection_reason(s, scenario_context)
    if scenario_rejection:
        logger.warning(
            "Dropping sentence — scenario/function guard rejected word=%r: %s",
            word_key,
            scenario_rejection,
        )
        return None
    tense_rejection = _required_tense_rejection_reason(s, scenario_context)
    if tense_rejection:
        logger.warning(
            "Dropping sentence — required tense guard rejected word=%r: %s",
            word_key,
            tense_rejection,
        )
        return None

    sent = s.get("sentence", "").rstrip(".!?")
    if not _passes_b1_exercise_complexity_guard(sent):
        logger.warning("Dropping over-complex B1 exercise sentence: %s", sent[:100])
        return None
    min_words, max_words = word_bounds or (RECOGNITION_MIN_WORDS, RECOGNITION_MAX_WORDS)
    length_rejection = _recognition_length_rejection_reason_for_bounds(
        sent,
        min_words,
        max_words,
    )
    if length_rejection:
        logger.warning(
            "Dropping exercise sentence (%d words, target %d-%d): %s",
            _recognition_sentence_word_count(sent),
            min_words,
            max_words,
            sent[:80],
        )
        return None
    ans_words = sent.split()
    if not target_is_verb and not _target_visible_in_sentence(word_key, sent):
        logger.warning(
            "Dropping exercise sentence — target word/phrase %r not visible in %r",
            word_key,
            sent[:80],
        )
        return None

    # Lowercase all scrambled words to avoid capitalization clue.
    protected_prep_indices = _protected_preposition_indices(ans_words, word_key)
    scrambled = []
    for idx, word in enumerate(ans_words):
        token = _protect_answer_chip(word, idx, protected_prep_indices)
        if token:
            scrambled.append(token)
    verb_form_hint = None
    conj_raw = (s.get("conjugated_verb") or "").rstrip(".!?,").strip()
    inf = s.get("infinitive")
    conj_tokens = [t.lower().rstrip(".!?,") for t in conj_raw.split()] if conj_raw else []

    tense_lower = (s.get("tense") or "").strip().lower()
    if target_is_verb:
        # Reviewed verb: conjugation metadata is required and any failure drops it.
        if not inf or not conj_tokens:
            logger.warning(
                "Dropping verb exercise — missing infinitive=%r or conjugated_verb=%r",
                inf,
                conj_raw,
            )
            return None
        res = _build_conjugation_blank(
            scrambled, s, word_key, target_entry, inf, conj_tokens, tense_lower,
            enforce_target_match=True,
        )
        if res is None:
            return None
        scrambled, verb_form_hint = res
    elif allow_supporting_conjugation and inf and conj_tokens:
        # Decoupled conjugation: hide a SUPPORTING verb (not the reviewed word) as a
        # conjugation blank — but ONLY if it is conjugated in one of the enabled
        # (selected) tenses. Never ask the learner to conjugate into a tense they
        # did not select. Any failure falls back to the plain word_order exercise.
        enabled_set = {_fold_text(t) for t in (enabled_tenses or [])}
        claimed_tense = _fold_text(s.get("tense") or "")
        tense_ok = not enabled_set or claimed_tense in enabled_set
        # The hint trusts s["tense"] without re-deriving the form, so only allow the
        # simple tenses the model labels reliably. For advanced tenses the model may
        # keep a presente form but label it condizionale/congiuntivo → mismatch.
        tense_reliable = claimed_tense in _SUPPORTING_CONJ_RELIABLE_TENSES
        is_bare_copula = inf.strip().casefold() in _SUPPORTING_CONJ_SKIP_LEMMAS
        if tense_ok and tense_reliable and not is_bare_copula:
            res = _build_conjugation_blank(
                scrambled, s, word_key, target_entry, inf, conj_tokens, tense_lower,
                enforce_target_match=False,
            )
            if res is not None:
                scrambled, verb_form_hint = res

    # Anti-adjacency shuffle
    ans_lower = [token for token in (_normalize_chip_token(w) for w in ans_words) if token]
    for _ in range(200):
        shuffler.shuffle(scrambled)
        ok = True
        for i in range(len(scrambled) - 1):
            a = _normalize_chip_token(_unprotect_answer_chip(scrambled[i]))
            b = _normalize_chip_token(_unprotect_answer_chip(scrambled[i + 1]))
            for k in range(len(ans_lower) - 1):
                if ans_lower[k] == a and ans_lower[k + 1] == b:
                    ok = False
                    break
            if not ok:
                break
        if ok:
            break

    # Process preposition placeholders from LLM tagging, then deterministically
    # detect whitelisted simple/articulated prepositions the LLM forgot to tag.
    preps = {}
    prep_idx = 0
    raw_preps = s.get("prepositions") or []
    if isinstance(raw_preps, list):
        for prep_entry in raw_preps:
            if not isinstance(prep_entry, dict):
                continue
            token = _normalize_prep_token(prep_entry.get("token") or "")
            if not token:
                continue
            if token not in ITALIAN_PREPOSITIONS:
                logger.info(
                    "Rejecting non-whitelisted prep tag %r in sentence %r",
                    token,
                    sent[:80],
                )
                continue
            distractors = prep_entry.get("distractors") or []
            if not isinstance(distractors, list):
                distractors = []
            prep_idx = _replace_prep_chip(
                scrambled,
                preps,
                prep_idx,
                token,
                distractors,
            )

    # Blank ONLY verb-governed prepositions (per the reference), not every free
    # preposition. This keeps the ? on the verb→preposition pairing the learner is
    # practising and stops genitive noun-modifiers (della Toscana, del film) from
    # flooding the slot. Returns [] when no verb in the sentence governs a tested
    # preposition — that card simply has no ? slot.
    governed_surfaces = _governed_prep_surface_tokens(s, ans_words, conj_tokens, inf)
    for chip in list(scrambled):
        token = _normalize_prep_token(chip)
        if token in ITALIAN_PREPOSITIONS and token in governed_surfaces:
            prep_idx = _replace_prep_chip(
                scrambled,
                preps,
                prep_idx,
                token,
                None,
            )

    scrambled = [_unprotect_answer_chip(chip) for chip in scrambled]

    return {
        "canonical_key": s.get("word", ""),
        "word": s.get("word", ""),
        "tense": s.get("tense", ""),
        "scrambled": scrambled,
        # Keep the original answer surface; the app normalizes punctuation when
        # comparing this with the selected chips.
        "answer": s.get("sentence", ""),
        "answer_translation": s.get("translation", ""),
        # Alias for callers/review tools that expect the prompt's JSON field name.
        "translation": s.get("translation", ""),
        "verb_form_hint": verb_form_hint,
        "preps": preps,
        "scenario_id": s.get("scenario_id", ""),
        "scenario_label": s.get("scenario_label", ""),
        "communicative_function": s.get("communicative_function", ""),
        "tense_policy": s.get("tense_policy", ""),
        "selected_tense": s.get("selected_tense", ""),
        "fallback_reason": s.get("fallback_reason"),
    }


def _review_scenario_anchor_lines(curriculum: dict) -> list[str]:
    """Return compact B1 scenario anchors from every curriculum category."""
    lines: list[str] = []
    for category in curriculum.get("categories") or []:
        if not isinstance(category, dict):
            continue
        label = str(category.get("label") or category.get("category_id") or "").strip()
        scenarios = [
            str(s).strip()
            for s in (category.get("common_scenarios") or [])
            if str(s).strip()
        ]
        functions = [
            str(f).strip()
            for f in (category.get("communicative_functions") or [])
            if str(f).strip()
        ]
        if not label and not scenarios and not functions:
            continue
        lines.append(
            f"- {label}: scenarios={', '.join(scenarios) or 'common B1 task'}; "
            f"functions={', '.join(functions) or 'practical communication'}"
        )
    return lines


def _build_review_exercise_prompt(
    top_errors: list[tuple[str, float]],
    curriculum: dict | None = None,
) -> str:
    prompt = _load_prompt("review_exercises_prompt.md")
    if curriculum is None:
        curriculum = _load_review_b1_curriculum()

    anchor_lines = _review_scenario_anchor_lines(curriculum)
    if anchor_lines:
        prompt += (
            "\n\n---\n\n"
            "## Complete B1 Scenario Anchor Menu\n\n"
            "Use these as scenario anchors, not as rejection gates. Prefer the "
            "input item's category hints when they fit naturally; otherwise choose "
            "the best common B1 setting for the word.\n\n"
            + "\n".join(anchor_lines)
        )

    scenario_sections = []
    for section in (12, 17, 18):
        body = _B1_SECTIONS.get(section, "")
        if body:
            scenario_sections.append(body)
    if scenario_sections:
        prompt += (
            "\n\n---\n\n"
            "## B1 Exam Scenario Matrix And Generation Rules\n\n"
            "Use these as the authority for recognition exercise scenarios. "
            "Choose scenario -> communicative function -> natural utterance. "
            "Scenario metadata is descriptive; the sentence quality matters most. "
            "If tense_enforced is true, use required_tense exactly and do not "
            "relabel a different verb form. If tense_enforced is false, preserve "
            "the exact target token/phrase visibly and use a natural supporting verb "
            "from enabled_tenses only. Use each item's min_words and "
            "max_words exactly; phrase items may be longer than single-token "
            "items when needed for context.\n\n"
            + "\n\n".join(scenario_sections)
        )

    prompt += (
        "\n\n---\n\n"
        "## Supplemental High-Value Scenario Families\n\n"
        + "\n".join(f"- {item}" for item in SUPPLEMENTAL_B1_SCENARIO_FAMILIES)
    )

    if top_errors:
        error_labels = {
            "conjugation": "verb conjugation",
            "word_order": "word order",
            "preposition": "prepositions",
            "article_gender": "article/gender agreement",
            "lexical": "vocabulary choice",
        }
        ranked = [error_labels.get(et, et) for et, _ in top_errors]
        prompt += (
            "\n\n---\n\n"
            "## Adaptive Focus\n\n"
            "This learner's recent error patterns (rate >=30%): "
            + ", ".join(ranked)
            + ". Emphasize these patterns only inside valid B1 scenario/function "
            "sentences. Do not create grammar-showcase sentences."
        )

    return prompt


def _coerce_positive_int(value, fallback: int) -> int:
    try:
        candidate = int(value)
    except (TypeError, ValueError):
        return fallback
    return candidate if candidate > 0 else fallback


def _recognition_tense_normalization_details(values) -> tuple[list[str], list[str], bool, bool]:
    known_by_fold = {
        str(tense).strip().casefold(): tense for tense in KNOWN_RECOGNITION_TENSES
    }
    if values is None:
        return list(DEFAULT_RECOGNITION_TENSES), [], True, False
    if not isinstance(values, list):
        return list(DEFAULT_RECOGNITION_TENSES), [str(values)], True, True
    normalized: list[str] = []
    rejected: list[str] = []
    for raw in values:
        raw_text = str(raw or "").strip()
        tense = known_by_fold.get(raw_text.casefold())
        if tense and tense not in normalized:
            normalized.append(tense)
        elif raw_text and tense is None:
            rejected.append(raw_text)
    fallback_used = not normalized
    return normalized or list(DEFAULT_RECOGNITION_TENSES), rejected, fallback_used, False


def _normalize_recognition_tenses(values) -> list[str]:
    normalized, _rejected, _fallback_used, _invalid_type = (
        _recognition_tense_normalization_details(values)
    )
    return normalized


def _disabled_recognition_tenses(enabled_tenses: list[str]) -> list[str]:
    enabled = set(_normalize_recognition_tenses(enabled_tenses))
    return [tense for tense in KNOWN_RECOGNITION_TENSES if tense not in enabled]


def _call_review_exercise_llm(
    prompt: str,
    llm_input: list[dict],
    rejected_reasons: list[dict] | None = None,
    *,
    enabled_tenses: list[str] | None = None,
) -> dict:
    enabled_tenses = _normalize_recognition_tenses(enabled_tenses)
    item_dicts = [item for item in llm_input if isinstance(item, dict)]
    item_bounds = [
        (
            _coerce_positive_int(item.get("min_words"), RECOGNITION_MIN_WORDS),
            _coerce_positive_int(item.get("max_words"), RECOGNITION_MAX_WORDS),
        )
        for item in item_dicts
    ] or [(RECOGNITION_MIN_WORDS, RECOGNITION_MAX_WORDS)]
    min_words, max_words = item_bounds[0]
    target_words = (min_words + max_words) // 2
    same_word_bounds = len(set(item_bounds)) == 1
    target_words_instruction = (
        f"target about {target_words} visible Italian words"
        if same_word_bounds
        else "target each item near the midpoint of its own min_words/max_words range"
    )
    disabled_tenses = _disabled_recognition_tenses(enabled_tenses)
    user_payload: dict[str, object] = {
        "items": llm_input,
        "enabled_tenses": enabled_tenses,
        "disabled_tenses": disabled_tenses,
        "fallback_tenses": list(RECOGNITION_FALLBACK_TENSES),
        "supported_tense_labels": list(KNOWN_RECOGNITION_TENSES),
        "tense_contract": {
            "selected_tenses": enabled_tenses,
            "fallback_tenses": list(RECOGNITION_FALLBACK_TENSES),
            "conjugation_must_use_required_tense": True,
            "word_order_prefers_selected_tenses": True,
            "word_order_may_use_fallback_tense_with_reason": True,
            "fixed_phrase_preservation_beats_tense_practice": True,
            "examples_do_not_override_enabled_tenses": True,
        },
        "generation_order": [
            "FIRST read enabled_tenses as selected_tenses and read fallback_tenses",
            "for conjugation, tense must equal required_tense",
            "for word_order, prefer selected_tenses when natural",
            "for word_order, use fallback_tenses when selected_tenses would distort the target",
            "always return tense_policy, selected_tense, and fallback_reason",
            "if tense_policy is selected_tense_used, tense must be a selected tense",
            "if tense_policy is fallback_used, tense must be a fallback tense and fallback_reason is required",
            "if tense_policy is fixed_phrase_preserved, copy the fixed phrase exactly",
            "choose any common B1 scenario anchor that fits the word naturally",
            "use item scenario/function hints only when they help",
            "write a short conversational B1 utterance",
            "if exercise_kind is conjugation, conjugate the target verb using required_tense",
            "if tense_enforced is true, use required_tense exactly",
            "if exercise_kind is word_order, keep the target visible and natural",
            "do not force an advanced tense if it creates a grammar-showcase sentence",
            "for fixed or idiomatic expressions with embedded verbs or clitics, keep the target expression exact; do not change its tense, person, words, clitics, apostrophes, or accents",
            "for fixed phrases, first use the exact phrase as the tense-bearing verb if it naturally carries a selected tense",
            "otherwise keep the exact phrase and add the simplest natural selected-tense supporting verb if it sounds natural",
            "if that would distort the sentence, preserve the exact phrase unchanged in a normal B1 sentence",
            "always preserve the target phrase/token visibly for word_order items",
            "for phrase targets, keep the phrase exact and include at least two visible context words outside the phrase",
            "if slot_requirements.prefer_preposition_slot is true, include one natural server-testable preposition slot",
            "when slot_requirements.preposition_slot_instruction is present, follow it: build the sentence around the concrete verb+preposition example it gives, keep that governed preposition visible, and set governed_by/governed_preposition accordingly",
            "PREFER sentences that use a verb governing a preposition (see verb_preposition_governance) followed by its governed preposition kept visible; that preposition becomes the ? blank and the governing verb need not be the target word",
            "the server blanks the preposition that comes right after the main verb (vado AL cinema, parlo DI calcio, torno DA Roma), never a genitive after a noun (paesaggio della Toscana); so to get a ? slot, follow the verb directly with its preposition — verbs from verb_preposition_governance are preferred but any verb that takes a preposition works",
            "whenever a verb in your sentence governs a preposition, set governed_by to that verb's infinitive and governed_preposition to the exact surface form you used (simple or articulated, e.g. a, di, su, al, della, alle), and keep that preposition visible",
            "if slot_requirements.prefer_conjugation_blank is true, ALSO include one verb conjugated in an enabled tense (it need not be the target) and return its conjugated_verb, infinitive, subject and tense; never mark a verb for conjugation in a tense that is not enabled",
            "the conjugation blank and the preposition blank are independent; a sentence may have either, both, or neither",
            target_words_instruction,
            "accept each item only within that item's min_words and max_words",
            f"non-phrase items are usually {RECOGNITION_MIN_WORDS}-{RECOGNITION_MAX_WORDS} words",
            "use at most one advanced tense pattern",
        ],
        "verb_preposition_governance": {
            "note": (
                "Verbs that govern a preposition (verb -> governed simple preposition). "
                "Use these (or other well-known ones) with the governed preposition "
                "visible so it becomes the ? blank. Articulated forms are fine "
                "(a+il=al, di+la=della, etc.) per the following noun."
            ),
            "pairs": _VERB_PREP_PROMPT_PAIRS,
        },
        "preposition_policy": {
            "server_tests": (
                "simple bare and articulated prepositions only: di, a, da, in, con, "
                "su, per, tra/fra plus del/dello/della/dei/degli/delle, al/allo/alla/"
                "ai/agli/alle, dal/dallo/dalla/dai/dagli/dalle, nel/nello/nella/nei/"
                "negli/nelle, sul/sullo/sulla/sui/sugli/sulle"
            ),
            "keep_visible": (
                "complex or adverbial prepositions such as verso, dopo, prima, "
                "attraverso, lungo, davanti, dietro, vicino, lontano"
            ),
            "fixed_expressions_visible": (
                "a piedi, a posto, a memoria, con cura, in macchina, in bici, in piedi"
            ),
            "output": "set prepositions to []; the server detects valid slots",
        },
    }
    if rejected_reasons:
        user_payload["retry_rejected_reasons"] = rejected_reasons
        user_payload["retry_instruction"] = (
            "Regenerate only these rejected words. Avoid the rejection reasons exactly. "
            "Before writing, read enabled_tenses and fallback_tenses again. "
            "When tense_enforced is true, the returned tense and conjugated_verb must "
            "match required_tense. Otherwise prefer enabled_tenses when natural, "
            "and use fallback_tenses only with tense_policy=fallback_used and a "
            "fallback_reason. Count words before returning JSON. "
            + (
                f"Aim for exactly {target_words} visible Italian words whenever possible; "
                if same_word_bounds
                else "Aim near each item's own word-count midpoint whenever possible; "
            )
            + "never fewer than the item's "
            "min_words or more than max_words."
        )

    resp = _groq_chat(
        "review_exercises",
        model=REVIEW_EXERCISE_LLM_MODEL,
        messages=[
            {"role": "system", "content": prompt},
            {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
        ],
        response_format={"type": "json_object"},
        temperature=0.2,
    )
    return json.loads(resp.choices[0].message.content)


def _call_review_exercise_length_repair_llm(
    spec: ExerciseSpec,
    *,
    enabled_tenses: list[str],
) -> dict:
    """Focused repair call for candidates that only failed the word-count gate."""
    enabled_tenses = _normalize_recognition_tenses(enabled_tenses)
    min_words = _coerce_positive_int(
        getattr(spec, "min_words", None),
        RECOGNITION_MIN_WORDS,
    )
    max_words = _coerce_positive_int(
        getattr(spec, "max_words", None),
        RECOGNITION_MAX_WORDS,
    )
    target_words = (min_words + max_words) // 2
    prompt = (
        "Return JSON only: "
        "{\"sentences\":[{\"word\":\"...\",\"scenario_id\":\"...\","
        "\"scenario_label\":\"...\",\"communicative_function\":\"...\","
        "\"tense\":\"...\",\"sentence\":\"...\",\"translation\":\"...\","
        "\"conjugated_verb\":\"...\",\"infinitive\":\"...\",\"subject\":\"...\","
        "\"tense_policy\":\"selected_tense_used\",\"selected_tense\":\"...\","
        "\"fallback_reason\":null,\"prepositions\":[]}]}\n"
        "Generate exactly one Italian B1 exercise sentence for the item. "
        f"The Italian sentence should have exactly {target_words} visible words "
        f"and must stay inside {min_words}-{max_words} visible words. "
        "Count learner-visible word chips, including apostrophe chips like l'ho as one. "
        "For conjugation, use required_tense. For word_order, prefer "
        "enabled_tenses but use fallback_tenses when needed with tense_policy. "
        "For exercise_kind=conjugation, "
        "conjugate the target verb itself and do not leave the bare infinitive in "
        "the sentence. For exercise_kind=word_order, keep the exact target text "
        "visible. If the target is fixed or idiomatic, first try a selected "
        "tense on the phrase itself or a separate visible supporting verb; if "
        "that is unnatural, keep the exact phrase in a normal B1 sentence. Do "
        "not change the phrase's tense, person, words, or clitics. Set "
        "conjugated_verb to a visible form. Use a "
        "concrete everyday B1 setting. Set prepositions to []."
    )
    item = spec.as_llm_item()
    payload = {
        "items": [item],
        "enabled_tenses": enabled_tenses,
        "disabled_tenses": _disabled_recognition_tenses(enabled_tenses),
        "fallback_tenses": list(RECOGNITION_FALLBACK_TENSES),
        "supported_tense_labels": list(KNOWN_RECOGNITION_TENSES),
        "repair_reason": (
            "previous candidate failed "
            f"{min_words}-{max_words} word length"
        ),
    }
    resp = _groq_chat(
        "review_exercises_repair",
        model=REVIEW_EXERCISE_LLM_MODEL,
        messages=[
            {"role": "system", "content": prompt},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ],
        response_format={"type": "json_object"},
        temperature=0.1,
    )
    return json.loads(resp.choices[0].message.content)


def _validation_error(
    reason_code: str,
    field: str = "",
    *,
    detail: str | None = None,
) -> dict:
    error = {"reason_code": reason_code, "field": field}
    if detail:
        error["detail"] = detail
    return error


def _short_sentence_filler(missing_words: int) -> str:
    """Return only semantically low-risk filler for near-valid short rows."""
    if missing_words == 1:
        return "oggi"
    return ""


def _translation_suffix_for_filler(filler: str) -> str:
    if filler == "oggi":
        return "today"
    return ""


_SHORT_REPAIR_TEMPORAL_BLOCKERS = {
    "ieri",
    "domani",
    "stamattina",
    "stasera",
    "stanotte",
    "pomeriggio",
    "mattina",
    "sera",
    "settimana",
    "ora",
    "adesso",
}
_SHORT_REPAIR_TRANSLATION_TEMPORAL_BLOCKERS = {
    "today",
    "now",
    "currently",
    "tomorrow",
    "yesterday",
    "tonight",
    "morning",
    "afternoon",
    "evening",
}


def _repair_short_candidate_row(row: dict) -> dict:
    """Lengthen otherwise plausible 4-word declarative rows before validation."""
    sentence = row.get("sentence")
    if not isinstance(sentence, str):
        return row
    translation = row.get("translation")
    if not isinstance(translation, str) or not translation.strip():
        return row
    count = _recognition_sentence_word_count(sentence)
    if count != RECOGNITION_MIN_WORDS - 1:
        return row
    if sentence.rstrip().endswith(("?", "!")):
        return row
    if translation.rstrip().endswith(("?", "!")):
        return row
    tense = str(row.get("tense") or "").strip().casefold()
    if tense and tense != "presente":
        return row
    sentence_tokens = {token.casefold() for token in _word_tokens(sentence)}
    if "oggi" in sentence_tokens:
        return row
    if sentence_tokens & _SHORT_REPAIR_TEMPORAL_BLOCKERS:
        return row

    missing = RECOGNITION_MIN_WORDS - count
    filler = _short_sentence_filler(missing)
    if not filler:
        return row

    stripped = sentence.rstrip().rstrip(".")
    repaired = dict(row)
    repaired["sentence"] = f"{stripped} {filler}."
    if _recognition_sentence_word_count(repaired["sentence"]) < RECOGNITION_MIN_WORDS:
        return row
    suffix = _translation_suffix_for_filler(filler)
    if not suffix:
        logger.warning("No translation suffix for short exercise filler %r", filler)
        return row
    translation_tokens = {token.casefold() for token in _word_tokens(translation)}
    if suffix.casefold() in translation_tokens:
        return row
    if translation_tokens & _SHORT_REPAIR_TRANSLATION_TEMPORAL_BLOCKERS:
        return row
    repaired["translation"] = translation.rstrip().rstrip(".!?") + f" {suffix}."
    return repaired


def _candidate_validation_errors(
    spec: ExerciseSpec,
    row,
    *,
    enabled_tenses: list[str] | None = None,
) -> list[dict]:
    if not isinstance(row, dict):
        return [_validation_error("candidate_not_object")]
    errors: list[dict] = []
    word = str(row.get("word") or "").strip().casefold()
    if word != spec.canonical_key:
        errors.append(_validation_error("word_mismatch", "word"))
    sentence = row.get("sentence")
    if not isinstance(sentence, str) or not sentence.strip():
        errors.append(_validation_error("missing_sentence", "sentence"))
        return errors
    _apply_default_tense_policy(spec, row, enabled_tenses)

    context = spec.as_context()
    if spec.exercise_kind == EXERCISE_KIND_CONJUGATION:
        # Conjugation specs are clean one-word infinitives, including reflexives.
        # A reflexive infinitive drills on its base verb ("affacciarsi" ->
        # "affacciare"), which the conjugated proclitic form ("mi affaccio")
        # matches; the model may return either spelling of the infinitive.
        verb_analysis = (spec.target_entry or {}).get("verb_analysis") or {}
        raw_expected = _fold_text(
            str(verb_analysis.get("infinitive") or spec.target_text or "").strip()
        )
        expected_infinitive = _reflexive_base_infinitive(raw_expected)
        has_valid_target_infinitive = bool(
            _SINGLE_INFINITIVE_RE.fullmatch(expected_infinitive)
        )
        if not has_valid_target_infinitive:
            errors.append(_validation_error("invalid_conjugation_target", "infinitive"))
        returned_infinitive = _fold_text(str(row.get("infinitive") or "").strip())
        if not returned_infinitive:
            errors.append(_validation_error("missing_infinitive", "infinitive"))
        # Compare on the base infinitive so reflexive/base spellings are
        # interchangeable in both directions (store may hold "affacciare" while
        # the model returns "affacciarsi", or vice versa).
        elif (
            has_valid_target_infinitive
            and _reflexive_base_infinitive(returned_infinitive) != expected_infinitive
        ):
            errors.append(_validation_error("target_infinitive_mismatch", "infinitive"))
        conjugated_tokens = {
            _fold_text(token) for token in _word_tokens(str(row.get("conjugated_verb") or ""))
        }
        if has_valid_target_infinitive and expected_infinitive in conjugated_tokens:
            errors.append(
                _validation_error("conjugated_verb_contains_infinitive", "conjugated_verb")
            )
        # The tense-form matcher resolves forms against the infinitive; give it the
        # base so reflexive forms (mi affaccio / mi affacciavo) validate by tense.
        if expected_infinitive != raw_expected:
            norm_entry = dict(spec.target_entry or {})
            norm_va = dict(norm_entry.get("verb_analysis") or {})
            norm_va["infinitive"] = expected_infinitive
            norm_entry["verb_analysis"] = norm_va
            context["target_entry"] = norm_entry
            context["target_key"] = expected_infinitive
    content_rejection = _scenario_content_guard_rejection_reason_for_spec(spec, row)
    if content_rejection:
        logger.info(
            "Review content_guard rejected word=%s reason=%s sentence=%r tense=%r "
            "conjugated_verb=%r",
            spec.canonical_key,
            content_rejection,
            row.get("sentence"),
            row.get("tense"),
            row.get("conjugated_verb"),
        )
        errors.append(
            _validation_error(
                "content_guard",
                "sentence",
                detail=content_rejection,
            )
        )
    for metadata_field in ("scenario_id", "scenario_label", "communicative_function"):
        value = row.get(metadata_field)
        if not isinstance(value, str) or not value.strip():
            errors.append(_validation_error("missing_scenario_metadata", metadata_field))
    # Tense correctness is the lesson for a clean-verb conjugation drill, so the
    # required-tense form/label guards apply there. For word_order recognition the
    # supporting verb's tense is incidental — the target word is the lesson — so we
    # do not reject on it (and the server recomputes tense_policy authoritatively).
    if spec.exercise_kind == EXERCISE_KIND_CONJUGATION:
        tense_rejection = _required_tense_rejection_reason(row, context)
        if tense_rejection:
            errors.append(_validation_error("tense_guard", "conjugated_verb"))
        else:
            allowed_tenses = set(enabled_tenses or DEFAULT_RECOGNITION_TENSES)
            checked_tense = (
                str(spec.required_tense or "").strip()
                if spec.tense_enforced
                else str(row.get("tense") or "").strip()
            )
            if checked_tense not in allowed_tenses:
                errors.append(_validation_error("tense_not_enabled", "tense"))
    errors.extend(_tense_policy_validation_errors(spec, row, enabled_tenses))
    disabled_tense_rejection = _disabled_tense_in_sentence_reason(spec, row, enabled_tenses)
    if disabled_tense_rejection:
        errors.append(_validation_error("disabled_tense_in_sentence", "sentence"))
    external_compound_rejection = _target_phrase_used_in_external_compound_reason(
        spec,
        sentence,
    )
    if external_compound_rejection:
        errors.append(
            _validation_error("target_phrase_used_in_external_compound", "sentence")
        )
    if not _passes_b1_exercise_complexity_guard(sentence):
        errors.append(_validation_error("overcomplex_b1_sentence", "sentence"))
    if _recognition_length_rejection_reason_for_spec(spec, sentence):
        errors.append(_validation_error("sentence_length", "sentence"))
    conjugated_verb = str(row.get("conjugated_verb") or "").strip()
    if spec.exercise_kind == EXERCISE_KIND_CONJUGATION:
        # The conjugated verb IS the answer for a conjugation drill, so it must be
        # present and visible. For word_order recognition it is advisory metadata
        # (the target word is the lesson), so a stray/absent value never rejects.
        if not conjugated_verb:
            errors.append(_validation_error("missing_conjugated_verb", "conjugated_verb"))
        elif not _token_sequence_visible_in_sentence(conjugated_verb, sentence):
            errors.append(_validation_error("conjugated_verb_not_in_sentence", "conjugated_verb"))
    if spec.visibility_rule == VISIBILITY_EXACT_PHRASE:
        phrase_visibility_rejection = _target_phrase_visibility_rejection_reason(
            spec.canonical_key,
            sentence,
        )
        if phrase_visibility_rejection:
            errors.append(_validation_error(phrase_visibility_rejection, "sentence"))
    elif (
        spec.visibility_rule == VISIBILITY_EXACT_TOKEN
        and not _target_visible_in_sentence(spec.canonical_key, sentence)
    ):
        errors.append(_validation_error("target_not_visible", "sentence"))
    return errors


def _validate_candidate(
    spec: ExerciseSpec,
    row,
    *,
    requested_keys: set[str],
    enabled_tenses: list[str] | None = None,
    rng: random.Random | None = None,
    validation_trace_id: str = "",
) -> tuple[dict | None, list[dict]]:
    if isinstance(row, dict):
        row = _repair_short_candidate_row(row)
    errors = _candidate_validation_errors(spec, row, enabled_tenses=enabled_tenses)
    if errors:
        return None, errors

    ex = _postprocess_sentence(
        row,
        spec.canonical_key,
        spec.target_entry,
        spec.exercise_kind == EXERCISE_KIND_CONJUGATION,
        requested_keys=requested_keys,
        rng=rng,
        word_bounds=(spec.min_words, spec.max_words),
        # Scenario metadata is validated for content quality above, but exact
        # category/scenario membership is no longer a route-level rejection.
        scenario_context=None,
        enabled_tenses=enabled_tenses,
        # Decoupled conjugation: a non-verb target may still hide a supporting verb
        # as a conjugation blank when this spec was selected for it.
        allow_supporting_conjugation=bool(
            spec.slot_requirements.get("prefer_conjugation_blank")
        ),
    )
    if ex is None:
        return None, [_validation_error("postprocess_rejected")]
    if spec.exercise_kind == EXERCISE_KIND_CONJUGATION and not ex.get("verb_form_hint"):
        return None, [_validation_error("missing_conjugation_hint", "conjugated_verb")]
    if any(
        len((prep_data or {}).get("distractors") or []) < 2
        for prep_data in (ex.get("preps") or {}).values()
    ):
        return None, [_validation_error("prep_distractors", "prepositions")]

    ex["canonical_key"] = spec.canonical_key
    ex["word"] = spec.canonical_key
    ex["exercise_kind"] = spec.exercise_kind
    if validation_trace_id:
        ex["validation_trace_id"] = validation_trace_id
    return ex, []


def _first_sentence_for_spec(result: dict, spec: ExerciseSpec) -> dict | None:
    if not isinstance(result, dict):
        return None
    sentences = result.get("sentences")
    if not isinstance(sentences, list):
        return None
    for row in sentences:
        if isinstance(row, dict) and str(row.get("word") or "").strip().casefold() == spec.canonical_key:
            return row
    return None


def _review_candidate_debug(row) -> dict:
    if not isinstance(row, dict):
        return {"candidate_type": type(row).__name__}
    fields = (
        "word",
        "sentence",
        "translation",
        "tense",
        "conjugated_verb",
        "infinitive",
        "subject",
        "scenario_id",
        "scenario_label",
        "communicative_function",
    )
    return {
        field: row.get(field)
        for field in fields
        if row.get(field) not in (None, "")
    }


def _generate_exercise_for_spec(
    spec: ExerciseSpec,
    *,
    prompt: str,
    enabled_tenses: list[str] | None = None,
    requested_keys: set[str],
    trace_id: str,
) -> tuple[dict | None, ExerciseSkip | None, list[dict]]:
    if not enabled_tenses:
        enabled_tenses = list(DEFAULT_RECOGNITION_TENSES)
    rejected_reasons: list[dict] | None = None
    trace: list[dict] = []
    last_errors: list[dict] = []

    for attempt in ("initial", "retry"):
        try:
            result = _call_review_exercise_llm(
                prompt,
                [spec.as_llm_item()],
                rejected_reasons,
                enabled_tenses=enabled_tenses,
            )
        except Exception as e:
            logger.warning("LLM error for review exercise word=%s: %s", spec.canonical_key, e)
            last_errors = [_validation_error("llm_error")]
            trace.append({"stage": attempt, "status": "llm_error", "errors": last_errors})
            break

        row = _first_sentence_for_spec(result, spec)
        if row is None:
            last_errors = [_validation_error("llm_missing_sentence", "sentences")]
        else:
            ex, last_errors = _validate_candidate(
                spec,
                row,
                requested_keys=requested_keys,
                enabled_tenses=enabled_tenses,
                rng=random.Random(f"{trace_id}:{spec.canonical_key}:{attempt}"),
                validation_trace_id=f"{trace_id}:{spec.canonical_key}",
            )
            if ex is not None:
                trace.append({"stage": attempt, "status": "accepted"})
                return ex, None, trace
        rejection_trace = {
            "stage": attempt,
            "status": "rejected",
            "errors": last_errors,
        }
        if row is not None:
            rejection_trace["candidate"] = _review_candidate_debug(row)
        trace.append(rejection_trace)
        if attempt == "retry":
            break
        rejected_reasons = [
            {
                "word": spec.canonical_key,
                "reason_code": err.get("reason_code", "validation_failed"),
                "field": err.get("field", ""),
                "detail": err.get("detail", ""),
            }
            for err in last_errors
        ]

    if (
        any(err.get("reason_code") == "sentence_length" for err in last_errors)
        and not any(err.get("reason_code") == "tense_guard" for err in last_errors)
    ):
        try:
            result = _call_review_exercise_length_repair_llm(
                spec,
                enabled_tenses=enabled_tenses,
            )
        except Exception as e:
            logger.warning(
                "LLM length repair error for review exercise word=%s: %s",
                spec.canonical_key,
                e,
            )
            trace.append(
                {
                    "stage": "length_repair",
                    "status": "llm_error",
                    "errors": [_validation_error("llm_error")],
                }
            )
        else:
            row = _first_sentence_for_spec(result, spec)
            if row is None:
                last_errors = [_validation_error("llm_missing_sentence", "sentences")]
            else:
                ex, last_errors = _validate_candidate(
                    spec,
                    row,
                    requested_keys=requested_keys,
                    enabled_tenses=enabled_tenses,
                    rng=random.Random(f"{trace_id}:{spec.canonical_key}:length_repair"),
                    validation_trace_id=f"{trace_id}:{spec.canonical_key}",
                )
                if ex is not None:
                    trace.append({"stage": "length_repair", "status": "accepted"})
                    return ex, None, trace
            rejection_trace = {
                "stage": "length_repair",
                "status": "rejected",
                "errors": last_errors,
            }
            if row is not None:
                rejection_trace["candidate"] = _review_candidate_debug(row)
            trace.append(rejection_trace)

    # Deterministic fallbacks still obey the app's enabled tense settings. If a
    # safe fallback needs a disabled tense, the item skips rather than cheating.
    fallback = _fallback_review_sentence(spec.as_llm_item(), enabled_tenses=enabled_tenses)
    if fallback is not None:
        ex, fallback_errors = _validate_candidate(
            spec,
            fallback,
            requested_keys=requested_keys,
            enabled_tenses=enabled_tenses,
            rng=random.Random(f"{trace_id}:{spec.canonical_key}:fallback"),
            validation_trace_id=f"{trace_id}:{spec.canonical_key}",
        )
        if ex is not None:
            trace.append({"stage": "fallback", "status": "accepted"})
            return ex, None, trace
        trace.append(
            {
                "stage": "fallback",
                "status": "rejected",
                "errors": fallback_errors,
                "candidate": _review_candidate_debug(fallback),
            }
        )
        return (
            None,
            _exercise_skip(
                spec.canonical_key,
                "fallback",
                "fallback_validation_failed",
                retryable=False,
            ),
            trace,
        )

    reason = last_errors[0].get("reason_code", "validation_failed") if last_errors else "validation_failed"
    field = last_errors[0].get("field", "") if last_errors else ""
    return (
        None,
        _exercise_skip(
            spec.canonical_key,
            "llm" if reason == "llm_error" else "validation",
            reason,
            field=field,
            retryable=False,
        ),
        trace,
    )


def _fallback_review_sentence(
    word_entry: dict,
    enabled_tenses: list[str] | None = None,
) -> dict | None:
    """Deterministic fallback for known high-risk recognition words."""
    word = str(word_entry.get("word") or "").casefold()
    allowed_tenses = {
        str(tense or "").strip().casefold()
        for tense in (enabled_tenses or [])
        if str(tense or "").strip()
    }
    scenario_id = word_entry.get("scenario_id", "")
    scenario_label = (
        word_entry.get("scenario_hints")
        or word_entry.get("allowed_scenarios")
        or ["Everyday B1 task"]
    )[0]
    communicative_function = (
        word_entry.get("communicative_function_hints")
        or word_entry.get("allowed_functions")
        or ["description"]
    )[0]

    examples = {
        "scorso": {
            "tense": "passato prossimo",
            "sentence": "Il mese scorso ho visitato Firenze.",
            "translation": "Last month I visited Florence.",
            "conjugated_verb": "ho visitato",
            "infinitive": "visitare",
            "subject": "io",
        },
        "urlare": {
            "tense": "presente",
            "sentence": "Il vicino urla troppo oggi.",
            "translation": "The neighbor yells too much today.",
            "conjugated_verb": "urla",
            "infinitive": "urlare",
            "subject": "il vicino",
        },
        "ripetere": {
            "tense": "imperativo",
            "sentence": "Ripeta l'indirizzo, per favore.",
            "translation": "Please repeat the address.",
            "conjugated_verb": "ripeta",
            "infinitive": "ripetere",
            "subject": "Lei",
        },
        "raggiungere": {
            "tense": "presente",
            "sentence": "Raggiungo la stazione a piedi oggi.",
            "translation": "I reach the station on foot today.",
            "conjugated_verb": "raggiungo",
            "infinitive": "raggiungere",
            "subject": "io",
        },
        "riuscire": {
            "tense": "presente",
            "sentence": "Riesco a lavorare in città.",
            "translation": "I manage to work in town.",
            "conjugated_verb": "riesco",
            "infinitive": "riuscire",
            "subject": "io",
        },
        "evitare": {
            "tense": "presente",
            "sentence": "Evito il pesce al ristorante.",
            "translation": "I avoid fish at the restaurant.",
            "conjugated_verb": "evito",
            "infinitive": "evitare",
            "subject": "io",
        },
        "sponda": {
            "tense": "presente",
            "sentence": "Cammino lungo la sponda del fiume.",
            "translation": "I walk along the river bank.",
            "conjugated_verb": "cammino",
            "infinitive": "camminare",
            "subject": "io",
        },
        "accrescere": {
            "tense": "passato prossimo",
            "sentence": "Ho accresciuto la mia sicurezza al corso.",
            "translation": "I increased my confidence in the course.",
            "conjugated_verb": "ho accresciuto",
            "infinitive": "accrescere",
            "subject": "io",
        },
        "un tappeto": {
            "tense": "passato prossimo",
            "sentence": "Ho comprato un tappeto per casa.",
            "translation": "I bought a rug for home.",
            "conjugated_verb": "ho comprato",
            "infinitive": "comprare",
            "subject": "io",
        },
        "bilocale": {
            "tense": "presente",
            "sentence": "Vivo in un bilocale oggi.",
            "translation": "I live in a two-room apartment today.",
            "conjugated_verb": "vivo",
            "infinitive": "vivere",
            "subject": "io",
        },
        "risarcimento": {
            "tense": "presente",
            "sentence": "Ricevo il risarcimento oggi stesso.",
            "translation": "I receive the compensation today.",
            "conjugated_verb": "ricevo",
            "infinitive": "ricevere",
            "subject": "io",
        },
        "sorriso": {
            "tense": "passato prossimo",
            "sentence": "Il suo sorriso mi ha rassicurato.",
            "translation": "His smile reassured me.",
            "conjugated_verb": "ha rassicurato",
            "infinitive": "rassicurare",
            "subject": "il suo sorriso",
        },
        "soffice": {
            "tense": "presente",
            "sentence": "Questo pane soffice piace ai bambini.",
            "translation": "This soft bread appeals to the children.",
            "conjugated_verb": "piace",
            "infinitive": "piacere",
            "subject": "questo pane",
        },
        "intorno": {
            "tense": "presente",
            "sentence": "Cammino intorno al parco ogni mattina.",
            "translation": "I walk around the park every morning.",
            "conjugated_verb": "cammino",
            "infinitive": "camminare",
            "subject": "io",
        },
        "appena": {
            "tense": "presente",
            "sentence": "Appena arrivo, ti chiamo subito.",
            "translation": "As soon as I arrive, I call you right away.",
            "conjugated_verb": "chiamo",
            "infinitive": "chiamare",
            "subject": "io",
        },
        "arredare": {
            "tense": "imperfetto",
            "sentence": "Arredavo il salotto con cura.",
            "translation": "I used to furnish the living room with care.",
            "conjugated_verb": "arredavo",
            "infinitive": "arredare",
            "subject": "io",
        },
        "cura": {
            "tense": "presente",
            "sentence": "La cura inizia domani mattina.",
            "translation": "The treatment starts tomorrow morning.",
            "conjugated_verb": "inizia",
            "infinitive": "iniziare",
            "subject": "la cura",
        },
        "le fa vedere": {
            "tense": "presente",
            "sentence": "Maria le fa vedere la stanza.",
            "translation": "Maria shows her the room.",
            "conjugated_verb": "fa",
            "infinitive": "fare",
            "subject": "Maria",
        },
        "concludere": {
            "tense": "futuro semplice",
            "sentence": "Concluderò la riunione entro le cinque.",
            "translation": "I will end the meeting by five.",
            "conjugated_verb": "concluderò",
            "infinitive": "concludere",
            "subject": "io",
        },
        "sbrigare": {
            "tense": "condizionale presente",
            "sentence": "Sbrigherei volentieri la pratica domani.",
            "translation": "I would gladly handle the paperwork tomorrow.",
            "conjugated_verb": "sbrigherei",
            "infinitive": "sbrigare",
            "subject": "io",
        },
        "foglio": {
            "tense": "presente",
            "sentence": "Compilo il foglio in comune.",
            "translation": "I fill in the form at city hall.",
            "conjugated_verb": "compilo",
            "infinitive": "compilare",
            "subject": "io",
        },
        "consegna": {
            "tense": "presente",
            "sentence": "La consegna arriva domani mattina.",
            "translation": "The delivery arrives tomorrow morning.",
            "conjugated_verb": "arriva",
            "infinitive": "arrivare",
            "subject": "la consegna",
        },
        "trascorrere": {
            "tense": "imperativo",
            "sentence": "Trascorri il weekend con noi.",
            "translation": "Spend the weekend with us.",
            "conjugated_verb": "trascorri",
            "infinitive": "trascorrere",
            "subject": "tu",
        },
        "suona il campanello": {
            "tense": "presente",
            "sentence": "Il postino suona il campanello.",
            "translation": "The mail carrier rings the doorbell.",
            "conjugated_verb": "suona",
            "infinitive": "suonare",
            "subject": "il postino",
        },
        "estive": {
            "tense": "presente",
            "sentence": "Le vacanze estive iniziano a giugno.",
            "translation": "The summer holidays start in June.",
            "conjugated_verb": "iniziano",
            "infinitive": "iniziare",
            "subject": "le vacanze",
        },
        "alle 14 circa": {
            "tense": "presente",
            "sentence": "Ci incontriamo alle 14 circa.",
            "translation": "We meet around 2 pm.",
            "conjugated_verb": "incontriamo",
            "infinitive": "incontrare",
            "subject": "noi",
        },
        "almeno": {
            "tense": "presente",
            "sentence": "Devo aspettare almeno venti minuti alla fermata.",
            "translation": "I have to wait at least twenty minutes at the stop.",
            "conjugated_verb": "devo",
            "infinitive": "dovere",
            "subject": "io",
        },
        "superare": {
            "tense": "passato prossimo",
            "sentence": "Ho superato l'esame di italiano.",
            "translation": "I passed the Italian exam.",
            "conjugated_verb": "ho superato",
            "infinitive": "superare",
            "subject": "io",
        },
        "sorpreso": {
            "tense": "presente",
            "sentence": "Sono sorpreso dal film oggi.",
            "translation": "I am surprised by the film today.",
            "conjugated_verb": "sono",
            "infinitive": "essere",
            "subject": "io",
        },
        "ottenere": {
            "tense": "presente",
            "sentence": "Ottengo un documento in comune oggi.",
            "translation": "I obtain a document at city hall today.",
            "conjugated_verb": "ottengo",
            "infinitive": "ottenere",
            "subject": "io",
        },
        "affacciare": {
            "tense": "presente",
            "sentence": "La finestra affaccia sul cortile oggi.",
            "translation": "The window overlooks the courtyard today.",
            "conjugated_verb": "affaccia",
            "infinitive": "affacciare",
            "subject": "la finestra",
        },
        "rivolgere": {
            "tense": "presente",
            "sentence": "Rivolgo una domanda al medico oggi.",
            "translation": "I address a question to the doctor today.",
            "conjugated_verb": "rivolgo",
            "infinitive": "rivolgere",
            "subject": "io",
        },
        "matrimoniale": {
            "tense": "presente",
            "sentence": "Prenoto una camera matrimoniale oggi.",
            "translation": "I book a double room today.",
            "conjugated_verb": "prenoto",
            "infinitive": "prenotare",
            "subject": "io",
        },
        "godere": {
            "tense": "presente",
            "sentence": "Godo della musica a casa.",
            "translation": "I enjoy music at home.",
            "conjugated_verb": "godo",
            "infinitive": "godere",
            "subject": "io",
        },
        "smettere": {
            "tense": "presente",
            "sentence": "Smetto di lavorare in città.",
            "translation": "I stop working in town.",
            "conjugated_verb": "smetto",
            "infinitive": "smettere",
            "subject": "io",
        },
        "salutare": {
            "tense": "presente",
            "sentence": "Lui saluta gli amici oggi.",
            "translation": "He greets the friends today.",
            "conjugated_verb": "saluta",
            "infinitive": "salutare",
            "subject": "lui",
        },
        "mezza età": {
            "tense": "presente",
            "sentence": "Sono di mezza età adesso.",
            "translation": "I am middle-aged now.",
            "conjugated_verb": "sono",
            "infinitive": "essere",
            "subject": "io",
        },
        "colmo": {
            "tense": "presente",
            "sentence": "Il bicchiere è colmo di acqua.",
            "translation": "The glass is full of water.",
            "conjugated_verb": "è",
            "infinitive": "essere",
            "subject": "il bicchiere",
        },
        "fastidioso": {
            "tense": "presente",
            "sentence": "Il rumore nell'appartamento è fastidioso.",
            "translation": "The noise in the apartment is annoying.",
            "conjugated_verb": "è",
            "infinitive": "essere",
            "subject": "il rumore",
        },
        "prima o poi": {
            "tense": "presente",
            "sentence": "Prima o poi devo prenotare la visita.",
            "translation": "Sooner or later I have to book the appointment.",
            "conjugated_verb": "devo",
            "infinitive": "dovere",
            "subject": "io",
        },
        "i vostri comodi": {
            "tense": "imperativo",
            "sentence": "Fate pure i vostri comodi adesso.",
            "translation": "Please take your time now.",
            "conjugated_verb": "fate",
            "infinitive": "fare",
            "subject": "voi",
            "communicative_function": "suggestion",
        },
        "anzi": [
            {
                "tense": "futuro semplice",
                "sentence": "Anzi, partirò domani mattina presto.",
                "translation": "Actually, I will leave early tomorrow morning.",
                "conjugated_verb": "partirò",
                "infinitive": "partire",
                "subject": "io",
            },
        ],
        "stretta": [
            {
                "tense": "futuro semplice",
                "sentence": "Eviterò la strada stretta domani.",
                "translation": "I will avoid the narrow street tomorrow.",
                "conjugated_verb": "eviterò",
                "infinitive": "evitare",
                "subject": "io",
            },
        ],
        "attrezzatura": [
            {
                "tense": "futuro semplice",
                "sentence": "Porterò questa attrezzatura al corso.",
                "translation": "I will bring this equipment to the course.",
                "conjugated_verb": "porterò",
                "infinitive": "portare",
                "subject": "io",
            },
        ],
        "cartina": [
            {
                "tense": "futuro semplice",
                "sentence": "Userò la cartina alla stazione domani.",
                "translation": "I will use the map at the station tomorrow.",
                "conjugated_verb": "userò",
                "infinitive": "usare",
                "subject": "io",
            },
        ],
        "è stata sistemata": [
            {
                "tense": "imperativo",
                "sentence": "Controlla se è stata sistemata bene.",
                "translation": "Check whether it has been fixed well.",
                "conjugated_verb": "controlla",
                "infinitive": "controllare",
                "subject": "tu",
                "communicative_function": "instruction",
            },
        ],
        "ce l'ho": [
            {
                "tense": "imperativo",
                "sentence": "Dimmi se ce l'ho in borsa.",
                "translation": "Tell me if I have it in my bag.",
                "conjugated_verb": "dimmi",
                "infinitive": "dire",
                "subject": "tu",
                "communicative_function": "request",
            },
            {
                "tense": "futuro semplice",
                "sentence": "Domani controllerò se ce l'ho ancora.",
                "translation": "Tomorrow I will check whether I still have it.",
                "conjugated_verb": "controllerò",
                "infinitive": "controllare",
                "subject": "io",
                "communicative_function": "description",
            },
        ],
        "in fondo ognuno di noi": [
            {
                "tense": "futuro semplice",
                "sentence": "In fondo ognuno di noi sbaglierà qualche volta.",
                "translation": "Deep down each of us will make mistakes sometimes.",
                "conjugated_verb": "sbaglierà",
                "infinitive": "sbagliare",
                "subject": "ognuno di noi",
                "communicative_function": "opinion",
            },
        ],
        "tutto sommato": [
            {
                "tense": "futuro semplice",
                "sentence": "Tutto sommato prenderò il treno domani.",
                "translation": "All things considered, I will take the train tomorrow.",
                "conjugated_verb": "prenderò",
                "infinitive": "prendere",
                "subject": "io",
                "communicative_function": "opinion",
            },
            {
                "tense": "imperativo",
                "sentence": "Tutto sommato prendi il treno oggi.",
                "translation": "All things considered, take the train today.",
                "conjugated_verb": "prendi",
                "infinitive": "prendere",
                "subject": "tu",
                "communicative_function": "suggestion",
            },
        ],
        "mi pare": [
            {
                "tense": "imperativo",
                "sentence": "Controlla, mi pare utile questo modulo.",
                "translation": "Check, this form seems useful to me.",
                "conjugated_verb": "controlla",
                "infinitive": "controllare",
                "subject": "tu",
                "communicative_function": "request",
            },
            {
                "tense": "futuro semplice",
                "sentence": "Domani controllerò, mi pare utile il modulo.",
                "translation": "Tomorrow I will check; the form seems useful to me.",
                "conjugated_verb": "controllerò",
                "infinitive": "controllare",
                "subject": "io",
                "communicative_function": "opinion",
            },
        ],
        "fammi vedere": {
            "tense": "imperativo",
            "sentence": "Fammi vedere il documento, per favore.",
            "translation": "Show me the document, please.",
            "conjugated_verb": "fammi",
            "infinitive": "fare",
            "subject": "tu",
            "communicative_function": "request",
        },
        "è tutto a posto": [
            {
                "tense": "imperativo",
                "sentence": "Dimmi se è tutto a posto.",
                "translation": "Tell me if everything is all right.",
                "conjugated_verb": "dimmi",
                "infinitive": "dire",
                "subject": "tu",
                "communicative_function": "request",
            },
            {
                "tense": "futuro semplice",
                "sentence": "Domani controllerò se è tutto a posto.",
                "translation": "Tomorrow I will check whether everything is all right.",
                "conjugated_verb": "controllerò",
                "infinitive": "controllare",
                "subject": "io",
                "communicative_function": "description",
            },
        ],
        "anello": [
            {
                "tense": "presente",
                "sentence": "Compro un anello in centro oggi.",
                "translation": "I buy a ring downtown today.",
                "conjugated_verb": "compro",
                "infinitive": "comprare",
                "subject": "io",
            },
            {
                "tense": "futuro semplice",
                "sentence": "Comprerò un anello in centro domani.",
                "translation": "I will buy a ring downtown tomorrow.",
                "conjugated_verb": "comprerò",
                "infinitive": "comprare",
                "subject": "io",
            },
        ],
        "sporco": [
            {
                "tense": "presente",
                "sentence": "Il tavolo sporco è in cucina.",
                "translation": "The dirty table is in the kitchen.",
                "conjugated_verb": "è",
                "infinitive": "essere",
                "subject": "il tavolo",
            },
            {
                "tense": "futuro semplice",
                "sentence": "Pulirò il tavolo sporco domani.",
                "translation": "I will clean the dirty table tomorrow.",
                "conjugated_verb": "pulirò",
                "infinitive": "pulire",
                "subject": "io",
            },
        ],
        "verso": [
            {
                "tense": "futuro semplice",
                "sentence": "Camminerò verso la stazione domani.",
                "translation": "I will walk toward the station tomorrow.",
                "conjugated_verb": "camminerò",
                "infinitive": "camminare",
                "subject": "io",
            },
        ],
        "spartire": [
            {
                "tense": "presente",
                "sentence": "Spartisco il conto con Marco oggi.",
                "translation": "I split the bill with Marco today.",
                "conjugated_verb": "spartisco",
                "infinitive": "spartire",
                "subject": "io",
            },
            {
                "tense": "futuro semplice",
                "sentence": "Spartirò il conto con Marco domani.",
                "translation": "I will split the bill with Marco tomorrow.",
                "conjugated_verb": "spartirò",
                "infinitive": "spartire",
                "subject": "io",
            },
        ],
        "chiacchiere": [
            {
                "tense": "futuro semplice",
                "sentence": "Eviterò le chiacchiere in ufficio.",
                "translation": "I will avoid gossip at the office.",
                "conjugated_verb": "eviterò",
                "infinitive": "evitare",
                "subject": "io",
            },
        ],
        "si parte": [
            {
                "tense": "imperativo",
                "sentence": "Dimmi se si parte dalla stazione.",
                "translation": "Tell me whether we leave from the station.",
                "conjugated_verb": "dimmi",
                "infinitive": "dire",
                "subject": "tu",
                "communicative_function": "request",
            },
            {
                "tense": "futuro semplice",
                "sentence": "Domani controllerò se si parte.",
                "translation": "Tomorrow I will check whether we leave.",
                "conjugated_verb": "controllerò",
                "infinitive": "controllare",
                "subject": "io",
                "communicative_function": "description",
            },
            {
                "tense": "condizionale presente",
                "sentence": "Potrei chiedere se si parte oggi.",
                "translation": "I could ask whether we leave today.",
                "conjugated_verb": "potrei",
                "infinitive": "potere",
                "subject": "io",
                "communicative_function": "request",
            },
        ],
        "guadagnare": [
            {
                "tense": "presente",
                "sentence": "Guadagno mille euro al mese.",
                "translation": "I earn one thousand euros per month.",
                "conjugated_verb": "guadagno",
                "infinitive": "guadagnare",
                "subject": "io",
            },
            {
                "tense": "futuro semplice",
                "sentence": "Guadagnerò mille euro al mese.",
                "translation": "I will earn one thousand euros per month.",
                "conjugated_verb": "guadagnerò",
                "infinitive": "guadagnare",
                "subject": "io",
            },
        ],
        "valigia": [
            {
                "tense": "futuro semplice",
                "sentence": "Porterò la valigia in stazione domani.",
                "translation": "I will bring the suitcase to the station tomorrow.",
                "conjugated_verb": "porterò",
                "infinitive": "portare",
                "subject": "io",
            },
        ],
        "consigli": [
            {
                "tense": "futuro semplice",
                "sentence": "Chiederò consigli al medico domani.",
                "translation": "I will ask the doctor for advice tomorrow.",
                "conjugated_verb": "chiederò",
                "infinitive": "chiedere",
                "subject": "io",
            },
        ],
        "ringraziare": [
            {
                "tense": "futuro semplice",
                "sentence": "Ringrazierò il medico domani mattina.",
                "translation": "I will thank the doctor tomorrow morning.",
                "conjugated_verb": "ringrazierò",
                "infinitive": "ringraziare",
                "subject": "io",
            },
        ],
        "mestiere": [
            {
                "tense": "futuro semplice",
                "sentence": "Parlerò del mestiere a scuola domani.",
                "translation": "I will talk about the job at school tomorrow.",
                "conjugated_verb": "parlerò",
                "infinitive": "parlare",
                "subject": "io",
            },
        ],
        "al posto tuo": [
            {
                "tense": "condizionale presente",
                "sentence": "Potrei chiamare il medico al posto tuo.",
                "translation": "I could call the doctor in your place.",
                "conjugated_verb": "potrei",
                "infinitive": "potere",
                "subject": "io",
                "communicative_function": "suggestion",
            },
        ],
    }
    raw_examples = examples.get(word)
    if not raw_examples:
        return None
    candidates = raw_examples if isinstance(raw_examples, list) else [raw_examples]
    required_tense = str(word_entry.get("required_tense") or "").casefold()
    if required_tense:
        candidates = [
            candidate
            for candidate in candidates
            if str(candidate.get("tense") or "").casefold() == required_tense
        ]
    elif allowed_tenses:
        candidate_tenses = set(allowed_tenses)
        if word_entry.get("exercise_kind") == EXERCISE_KIND_WORD_ORDER:
            candidate_tenses.update(
                str(tense).casefold() for tense in RECOGNITION_FALLBACK_TENSES
            )
        candidates = [
            candidate
            for candidate in candidates
            if str(candidate.get("tense") or "").casefold() in candidate_tenses
        ]
    if not candidates:
        return None
    example = candidates[0]
    example_tense = str(example.get("tense") or "").strip()
    if example_tense.casefold() in allowed_tenses:
        tense_policy = TENSE_POLICY_SELECTED
        selected_tense = example_tense
        fallback_reason = None
    elif word_entry.get("target_shape") == TARGET_SHAPE_FIXED_PHRASE:
        tense_policy = TENSE_POLICY_FIXED_PHRASE
        selected_tense = _first_selected_tense(enabled_tenses)
        fallback_reason = FALLBACK_REASON_FIXED_PHRASE
    else:
        tense_policy = TENSE_POLICY_FALLBACK
        selected_tense = _first_selected_tense(enabled_tenses)
        fallback_reason = FALLBACK_REASON_SELECTED_TENSE_UNNATURAL

    return {
        "word": word_entry.get("word", ""),
        "scenario_id": scenario_id,
        "scenario_label": scenario_label,
        "communicative_function": communicative_function,
        "tense_policy": tense_policy,
        "selected_tense": selected_tense,
        "fallback_reason": fallback_reason,
        "prepositions": [],
        **example,
    }


def _collect_review_exercises(
    sentences: list,
    *,
    store: dict,
    requested_keys: set[str],
    scenario_contexts: dict[str, dict],
    accepted_keys: set[str] | None = None,
) -> tuple[list[dict], list[dict]]:
    exercises: list[dict] = []
    rejected: list[dict] = []
    accepted = accepted_keys if accepted_keys is not None else set()

    for s in sentences:
        if not isinstance(s, dict):
            continue
        raw_word = s.get("word")
        word_key = raw_word.strip().lower() if isinstance(raw_word, str) else ""
        if not word_key or word_key in accepted:
            continue
        target_entry = store.get(word_key) if word_key else None
        target_is_verb = _is_conjugation_drill_target(word_key, target_entry)
        context = scenario_contexts.get(word_key)
        pre_rejection = _scenario_guard_rejection_reason(s, context)
        tense_rejection = _required_tense_rejection_reason(s, context)
        length_rejection = _recognition_length_rejection_reason(str(s.get("sentence") or ""))
        ex = _postprocess_sentence(
            s,
            word_key,
            target_entry,
            target_is_verb,
            requested_keys=requested_keys,
            scenario_context=context,
        )
        if ex is not None:
            exercises.append(ex)
            accepted.add(word_key)
        else:
            rejected.append(
                {
                    "word": word_key,
                    "reason": pre_rejection
                    or tense_rejection
                    or length_rejection
                    or "postprocess rejected",
                    "sentence": s.get("sentence", ""),
                }
            )

    return exercises, rejected


def _log_review_exercise_summary(
    *,
    trace_id: str,
    client_trace_id: str = "",
    body: dict,
    keys: list[str],
    active_b1_priorities: list[str],
    tense_pool: list[str],
) -> None:
    skipped = body.get("skipped") or []
    exercises = body.get("exercises") or []
    skip_counts = Counter(
        f"{skip.get('stage') or 'unknown'}:{skip.get('reason_code') or 'unknown'}"
        for skip in skipped
        if isinstance(skip, dict)
    )
    generated_keys = [
        ex.get("canonical_key") or ex.get("word")
        for ex in exercises
        if isinstance(ex, dict)
    ]
    skip_details = [
        {
            "key": skip.get("canonical_key"),
            "stage": skip.get("stage"),
            "reason": skip.get("reason_code"),
            "field": skip.get("field"),
            "retryable": skip.get("retryable"),
        }
        for skip in skipped
        if isinstance(skip, dict)
    ]
    logger.info(
        "review_exercises trace=%s client_trace=%s requested=%s target=%s "
        "eligible=%s generated=%s priorities=%s tenses=%s skips=%s key_sample=%s",
        trace_id,
        client_trace_id or "-",
        body.get("requested_count"),
        body.get("target_count"),
        body.get("eligible_count"),
        body.get("generated_count"),
        active_b1_priorities,
        tense_pool,
        dict(sorted(skip_counts.items())),
        keys[:8],
    )
    logger.info(
        "review_exercises_detail trace=%s client_trace=%s requested_keys=%s "
        "generated_keys=%s skipped=%s",
        trace_id,
        client_trace_id or "-",
        keys,
        generated_keys,
        skip_details,
    )


_REVIEW_DEBUG_LIST_LIMIT = 80
_REVIEW_DEBUG_SENSITIVE_KEYS = {
    "messages",
    "prompt",
    "raw_payload",
    "raw_response",
    "response",
    "llm_payload",
    "llm_response",
}


def _request_debug_flag(value) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().casefold() in {"1", "true", "yes", "on", "debug"}
    return False


def _safe_review_debug_value(value):
    if isinstance(value, ExerciseSkip):
        return value.as_dict()
    if isinstance(value, ExerciseSpec):
        return {
            "canonical_key": value.canonical_key,
            "target_shape": value.target_shape,
            "exercise_kind": value.exercise_kind,
            "visibility_rule": value.visibility_rule,
            "required_tense": value.required_tense,
            "tense_enforced": value.tense_enforced,
            "b1_priority": value.b1_priority,
            "b1_category": value.b1_category,
            "scenario_id": value.scenario_id,
            "min_words": value.min_words,
            "max_words": value.max_words,
            "slot_requirements": value.slot_requirements,
        }
    if isinstance(value, dict):
        safe: dict[str, object] = {}
        for key, item in value.items():
            key_text = str(key)
            if key_text.casefold() in _REVIEW_DEBUG_SENSITIVE_KEYS:
                safe[key_text] = "<redacted>"
            else:
                safe[key_text] = _safe_review_debug_value(item)
        return safe
    if isinstance(value, (list, tuple)):
        return [
            _safe_review_debug_value(item)
            for item in list(value)[:_REVIEW_DEBUG_LIST_LIMIT]
        ]
    if isinstance(value, set):
        return [
            _safe_review_debug_value(item)
            for item in sorted(value, key=str)[:_REVIEW_DEBUG_LIST_LIMIT]
        ]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _log_review_exercise_debug(trace_id: str, event: str, **fields) -> None:
    safe_fields = {
        str(key): _safe_review_debug_value(value)
        for key, value in fields.items()
    }
    payload = {"trace_id": trace_id, "event": event, **safe_fields}
    print(
        "REVIEW_EXERCISES_DEBUG_JSON "
        + json.dumps(payload, ensure_ascii=False, sort_keys=True),
        flush=True,
    )


def _produce_verb_rng(seed: int, key: str, *parts: str) -> random.Random:
    return produce_conjugation.produce_verb_rng(seed, key, *parts)


PRODUCE_MIN_WORDS = produce_conjugation.PRODUCE_MIN_WORDS
PRODUCE_MAX_WORDS = produce_conjugation.PRODUCE_MAX_WORDS


def _fast_produce_frame_for_verb(infinitive: str) -> tuple[str, str]:
    return produce_conjugation.fast_produce_frame_for_verb(infinitive)


def _fast_produce_cue(infinitive: str, tense: str, person: str, frame_en: str) -> str:
    return produce_conjugation.fast_produce_cue(infinitive, tense, person, frame_en)


def _thing_subject_produce_surface(
    infinitive: str,
    tense: str,
    person: str,
    form: str,
) -> tuple[str, str, str] | None:
    return produce_conjugation.thing_subject_produce_surface(infinitive, tense, person, form)


def _review_generation_deps() -> server_review_generation.ReviewExerciseGenerationDeps:
    return server_review_generation.ReviewExerciseGenerationDeps(
        max_target_count=REVIEW_EXERCISE_MAX_TARGET_COUNT,
        default_target_count=20,
        load_srs_store=lambda: vocab_store._read_srs_file(SRS_VOCAB_FILE),
        normalize_tenses=_recognition_tense_normalization_details,
        normalize_b1_priorities=_normalize_b1_priorities,
        load_mistake_stats=_load_mistake_stats,
        load_curriculum=_load_review_b1_curriculum,
        compile_exercise_spec=_compile_exercise_spec,
        is_conjugation_spec=lambda spec: spec.exercise_kind == EXERCISE_KIND_CONJUGATION,
        required_tense_quota=_required_tense_quota,
        assign_preposition_slot_targets=_assign_preposition_slot_targets,
        assign_conjugation_blank_targets=_assign_conjugation_blank_targets,
        build_prompt=_build_review_exercise_prompt,
        generate_for_spec=_generate_exercise_for_spec,
        logger=logger,
    )


def _produce_batch_model() -> str:
    """Model for the batched produce-frame call. Swap to gpt-4o by setting
    PRODUCE_BATCH_MODEL=gpt-4o on the server; any 'gpt-*' value routes to the OpenAI
    Responses API, anything else to Groq chat. Defaults to the shared 70b model."""
    return os.environ.get("PRODUCE_BATCH_MODEL", REVIEW_EXERCISE_LLM_MODEL)


def _call_produce_frames_batch(specs: list) -> tuple[dict, float]:
    """ONE LLM call for ALL verbs -> a reusable, tense-neutral B1 FRAME per verb.
    Returns ``({verb_casefold: {frame_it, frame_en, governed_prep, scenario}}, cost_usd)``.
    The model never conjugates and never picks the subject; verbecc + the server fill
    every (tense, person) cell. Cost is logged via llm_usage for either provider.
    """
    prompt = _load_prompt("conjugation_produce_prompt.md")
    payload = {
        "verbs": [{"verb": s.canonical_key, "b1_category": s.b1_category} for s in specs],
        "verb_preposition_governance": {
            "pairs": _VERB_PREP_PROMPT_PAIRS,
            "note": (
                "If a verb governs a preposition, put it right after {VERB} and set "
                "that verb's governed_prep to the surface preposition."
            ),
        },
    }
    model = _produce_batch_model()
    user = json.dumps(payload, ensure_ascii=False)
    if model.startswith("gpt-"):
        resp = llm_usage.logged_responses(
            OpenAI(), feature="produce_conjugation", provider="openai", data_dir=DATA_DIR,
            model=model, instructions=prompt,
            input="Return json frames for these verbs:\n" + user,
            text={"format": {"type": "json_object"}},
        )
        content = resp.output_text
        inp, out = llm_usage._extract_responses_usage(resp)
    else:
        resp = _groq_chat(
            "produce_conjugation", model=model,
            messages=[
                {"role": "system", "content": prompt},
                {"role": "user", "content": user},
            ],
            response_format={"type": "json_object"}, temperature=0.4,
        )
        content = resp.choices[0].message.content
        inp, out = llm_usage._extract_chat_usage(resp)
    # Cost is captured from the (already-made, already-paid) call BEFORE parsing, so a
    # malformed body still settles the real spend instead of wrongly refunding it.
    cost = llm_usage.compute_cost_usd(model, inp, out)
    frames: dict[str, dict] = {}
    try:
        data = json.loads(content)
        raw = data.get("frames") if isinstance(data, dict) else None
        for fr in raw or []:
            if not isinstance(fr, dict):
                continue  # tolerate a malformed item without losing the rest / the cost
            v = str(fr.get("verb") or "").strip().casefold()
            if v:
                frames[v] = fr
    except (ValueError, TypeError, AttributeError):
        return {}, cost  # bad body, but the call was made + paid -> settle the cost
    return frames, cost


def generate_fast_produce_conjugation(
    canonical_keys: list[str],
    tenses: list[str],
    *,
    seed: int = 0,
    debug: bool = False,
    persons: list[str] | None = None,
) -> dict:
    """Instant conjugation-produce cards: deterministic frame + verbecc forms.

    Same response shape as ``generate_produce_conjugation`` for app compatibility,
    but it never calls an LLM and never writes SRS state.
    """
    store = vocab_store._read_srs_file(SRS_VOCAB_FILE)
    folded = {str(k).casefold(): v for k, v in store.items() if k}
    supported_tenses = [t for t in tenses if produce_conjugation.tense_supported_in_produce(t)]

    verbs_out: list[dict] = []
    skipped: list[dict] = [
        {"tense": t, "reason_code": "tense_unsupported_in_produce"}
        for t in tenses
        if not produce_conjugation.tense_supported_in_produce(t)
    ]
    requested = 0
    requested_persons = [
        p for p in (persons or []) if p in produce_conjugation.PRODUCE_PERSON_LABELS
    ]

    for raw_key in canonical_keys:
        key = str(raw_key or "").strip()
        if not key:
            continue
        requested += 1
        fold = key.casefold()
        entry = folded.get(fold)
        if entry is None:
            skipped.append({"canonical_key": key, "reason_code": "missing_srs_entry"})
            continue
        if fold in produce_conjugation.PRODUCE_EXCLUDED_VERBS:
            skipped.append({"canonical_key": key, "reason_code": "defective_or_impersonal"})
            continue
        if not _is_conjugation_drill_target(fold, entry):
            skipped.append({"canonical_key": key, "reason_code": "not_a_clean_verb"})
            continue

        frame_it, frame_en = _fast_produce_frame_for_verb(fold)
        if not produce_conjugation.valid_frame(frame_it):
            skipped.append({"canonical_key": key, "reason_code": "invalid_fast_frame"})
            continue
        cards: list[dict] = []
        base_persons = (
            produce_conjugation.persons_for_verb(fold)
            or produce_conjugation.PRODUCE_PERSON_LABELS
        )
        person_pool = (
            [p for p in base_persons if p in requested_persons]
            if requested_persons
            else list(base_persons)
        )
        if not person_pool:
            skipped.append({"canonical_key": key, "reason_code": "no_eligible_persons"})
            continue
        cells = produce_conjugation.assign_person_cells(
            supported_tenses,
            rng=_produce_verb_rng(seed, fold),
            persons=person_pool,
        )
        computed: list[tuple[dict, str]] = []
        for cell in cells:
            person, tense = cell["person"], cell["tense"]
            subj_it, _subj_en, gender = produce_conjugation.PRODUCE_PRONOUNS[person]
            form = conjugator.conjugate_answer(
                fold, tense, person=subj_it, gender=gender, governed=False
            )
            if not form:
                skipped.append(
                    {
                        "canonical_key": key,
                        "tense": tense,
                        "person": person,
                        "reason_code": "not_conjugable",
                    }
                )
                continue

            computed.append((cell, form))

        if produce_conjugation.frame_leaks_any_form(
            frame_it, [form for _cell, form in computed]
        ):
            skipped.append({"canonical_key": key, "reason_code": "fast_frame_leaks_verb"})
            continue

        for cell, form in computed:
            person, tense = cell["person"], cell["tense"]
            subj_it, _subj_en, gender = produce_conjugation.PRODUCE_PRONOUNS[person]
            thing_surface = _thing_subject_produce_surface(fold, tense, person, form)
            if thing_surface is None:
                sentence = frame_it.replace("{SUBJ}", subj_it).replace("{VERB}", form).strip()
                translation = produce_conjugation.fast_produce_translation(
                    fold,
                    tense,
                    person,
                    translation=entry.get("translation"),
                    rest=produce_conjugation.fast_produce_rest_for_frame(fold),
                ) or frame_en
                subject = subj_it
            else:
                sentence, translation, subject = thing_surface
            row = {
                "word": fold,
                "infinitive": fold,
                "sentence": sentence,
                "translation": translation,
                "conjugated_verb": form,
                "subject": subject,
                "tense": tense,
                "scenario_id": "fast_conjugation",
                "scenario_label": "Fast conjugation",
                "communicative_function": "conjugation practice",
                "governed_by": None,
                "governed_preposition": None,
            }
            ex = _postprocess_sentence(
                row,
                fold,
                entry,
                True,
                requested_keys={fold},
                enabled_tenses=[tense],
                rng=_produce_verb_rng(seed, fold, tense, person),
                word_bounds=(4, 14),
            )
            if ex is None:
                skipped.append(
                    {
                        "canonical_key": key,
                        "tense": tense,
                        "person": person,
                        "reason_code": "postprocess_rejected",
                    }
                )
                continue

            ex["scrambled"] = [c for c in ex["scrambled"] if c.casefold() != fold]
            ex["verb_form_hint"] = "(%s, %s)" % (tense, person)
            ex["person"] = person
            ex["expected"] = form
            pins_gender = person == "lui/lei"
            ex["accepted_forms"] = produce_conjugation.build_accepted_forms(
                form, person=person, subject_gender=(gender if pins_gender else None)
            )
            ex["auxiliary_hidden"] = len(form.split()) > 1
            ex["infinitive"] = fold
            ex["produce_kind"] = "conjugation"
            ex["frame_mode"] = "deterministic"
            cards.append(ex)

        if cards:
            verbs_out.append({"canonical_key": fold, "infinitive": fold, "cards": cards})
        else:
            skipped.append({"canonical_key": key, "reason_code": "no_cards_generated"})

    return {
        "verbs": verbs_out,
        "skipped": skipped,
        "requested_count": requested,
        "generated_count": sum(len(v["cards"]) for v in verbs_out),
        "llm_calls": 0,
        "llm_cost_usd": 0.0,
        "tenses": list(tenses),
        "frame_mode": "deterministic",
    }


def generate_produce_conjugation(
    canonical_keys: list[str],
    tenses: list[str],
    *,
    seed: int = 0,
    debug: bool = False,
) -> dict:
    """Conjugation-produce cards: ONE LLM frame per verb; verbecc fills each
    (tense, person) cell deterministically. READ-ONLY (never advances the SRS).

    Each card: scrambled non-verb chips (verb hidden, NO infinitive chip — typed
    from memory), ``verb_form_hint="(tense, person)"``, ``expected`` + ``accepted_forms``
    (from verbecc), ``auxiliary_hidden``, optional governed ``?`` prep, ``produce_kind``.
    Per-cell failures are explicit ``skipped`` entries, never silent drops.
    """
    curriculum = _load_review_b1_curriculum()
    store = vocab_store._read_srs_file(SRS_VOCAB_FILE)
    folded = {str(k).casefold(): v for k, v in store.items() if k}
    active = list(DEFAULT_ACTIVE_B1_PRIORITIES)

    # A single declarative frame can only render the indicative/conditional tenses
    # correctly; congiuntivo/imperativo are dropped here (recorded once, not per verb).
    supported_tenses = [t for t in tenses if produce_conjugation.tense_supported_in_produce(t)]

    verbs_out: list[dict] = []
    skipped: list[dict] = [
        {"tense": t, "reason_code": "tense_unsupported_in_produce"}
        for t in tenses
        if not produce_conjugation.tense_supported_in_produce(t)
    ]
    requested = 0
    llm_calls = 0  # batched frame call (0 or 1) — for cost-ledger settlement
    llm_cost = 0.0  # actual $ of the batch call, settled by the route
    # No supported tense in the request -> nothing to produce; skip all LLM cost.
    if not supported_tenses:
        return {
            "verbs": [],
            "skipped": skipped,
            "requested_count": 0,
            "generated_count": 0,
            "llm_calls": 0,
            "llm_cost_usd": 0.0,
            "tenses": list(tenses),
        }
    # Pass A: eligibility — collect the verbs we will ask the LLM to frame.
    eligible: list[tuple[str, str, "ExerciseSpec"]] = []
    for raw_key in canonical_keys:
        key = str(raw_key or "").strip()
        if not key:
            continue
        requested += 1
        fold = key.casefold()
        if fold in produce_conjugation.PRODUCE_EXCLUDED_VERBS:
            skipped.append({"canonical_key": key, "reason_code": "defective_or_impersonal"})
            continue
        spec, skip = _compile_exercise_spec(key, folded.get(fold), curriculum, active, None)
        if spec is None:
            skipped.append(
                {
                    "canonical_key": key,
                    "stage": getattr(skip, "stage", "eligibility"),
                    "reason_code": getattr(skip, "reason_code", "ineligible"),
                }
            )
            continue
        if spec.exercise_kind != EXERCISE_KIND_CONJUGATION:
            skipped.append({"canonical_key": key, "reason_code": "not_a_clean_verb"})
            continue
        # Length is enforced below on visible units; keep the postprocess gate wide.
        spec.min_words, spec.max_words = 4, 14
        eligible.append((key, fold, spec))

    if not eligible:
        return {
            "verbs": [],
            "skipped": skipped,
            "requested_count": requested,
            "generated_count": 0,
            "llm_calls": 0,
            "llm_cost_usd": 0.0,
            "tenses": list(tenses),
        }

    # ONE LLM call for ALL eligible verbs (Groq-70b by default; gpt-4o via
    # PRODUCE_BATCH_MODEL). verbecc still fills every cell deterministically.
    try:
        frames, llm_cost = _call_produce_frames_batch([s for _, _, s in eligible])
        llm_calls = 1
    except Exception as exc:  # noqa: BLE001 - surface as skips, never 500 the batch
        logger.warning("produce batch frame LLM failed: %s", exc)
        skipped.extend({"canonical_key": k, "reason_code": "llm_error"} for k, _, _ in eligible)
        return {
            "verbs": [],
            "skipped": skipped,
            "requested_count": requested,
            "generated_count": 0,
            "llm_calls": 0,
            "llm_cost_usd": 0.0,
            "tenses": list(tenses),
        }

    # Pass B: build cards per verb from its returned frame.
    for key, fold, spec in eligible:
        frame = frames.get(spec.canonical_key.casefold()) or {}
        if not frame:
            skipped.append({"canonical_key": key, "reason_code": "no_frame_returned"})
            continue
        frame_it = str(frame.get("frame_it") or "")
        frame_en = str(frame.get("frame_en") or "")
        gov_prep = frame.get("governed_prep") or None
        # Only honor a governed prep that actually sits right after {VERB}; otherwise
        # drop it (build cards without a prep slot) so we never blank a noun modifier
        # like the genitive "di" in "con il medico di famiglia".
        if gov_prep and not produce_conjugation.prep_follows_verb(frame_it, gov_prep):
            gov_prep = None
        if not produce_conjugation.valid_frame(frame_it):
            skipped.append({"canonical_key": key, "reason_code": "bad_frame"})
            continue
        # Pass 1: compute every cell's form with verbecc (governed=False; the {VERB}
        # slot is never the infinitive-complement concept). None -> not conjugable.
        computed: list[tuple[dict, str]] = []
        for cell in produce_conjugation.assign_person_cells(
            supported_tenses,
            rng=_produce_verb_rng(seed, fold),
            persons=produce_conjugation.persons_for_verb(spec.canonical_key),
        ):
            person, tense = cell["person"], cell["tense"]
            subj_it, _subj_en, gender = produce_conjugation.PRODUCE_PRONOUNS[person]
            form = conjugator.conjugate_answer(
                spec.canonical_key, tense, person=subj_it, gender=gender, governed=False
            )
            if not form:
                skipped.append(
                    {"canonical_key": key, "tense": tense, "person": person,
                     "reason_code": "not_conjugable"}
                )
                continue
            computed.append((cell, form))

        # Leak check against the ACTUAL surfaces we will insert (exact for short-stem
        # irregulars). A leaked form would survive as a visible chip -> drop the frame.
        uses_thing_subject_frame = (
            produce_conjugation.thing_subject_frame(spec.canonical_key, "lui/lei") is not None
        )
        if (
            not uses_thing_subject_frame
            and produce_conjugation.frame_leaks_any_form(frame_it, [f for _, f in computed])
        ):
            skipped.append({"canonical_key": key, "reason_code": "frame_leaks_verb"})
            continue

        # Pass 2: build a card per cell.
        cards: list[dict] = []
        for cell, form in computed:
            person, tense = cell["person"], cell["tense"]
            subj_it, _subj_en, gender = produce_conjugation.PRODUCE_PRONOUNS[person]
            thing_surface = _thing_subject_produce_surface(spec.canonical_key, tense, person, form)
            if thing_surface is None:
                sentence = frame_it.replace("{SUBJ}", subj_it).replace("{VERB}", form).strip()
                # Per-cell English cue that matches the target tense+person ("they would
                # rush to the neighbor's aid"), built from the LLM-provided English verb
                # forms. Falls back to the subjectless base gloss if `en` is malformed.
                en_cue = produce_conjugation.english_for_cell(frame.get("en"), tense, person)
                translation = en_cue or " ".join(
                    frame_en.replace("{SUBJ}", "").replace("{VERB}", "").split()
                )
                subject = subj_it
            else:
                sentence, translation, subject = thing_surface
            # Count the verb (incl. a compound aux+participle) as ONE visible unit.
            units = len(sentence.split()) - max(0, len(form.split()) - 1)
            if not (PRODUCE_MIN_WORDS <= units <= PRODUCE_MAX_WORDS):
                skipped.append(
                    {"canonical_key": key, "tense": tense, "person": person,
                     "reason_code": "sentence_length"}
                )
                continue
            row = {
                "word": spec.canonical_key,
                "infinitive": spec.canonical_key,
                "sentence": sentence,
                "translation": translation,
                "conjugated_verb": form,
                "subject": subject,
                "tense": tense,
                "scenario_id": str(frame.get("scenario") or frame.get("scenario_id") or "produce"),
                "scenario_label": str(
                    frame.get("scenario_label") or frame.get("scenario") or "Produce"
                ),
                "communicative_function": str(frame.get("communicative_function") or "description"),
                "governed_by": spec.canonical_key if gov_prep else None,
                "governed_preposition": gov_prep,
            }
            ex = _postprocess_sentence(
                row,
                spec.canonical_key,
                spec.target_entry,
                True,
                requested_keys={spec.canonical_key},
                enabled_tenses=[tense],
                rng=_produce_verb_rng(seed, fold, tense, person),
                word_bounds=(spec.min_words, spec.max_words),
            )
            if ex is None:
                skipped.append(
                    {"canonical_key": key, "tense": tense, "person": person,
                     "reason_code": "postprocess_rejected"}
                )
                continue
            # 4B: hide the verb entirely — drop the infinitive chip the recognition
            # blank-builder inserts (produce = type the form from memory).
            inf_l = spec.canonical_key.casefold()
            ex["scrambled"] = [c for c in ex["scrambled"] if c.casefold() != inf_l]
            ex["verb_form_hint"] = "(%s, %s)" % (tense, person)
            ex["person"] = person
            ex["expected"] = form
            # Only 3rd-sing pins gender: it renders as masculine "lui", so the
            # feminine participle is wrong. "loro" is gender-ambiguous (could be all
            # women -> "sono andate"), and io/tu/noi/voi leave the speaker's gender
            # open, so all of those keep both agreements (subject_gender=None).
            pins_gender = person == "lui/lei"
            ex["accepted_forms"] = produce_conjugation.build_accepted_forms(
                form, person=person, subject_gender=(gender if pins_gender else None)
            )
            ex["auxiliary_hidden"] = len(form.split()) > 1
            ex["infinitive"] = spec.canonical_key
            ex["produce_kind"] = "conjugation"
            cards.append(ex)

        if cards:
            verbs_out.append(
                {
                    "canonical_key": spec.canonical_key,
                    "infinitive": spec.canonical_key,
                    "cards": cards,
                }
            )
        else:
            skipped.append({"canonical_key": key, "reason_code": "no_cards_generated"})

    return {
        "verbs": verbs_out,
        "skipped": skipped,
        "requested_count": requested,
        "generated_count": sum(len(v["cards"]) for v in verbs_out),
        "llm_calls": llm_calls,
        "llm_cost_usd": llm_cost,
        "tenses": list(tenses),
    }


@app.route("/review/exercises", methods=["POST"])
def generate_review_exercises():
    """Generate sentence construction exercises for reviewed words."""

    data = request.json
    trace_id = uuid.uuid4().hex[:10]
    if not isinstance(data, dict):
        logger.warning(
            "review_exercises trace=%s invalid_request reason=invalid_json payload_type=%s",
            trace_id,
            type(data).__name__,
        )
        return jsonify({"error": "canonical_keys array required"}), 400
    if not data.get("canonical_keys"):
        logger.warning(
            "review_exercises trace=%s invalid_request reason=missing_canonical_keys payload_keys=%s",
            trace_id,
            sorted(data.keys()),
        )
        return jsonify({"error": "canonical_keys array required"}), 400
    if not isinstance(data.get("canonical_keys"), list):
        logger.warning(
            "review_exercises trace=%s invalid_request reason=canonical_keys_not_array payload_keys=%s",
            trace_id,
            sorted(data.keys()),
        )
        return jsonify({"error": "canonical_keys must be an array"}), 400

    client_trace_id = str(
        data.get("client_trace_id") or request.headers.get("X-Review-Client-Trace") or ""
    ).strip()
    debug = (
        _request_debug_flag(data.get("debug"))
        or _request_debug_flag(data.get("trace"))
        or _request_debug_flag(request.headers.get("X-Review-Debug"))
    )

    def debug_log(event: str, **fields) -> None:
        if debug:
            _log_review_exercise_debug(
                trace_id,
                event,
                client_trace_id=client_trace_id,
                **fields,
            )

    result = server_review_generation.build_review_exercises(
        server_review_generation.ReviewExerciseRequest(
            data=data,
            trace_id=trace_id,
            client_trace_id=client_trace_id,
            debug=debug,
        ),
        _review_generation_deps(),
        debug_log=debug_log,
    )
    _log_review_exercise_summary(
        trace_id=trace_id,
        client_trace_id=client_trace_id,
        body=result.body,
        keys=result.keys,
        active_b1_priorities=result.active_b1_priorities,
        tense_pool=result.tense_pool,
    )
    return jsonify(result.body)


# ============ LESSON LEARNINGS ENDPOINTS ============


@app.route("/saveLessonLearnings", methods=["POST"])
def save_lesson_learnings():
    """
    Save a lesson learning entry from ChatGPT.
    Expected payload: { title, summary, content (markdown) }
    """

    data = request.json
    if not data:
        return jsonify({"error": "No data provided"}), 400

    title = data.get("title", "Untitled Lesson")
    summary = data.get("summary", "")
    content = data.get("content", "")

    if not content:
        return jsonify({"error": "Content is required"}), 400

    entry = {
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "title": title,
        "summary": summary,
        "content": content,
    }

    try:
        with vocab_file_lock():
            current_data = []
            if os.path.exists(LESSON_LEARNINGS_FILE):
                with open(LESSON_LEARNINGS_FILE, "r", encoding="utf-8") as f:
                    try:
                        current_data = json.load(f)
                    except json.JSONDecodeError:
                        current_data = []

            current_data.append(entry)
            _atomic_write_json(LESSON_LEARNINGS_FILE, current_data)

        return jsonify(
            {"status": "saved", "count": len(current_data), "timestamp": entry["timestamp"]}
        )
    except Exception as e:
        return _internal_error_response("Error saving lesson learning", e)


@app.route("/retrieveLessonLearnings", methods=["POST"])
def retrieve_lesson_learnings():
    """
    Retrieve and synthesize lesson learnings based on a query.
    Payload: { query: string, start_date?: string, end_date?: string }
    Returns top 5 matches ranked by date, synthesized by LLM.
    """
    data = request.json
    query = data.get("query", "")
    start_date = data.get("start_date")
    end_date = data.get("end_date")

    if not query:
        return jsonify({"error": "Query is required"}), 400

    try:
        if not os.path.exists(LESSON_LEARNINGS_FILE):
            return jsonify({"message": "No lesson learnings saved yet.", "synthesis": ""})

        with open(LESSON_LEARNINGS_FILE, "r", encoding="utf-8") as f:
            lessons = json.load(f)

        if not lessons:
            return jsonify({"message": "No lesson learnings saved yet.", "synthesis": ""})

        # Filter by date range if provided
        if start_date:
            start_dt = datetime.datetime.fromisoformat(start_date.replace("Z", "+00:00"))
            lessons = [
                l
                for l in lessons
                if datetime.datetime.fromisoformat(l["timestamp"].replace("Z", "+00:00"))
                >= start_dt
            ]
        if end_date:
            end_dt = datetime.datetime.fromisoformat(end_date.replace("Z", "+00:00"))
            lessons = [
                l
                for l in lessons
                if datetime.datetime.fromisoformat(l["timestamp"].replace("Z", "+00:00")) <= end_dt
            ]

        if not lessons:
            return jsonify(
                {"message": "No lessons found in the specified date range.", "synthesis": ""}
            )

        # Sort by date descending
        lessons.sort(key=lambda x: x["timestamp"], reverse=True)

        # Build context for LLM to match and synthesize
        lessons_context = "\n\n---\n\n".join(
            [
                f"**Date:** {l['timestamp']}\n**Title:** {l['title']}\n**Summary:** {l['summary']}\n\n{l['content']}"
                for l in lessons[:20]  # Limit context to 20 most recent
            ]
        )

        synthesis_prompt = f"""You are an Italian language learning assistant. 
The user is asking about their past struggles and lesson learnings.

USER QUERY: "{query}"

Here are their saved lesson learnings (most recent first):

{lessons_context}

---

Based on the query, identify the TOP 5 most relevant lesson learnings. Then synthesize a helpful markdown response that:
1. Lists the specific areas they struggled with that match the query
2. Highlights the most recent challenges
3. Provides a brief summary of patterns you notice

Be concise but thorough. Return markdown."""

        response = _groq_chat(
            "lesson_learnings",
            model="llama-3.3-70b-versatile",
            messages=[
                {
                    "role": "system",
                    "content": "You are a helpful Italian language learning assistant that synthesizes lesson feedback.",
                },
                {"role": "user", "content": synthesis_prompt},
            ],
        )

        synthesis = response.choices[0].message.content

        return jsonify({"query": query, "lessons_searched": len(lessons), "synthesis": synthesis})

    except Exception as e:
        return _internal_error_response("Error retrieving lesson learnings", e)


# ============ LESSON DELIVERY ENDPOINTS ============


LESSON_ID_PATTERN = re.compile(r"^[a-zA-Z0-9_-]+$")
MIN_FREE_BYTES = 50 * 1024 * 1024  # 50MB free space threshold


def _validate_lesson_id(lesson_id):
    """Validate lesson_id to prevent path traversal. Returns error response or None."""
    if not lesson_id or not LESSON_ID_PATTERN.match(lesson_id):
        return jsonify({"error": "Invalid lesson ID"}), 400
    return None


@app.route("/lessons", methods=["GET"])
def list_lessons():
    """Return manifest of all lessons on the server."""
    lessons = []
    if not os.path.isdir(LESSONS_DIR):
        return jsonify(lessons)
    for name in sorted(os.listdir(LESSONS_DIR)):
        meta_path = os.path.join(LESSONS_DIR, name, "meta.json")
        if os.path.isfile(meta_path):
            try:
                with open(meta_path, "r", encoding="utf-8") as f:
                    lessons.append(json.load(f))
            except (json.JSONDecodeError, OSError) as e:
                logger.warning("Skipping corrupted lesson %s: %s", name, e)
    return jsonify(lessons)


@app.route("/lessons/<lesson_id>/audio", methods=["GET"])
def get_lesson_audio(lesson_id):
    """Stream audio MP3 for a lesson."""
    id_error = _validate_lesson_id(lesson_id)
    if id_error:
        return id_error

    audio_path = os.path.join(LESSONS_DIR, lesson_id, "audio.mp3")
    if not os.path.isfile(audio_path):
        return jsonify({"error": "Lesson audio not found"}), 404
    return send_file(audio_path, mimetype="audio/mpeg")


QUIZ_CACHE_FILENAME = "quiz.json"
QUIZ_PENDING_FILENAME = ".quiz.pending"
# A pending marker older than this (seconds) is treated as a dead worker and reclaimed.
QUIZ_PENDING_TTL_S = 300


def _quiz_cache_path(lesson_id: str) -> str:
    return os.path.join(LESSONS_DIR, lesson_id, QUIZ_CACHE_FILENAME)


def _quiz_pending_path(lesson_id: str) -> str:
    return os.path.join(LESSONS_DIR, lesson_id, QUIZ_PENDING_FILENAME)


def _quiz_cache_is_current(payload: dict) -> bool:
    return payload.get("schema_version") == lesson_quiz_generator.QUIZ_SCHEMA_VERSION


def _claim_quiz_job(lesson_id: str) -> bool:
    """Atomically claim the single generation slot for a lesson (cross-worker safe)."""
    pending = _quiz_pending_path(lesson_id)
    try:
        if os.path.exists(pending) and (
            time.time() - os.path.getmtime(pending) > QUIZ_PENDING_TTL_S
        ):
            os.remove(pending)
    except OSError:
        pass
    try:
        fd = os.open(pending, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.close(fd)
        return True
    except FileExistsError:
        return False


def _run_quiz_generation(lesson_id: str, tenses: list) -> None:
    """Background thread: generate the quiz from the lesson transcript and cache it."""
    try:
        meta_path = os.path.join(LESSONS_DIR, lesson_id, "meta.json")
        with open(meta_path, "r", encoding="utf-8") as f:
            meta = json.load(f)
        result = lesson_quiz_generator.generate_quiz(
            meta.get("title", lesson_id),
            meta.get("dialogue", []),
            tenses,
        )
        tmp = _quiz_cache_path(lesson_id) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False)
        os.replace(tmp, _quiz_cache_path(lesson_id))
    except Exception as e:
        # No fallback: leave no quiz.json so the next request retries cleanly.
        logger.error("Quiz generation failed for %s: %s", lesson_id, e, exc_info=True)
    finally:
        try:
            os.remove(_quiz_pending_path(lesson_id))
        except OSError:
            pass


@app.route("/lessons/<lesson_id>/quiz", methods=["POST"])
def lesson_quiz(lesson_id):
    """Lazily generate (once) and serve a lesson's transcript-anchored quiz.

    Returns 200 with the cached quiz when present, otherwise enqueues a single
    background generation job and returns 202 pending. Concurrent triggers
    (first audio play + Quiz-tab open) dedupe to one job via a pending marker.
    """
    id_error = _validate_lesson_id(lesson_id)
    if id_error:
        return id_error
    if not os.path.isdir(os.path.join(LESSONS_DIR, lesson_id)):
        return jsonify({"error": "Lesson not found"}), 404

    cache_path = _quiz_cache_path(lesson_id)
    if os.path.isfile(cache_path):
        with open(cache_path, "r", encoding="utf-8") as f:
            cached = json.load(f)
        if _quiz_cache_is_current(cached):
            return jsonify({"status": "ready", **cached}), 200
        try:
            os.remove(cache_path)
        except OSError:
            logger.warning("Could not remove stale quiz cache for %s", lesson_id)

    data = request.json or {}
    tenses = [t for t in (data.get("tenses") or []) if isinstance(t, str)]
    if _claim_quiz_job(lesson_id):
        threading.Thread(
            target=_run_quiz_generation, args=(lesson_id, tenses), daemon=True
        ).start()
    return jsonify({"status": "pending"}), 202


@app.route("/lessons", methods=["POST"])
def upload_lesson():
    """Upload a lesson (multipart: metadata JSON + audio file). Requires server passcode."""

    metadata_str = request.form.get("metadata")
    audio_file = request.files.get("audio")
    if not metadata_str or not audio_file:
        return jsonify({"error": "Both 'metadata' and 'audio' fields required"}), 400

    try:
        metadata = json.loads(metadata_str)
    except json.JSONDecodeError:
        return jsonify({"error": "Invalid JSON in metadata field"}), 400

    lesson_id = metadata.get("id")
    id_error = _validate_lesson_id(lesson_id)
    if id_error:
        return id_error

    # Check disk space before writing
    disk = shutil.disk_usage(LESSONS_DIR)
    if disk.free < MIN_FREE_BYTES:
        return jsonify({"error": "Insufficient disk space"}), 507

    lesson_dir = os.path.join(LESSONS_DIR, lesson_id)
    os.makedirs(lesson_dir, exist_ok=True)

    with open(os.path.join(lesson_dir, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(metadata, f, ensure_ascii=False, indent=2)

    audio_file.save(os.path.join(lesson_dir, "audio.mp3"))

    return jsonify({"status": "uploaded", "id": lesson_id})


@app.route("/lessons/<lesson_id>", methods=["DELETE"])
def delete_lesson(lesson_id):
    """Delete a lesson from the server. Requires server passcode."""

    id_error = _validate_lesson_id(lesson_id)
    if id_error:
        return id_error

    lesson_dir = os.path.join(LESSONS_DIR, lesson_id)
    if not os.path.isdir(lesson_dir):
        return jsonify({"error": "Lesson not found"}), 404

    try:
        shutil.rmtree(lesson_dir)
    except OSError as e:
        logger.error("Error deleting lesson %s: %s", lesson_id, e)
        return jsonify({"error": "Failed to delete lesson"}), 500

    return jsonify({"status": "deleted", "id": lesson_id})


def _run_audio_import(
    job_id: str,
    metadata: dict,
    audio_bytes: bytes | None,
    filename: str,
    mime_type: str,
    created_at: str,
):
    """Compatibility wrapper for the audio import background job."""
    server_import_jobs.run_audio_import(
        job_id=job_id,
        metadata=metadata,
        audio_bytes=audio_bytes,
        filename=filename,
        mime_type=mime_type,
        created_at=created_at,
        jobs_dir=JOBS_DIR,
        lessons_dir=LESSONS_DIR,
        generation_diagnostic=_generation_diagnostic,
        logger=logger,
        audio_importer_module=audio_importer,
    )


@app.route("/lessons/import-audio", methods=["POST"])
def start_audio_import():
    """Start an imported-audio lesson job. Requires server passcode."""

    try:
        metadata = audio_importer.normalize_import_metadata(request.form.get("metadata"))
    except audio_importer.AudioImportError as e:
        return jsonify({"error": str(e)}), 400

    audio_file = request.files.get("audio")
    if audio_file:
        audio_bytes = audio_file.read()
        filename = audio_file.filename or "audio.mp3"
        mime_type = audio_file.mimetype or ""
    elif metadata.get("source_url"):
        audio_bytes = None
        filename = "podcast.mp3"
        mime_type = "audio/mpeg"
    else:
        return jsonify({"error": "audio field or source_url is required"}), 400

    disk = shutil.disk_usage(LESSONS_DIR)
    if disk.free < MIN_FREE_BYTES:
        return jsonify({"error": "Insufficient disk space"}), 507

    job_id, created_at = server_import_jobs.create_import_job(JOBS_DIR, metadata)
    threading.Thread(
        target=_run_audio_import,
        args=(
            job_id,
            metadata,
            audio_bytes,
            filename,
            mime_type,
            created_at,
        ),
        daemon=True,
    ).start()
    return jsonify({"job_id": job_id}), 202


@app.route("/lessons/import-audio/<job_id>", methods=["GET"])
def check_audio_import(job_id):
    """Check status of an imported-audio lesson job."""
    try:
        status = server_import_jobs.read_import_status(JOBS_DIR, job_id)
        if status is None:
            return jsonify({"error": "Job not found"}), 404
        return jsonify(status)
    except (json.JSONDecodeError, OSError) as e:
        return _internal_error_response("Error reading audio import job", e)


# ============ LESSON GENERATION ENDPOINTS ============

VALID_VOICE_NAMES = set(lesson_generator.VOICES.keys())
JOB_RETENTION_DAYS = 7


def _cleanup_old_jobs():
    """Delete job files older than JOB_RETENTION_DAYS."""
    if not os.path.isdir(JOBS_DIR):
        return
    cutoff = (
        datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=JOB_RETENTION_DAYS)
    ).isoformat()
    for fname in os.listdir(JOBS_DIR):
        if not fname.endswith(".json"):
            continue
        fpath = os.path.join(JOBS_DIR, fname)
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                job = json.load(f)
            if job.get("created_at", "") < cutoff:
                os.remove(fpath)
        except (json.JSONDecodeError, OSError):
            continue


# Clean up old jobs on startup
_cleanup_old_jobs()


def _write_job(job_id: str, data: dict):
    server_import_jobs.write_job(JOBS_DIR, job_id, data)


def _lesson_job_payload(
    job_id: str,
    status: str,
    created_at: str,
    progress_message: str,
    topic: str,
    lesson_id: str | None = None,
    error: str | None = None,
    plida_scenario_seed: dict | None = None,
    diagnostic: dict | None = None,
) -> dict:
    return server_import_jobs.lesson_job_payload(
        job_id=job_id,
        status=status,
        created_at=created_at,
        progress_message=progress_message,
        topic=topic,
        lesson_id=lesson_id,
        error=error,
        plida_scenario_seed=plida_scenario_seed,
        diagnostic=diagnostic,
    )


def _run_generation(
    job_id: str,
    topic: str,
    description: str,
    level_instructions: str,
    voice_names: list,
    vocab_days: int,
    created_at: str,
    duration_minutes: int = 3,
    custom_content_mode: str = None,
    custom_content: str = "",
    plida_scenario_seed: dict | None = None,
    include_tags: list | None = None,
):
    """Background thread: run the full generation pipeline."""
    last_status = "pending"

    def update_status(status, message, lesson_id=None):
        nonlocal last_status
        last_status = status
        _write_job(
            job_id,
            _lesson_job_payload(
                job_id=job_id,
                status=status,
                created_at=created_at,
                progress_message=message,
                topic=topic,
                lesson_id=lesson_id,
                plida_scenario_seed=plida_scenario_seed,
            ),
        )

    try:
        lesson_generator.generate_lesson(
            topic=topic,
            description=description,
            level_instructions=level_instructions,
            voice_names=voice_names,
            saved_vocab_file=SAVED_VOCAB_FILE,
            vocab_days=vocab_days,
            lessons_dir=LESSONS_DIR,
            update_status=update_status,
            duration_minutes=duration_minutes,
            custom_content_mode=custom_content_mode,
            custom_content=custom_content,
            plida_scenario_seed=plida_scenario_seed,
            include_tags=include_tags,
        )
    except Exception as e:
        logger.error("Generation failed for job %s: %s", job_id, e, exc_info=True)
        _write_job(
            job_id,
            _lesson_job_payload(
                job_id=job_id,
                status="error",
                created_at=created_at,
                progress_message="Generation failed",
                topic=topic,
                error=LESSON_GENERATION_ERROR,
                plida_scenario_seed=plida_scenario_seed,
                diagnostic=_generation_diagnostic(last_status, e),
            ),
        )


@app.route("/lessons/plida-scenario-categories", methods=["GET"])
def list_plida_scenario_categories():
    """Return safe PLIDA parent categories for lesson generation dropdowns."""
    try:
        return jsonify({"categories": plida_scenarios.list_category_summaries()})
    except (OSError, json.JSONDecodeError, plida_scenarios.PlidaScenarioError) as e:
        return _internal_error_response("Error loading PLIDA scenario categories", e)


@app.route("/lessons/generate", methods=["POST"])
def start_generation():
    """Start a lesson generation job. Requires server passcode."""

    data = request.json or {}
    plida_category_id = data.get("plida_scenario_category_id")
    if plida_category_id is not None and not isinstance(plida_category_id, str):
        return jsonify({"error": "plida_scenario_category_id must be a string"}), 400
    plida_category_id = (plida_category_id or "").strip()

    topic = data.get("topic", "").strip()
    description = data.get("description", "").strip()
    plida_scenario_seed = None

    if plida_category_id:
        try:
            resolved = plida_scenarios.select_and_record_scenario(plida_category_id, DATA_DIR)
        except plida_scenarios.PlidaScenarioError as e:
            return jsonify({"error": str(e)}), 400
        topic = resolved["topic"]
        description = resolved["description"]
        plida_scenario_seed = resolved["plida_scenario_seed"]
    else:
        if not topic:
            return jsonify({"error": "Topic is required"}), 400
        if len(topic) > 200:
            return jsonify({"error": "Topic too long (max 200 chars)"}), 400
        if len(description) > 500:
            return jsonify({"error": "Description too long (max 500 chars)"}), 400

    level_instructions = data.get("level_instructions", "").strip()
    if len(level_instructions) > 1000:
        return jsonify({"error": "Level instructions too long (max 1000 chars)"}), 400
    if not level_instructions:
        level_instructions = (
            "B1 citizenship exam level. Use 2-4 natural syllabus targets per lesson: "
            "articles with indefinites/demonstratives, indefinite adjectives/pronouns, "
            "comparatives/superlatives, pronouns including ci/ne and che/cui/chi, "
            "governed prepositions, B1 adverbs/connectors, and natural idioms. "
            "Verb targets may include deeper imperfetto, passato prossimo details, futuro "
            "semplice/anterior, trapassato prossimo, condizionale, and congiuntivo."
        )

    voices = data.get("voices", [])
    if not isinstance(voices, list):
        return jsonify({"error": "voices must be a list"}), 400
    if len(voices) == 0:
        voices = lesson_generator.pick_random_voices()
    elif len(voices) != 2:
        return jsonify({"error": "Provide exactly 2 voices or none for random"}), 400
    else:
        for v in voices:
            if v not in VALID_VOICE_NAMES:
                return jsonify({"error": f"Unknown voice: {v}"}), 400

    vocab_days = data.get("vocab_days", 0)
    if not isinstance(vocab_days, int) or vocab_days < 0:
        vocab_days = 0

    duration_minutes = data.get("duration_minutes", 3)
    if not isinstance(duration_minutes, int) or duration_minutes < 1:
        duration_minutes = 3
    if duration_minutes > 10:
        return jsonify({"error": "Duration too long (max 10 minutes)"}), 400

    custom_content_mode = data.get("custom_content_mode")
    if custom_content_mode is not None:
        if custom_content_mode not in ("story", "words"):
            return jsonify({"error": "custom_content_mode must be 'story' or 'words'"}), 400

    custom_content = data.get("custom_content", "").strip()
    if custom_content and len(custom_content) > 5000:
        return jsonify({"error": "Custom content too long (max 5000 chars)"}), 400
    if custom_content_mode and not custom_content:
        return jsonify({"error": "Custom content required when mode is set"}), 400

    if custom_content_mode == "words":
        vocab_days = 0

    # Global include-tags filter for recent vocab (untagged ∪ active include-tag).
    # Normalized/validated like other SRS tag inputs; empty list = no tag filter.
    include_tags = srs_module.normalize_tags(data.get("include_tags"))

    job_id = str(uuid.uuid4())
    created_at = datetime.datetime.now(datetime.timezone.utc).isoformat()
    _write_job(
        job_id,
        _lesson_job_payload(
            job_id=job_id,
            status="pending",
            created_at=created_at,
            progress_message="Job queued...",
            topic=topic,
            plida_scenario_seed=plida_scenario_seed,
        ),
    )

    thread = threading.Thread(
        target=_run_generation,
        args=(
            job_id,
            topic,
            description,
            level_instructions,
            voices,
            vocab_days,
            created_at,
            duration_minutes,
            custom_content_mode,
            custom_content,
            plida_scenario_seed,
            include_tags,
        ),
        daemon=True,
    )
    thread.start()

    return jsonify({"job_id": job_id}), 202


@app.route("/lessons/generate/<job_id>", methods=["GET"])
def check_generation(job_id):
    """Check status of a generation job."""
    safe_id = re.sub(r"[^a-zA-Z0-9_-]", "", job_id)
    path = os.path.join(JOBS_DIR, f"{safe_id}.json")
    if not os.path.isfile(path):
        return jsonify({"error": "Job not found"}), 404

    try:
        with open(path, "r", encoding="utf-8") as f:
            job = json.load(f)
        return jsonify(job)
    except (json.JSONDecodeError, OSError) as e:
        return _internal_error_response("Error reading lesson generation job", e)


@app.route("/review/mistakes", methods=["POST"])
def record_mistake():
    """Append a wrong-answer record to mistakes.jsonl."""
    data = request.json or {}
    word = data.get("word", "").strip()
    if not word:
        return jsonify({"error": "word required"}), 400

    verb_form_hint = data.get("verb_form_hint") or None
    error_type = data.get("error_type")

    # Derive error_type from context if not provided
    if not error_type:
        if verb_form_hint:
            error_type = "conjugation"
        else:
            error_type = "word_order"

    valid_types = {"conjugation", "word_order", "preposition", "article_gender", "lexical"}
    if error_type not in valid_types:
        error_type = "word_order"

    record = {
        "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "word": word,
        "error_type": error_type,
        "my_answer": data.get("my_answer", ""),
        "correct_answer": data.get("correct_answer", ""),
    }
    if verb_form_hint:
        record["verb_form_hint"] = verb_form_hint
    if data.get("tense"):
        record["tense"] = data["tense"]
    if data.get("subject"):
        record["subject"] = data["subject"]

    with _mistakes_lock():
        with open(MISTAKES_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

    return jsonify({"status": "recorded"}), 201


@app.route("/review/ripcord", methods=["POST"])
def ripcord():
    """Reset a word's schedule for urgent re-review with an ease penalty.

    Intentionally does NOT increment review_count — ripcord is a manual reset,
    not a graded review. M4b biasing must account for this when filtering by
    review_count to avoid treating ripcorded words as never-seen.
    """
    data = request.json or {}
    canonical_key = (data.get("canonical_key") or "").strip()
    if not canonical_key:
        return jsonify({"error": "canonical_key required"}), 400

    with vocab_file_lock():
        store = vocab_store._read_srs_file(SRS_VOCAB_FILE)
        if canonical_key not in store:
            return jsonify({"error": "Word not found"}), 404

        entry = store[canonical_key]
        entry["ease_factor"] = max(
            round(entry.get("ease_factor", 2.5) * 0.8, 3), srs_module.MIN_EASE
        )
        entry["interval_days"] = 1.0
        entry["consecutive_correct"] = 0
        entry["next_review_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        store[canonical_key] = entry
        vocab_store._write_srs_file(SRS_VOCAB_FILE, store)

    return jsonify(
        {"status": "ripcord", "canonical_key": canonical_key, "ease_factor": entry["ease_factor"]}
    )


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port)
