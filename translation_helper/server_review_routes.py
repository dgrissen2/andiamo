"""Recognition SRS and review route registration."""

from __future__ import annotations

import datetime
import json
import os
import random
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import b1_classifier
import srs as srs_module
import vocab_store
from flask import jsonify, request


@dataclass(frozen=True)
class ReviewRouteDeps:
    saved_vocab_file: Callable[[], str]
    srs_vocab_file: Callable[[], str]
    vocab_lock_file: Callable[[], str]
    b1_sections: Callable[[], dict[int, str]]
    logger: Any
    internal_error_response: Callable[[str, Exception], Any]
    atomic_write_json: Callable[[str, Any], None]
    vocab_file_lock: Callable[[], Any]
    b1_payload: Callable[[dict | None], dict]
    analyze_text_with_llm: Callable[[str], dict]
    analysis_collection_text: Callable[[str, dict], str]
    classify_b1_with_llm: Callable[[dict], dict]
    maybe_enqueue_b1_second_pass: Callable[[dict], dict]
    load_prompt: Callable[[str], str]
    groq_chat: Callable[..., Any]
    sync_legacy_saved_vocab: Callable[[str, dict], Any]
    csv_arg: Callable[[str], list[str] | None]
    bounded_int_arg: Callable[[str, int, int, int], int]
    vocab_conflict_error: str


def register_review_routes(app: Any, deps: ReviewRouteDeps) -> None:
    """Register recognition SRS and review routes."""

    @app.route("/words", methods=["GET"])
    def get_words():
        """Retrieve all saved vocabulary words."""
        try:
            if os.path.exists(deps.saved_vocab_file()):
                with open(deps.saved_vocab_file(), "r", encoding="utf-8") as f:
                    data = json.load(f)
                return jsonify({"count": len(data), "words": data})
            return jsonify({"count": 0, "words": []})
        except Exception as e:
            return deps.internal_error_response("Error getting words", e)

    @app.route("/words/delete", methods=["POST"])
    def delete_words():
        """Delete words by their timestamps."""
        timestamps_to_delete = request.json.get("timestamps", [])
        if not timestamps_to_delete:
            return jsonify({"error": "No timestamps provided"}), 400

        try:
            with deps.vocab_file_lock():
                if not os.path.exists(deps.saved_vocab_file()):
                    return jsonify({"error": "No vocabulary file found"}), 404

                with open(deps.saved_vocab_file(), "r", encoding="utf-8") as f:
                    data = json.load(f)

                original_count = len(data)
                data = [
                    entry
                    for entry in data
                    if entry.get("timestamp") not in timestamps_to_delete
                ]
                deleted_count = original_count - len(data)

                deps.atomic_write_json(deps.saved_vocab_file(), data)

            return jsonify({"status": "deleted", "deleted_count": deleted_count})
        except Exception as e:
            return deps.internal_error_response("Error deleting words", e)

    @app.route("/recent", methods=["GET"])
    def get_recent_words():
        """Return recent saved words for GPT Actions and the capture sidebar."""
        limit = request.args.get("limit", 10, type=int)
        days_back = request.args.get("days", None, type=int)

        try:
            if not os.path.exists(deps.saved_vocab_file()):
                return jsonify({"count": 0, "words": [], "message": "No saved words yet."})

            with open(deps.saved_vocab_file(), "r", encoding="utf-8") as f:
                data = json.load(f)

            if days_back is not None:
                cutoff = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(
                    days=days_back
                )
                data = [
                    entry
                    for entry in data
                    if datetime.datetime.fromisoformat(
                        entry["timestamp"].replace("Z", "+00:00")
                    )
                    >= cutoff
                ]

            data.sort(key=lambda x: x["timestamp"], reverse=True)
            recent = data[:limit]
            srs_store = vocab_store._read_srs_file(deps.srs_vocab_file())

            result = []
            for entry in recent:
                word_data = entry.get("data", {})
                canonical_key = srs_module.normalize_key(
                    word_data.get("original_text", ""),
                    word_data.get("verb_analysis"),
                )
                srs_entry = srs_store.get(canonical_key, {}) if canonical_key else {}
                b1 = deps.b1_payload(srs_entry)
                verb_analysis = word_data.get("verb_analysis") or {}
                result.append(
                    {
                        "saved_at": entry["timestamp"],
                        "canonical_key": canonical_key,
                        "italian_text": word_data.get(
                            "original_text", word_data.get("translation", "")
                        ),
                        "translation": word_data.get("translation", ""),
                        "example": word_data.get("example_sentence", ""),
                        "tags": word_data.get("tags", []),
                        "user_note": word_data.get("user_note", ""),
                        "priority": b1.get("priority"),
                        "b1_metadata": b1,
                        "is_verb": verb_analysis.get("is_verb", False),
                        "infinitive": verb_analysis.get("infinitive"),
                        "auxiliary": verb_analysis.get("passato_prossimo_auxiliary"),
                    }
                )

            return jsonify({"count": len(result), "total_saved": len(data), "words": result})
        except Exception as e:
            return deps.internal_error_response("Error getting recent words", e)

    @app.route("/analyze", methods=["POST"])
    def analyze():
        data = request.json
        text = data.get("text", "")
        if not text:
            return jsonify({"error": "No text provided"}), 400

        try:
            result = deps.analyze_text_with_llm(text)
            collection_text = deps.analysis_collection_text(text, result)
            result["collection_text"] = collection_text
            if collection_text != text:
                result["selected_text"] = text
            fallback_b1_metadata = {
                "priority": "B1_NA",
                "b1_exam_priority": False,
                "b1_category": "uncategorized",
                "b1_subcategory": "",
                "b1_difficulty_tag": "B1_NA",
                "b1_exam_frequency": 0,
                "b1_priority_reason": "B1 preview classification was unavailable.",
                "b1_priority_confidence": 0.0,
                "b1_priority_source": "b1_preview:fallback",
                "b1_priority_reviewed_at": None,
            }
            try:
                canonical_key = srs_module.normalize_key(
                    collection_text, result.get("verb_analysis")
                )
                preview_entry = {
                    "canonical_key": canonical_key,
                    "original_text": collection_text,
                    "original_texts": [collection_text],
                    "selected_text": text,
                    "translation": result.get("translation", ""),
                    "example_sentence": result.get("example_sentence", ""),
                    "example_translation": result.get("example_translation", ""),
                    "verb_analysis": result.get("verb_analysis"),
                }
                try:
                    b1_metadata = deps.classify_b1_with_llm(preview_entry)
                except Exception as llm_error:
                    deps.logger.warning(
                        "B1 LLM preview classification failed for '%s': %s",
                        text,
                        llm_error,
                    )
                    b1_metadata = b1_classifier.classify_entry(preview_entry)
            except Exception as e:
                deps.logger.warning("B1 preview classification failed for '%s': %s", text, e)
                b1_metadata = fallback_b1_metadata
            result["priority"] = b1_metadata.get("priority") or "B1_NA"
            result["b1_metadata"] = b1_metadata

            try:
                vocab_store.track_word(
                    deps.srs_vocab_file(),
                    collection_text,
                    result,
                    lock_path=deps.vocab_lock_file(),
                )
            except Exception as e:
                deps.logger.warning("SRS track_word failed for '%s': %s", text, e)

            return jsonify(result)
        except Exception as e:
            return deps.internal_error_response("Error during analysis", e)

    @app.route("/save", methods=["POST"])
    def save():
        data = dict(request.json or {})
        if not data:
            return jsonify({"error": "No data to save"}), 400
        sync_mode = str(data.pop("sync_mode", "") or "").strip()
        srs_snapshot = data.pop("srs_snapshot", None)
        if sync_mode and sync_mode != "missing_only":
            return jsonify({"error": "sync_mode must be 'missing_only' when provided"}), 400
        if srs_snapshot is not None and sync_mode != "missing_only":
            return jsonify({"error": "srs_snapshot requires sync_mode='missing_only'"}), 400
        if sync_mode == "missing_only":
            if srs_snapshot is not None and not isinstance(srs_snapshot, dict):
                return jsonify({"error": "srs_snapshot must be an object"}), 400
            if isinstance(srs_snapshot, dict):
                srs_snapshot = vocab_store.sanitize_srs_snapshot(srs_snapshot)

        if not str(data.get("original_text", "")).strip():
            return jsonify({"error": "original_text is required"}), 400

        data["tags"] = srs_module.normalize_tags(data.get("tags"))
        if not data["tags"]:
            data.pop("tags", None)

        entry = {"timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(), "data": data}
        srs_entry = {}
        try:
            with deps.vocab_file_lock():
                current_data = []
                if os.path.exists(deps.saved_vocab_file()):
                    with open(deps.saved_vocab_file(), "r", encoding="utf-8") as f:
                        try:
                            current_data = json.load(f)
                        except json.JSONDecodeError:
                            current_data = []

                if sync_mode == "missing_only":
                    original_text = data.get("original_text", "")
                    canonical_key = srs_module.normalize_key(
                        original_text, data.get("verb_analysis")
                    )
                    if not canonical_key:
                        return jsonify(
                            {"error": "original_text is required and must normalize cleanly"}
                        ), 400
                    srs_entry = vocab_store.upsert_word(
                        deps.srs_vocab_file(),
                        original_text,
                        data,
                        already_locked=True,
                        srs_snapshot=srs_snapshot,
                        missing_only=True,
                    )
                    if not srs_entry:
                        return jsonify({"error": "missing_only save failed"}), 500
                    upsert_status = srs_entry.get("_upsert_status")
                    if upsert_status == "skipped":
                        b1 = deps.b1_payload(srs_entry)
                        return jsonify(
                            {
                                "status": "skipped",
                                "reason": "already_exists",
                                "canonical_key": canonical_key,
                                "srs": {
                                    "canonical_key": canonical_key,
                                    "lookup_count": srs_entry.get("lookup_count", 0),
                                    "next_review_at": srs_entry.get("next_review_at"),
                                    "priority": b1.get("priority"),
                                    "b1_metadata": b1,
                                },
                                "count": len(current_data),
                            }
                        )
                    if upsert_status != "created":
                        return jsonify(
                            {"error": "missing_only save returned unexpected status"}
                        ), 500
                else:
                    srs_entry = vocab_store.upsert_word(
                        deps.srs_vocab_file(),
                        data.get("original_text", ""),
                        data,
                        already_locked=True,
                    )

                current_data.append(entry)
                deps.atomic_write_json(deps.saved_vocab_file(), current_data)

            if srs_entry and sync_mode != "missing_only":
                srs_entry = deps.maybe_enqueue_b1_second_pass(srs_entry)

            srs_info = None
            if srs_entry:
                b1 = deps.b1_payload(srs_entry)
                srs_info = {
                    "canonical_key": srs_entry.get("canonical_key"),
                    "lookup_count": srs_entry.get("lookup_count"),
                    "next_review_at": srs_entry.get("next_review_at"),
                    "priority": b1.get("priority"),
                    "b1_metadata": b1,
                }

            return jsonify({"status": "saved", "count": len(current_data), "srs": srs_info})
        except Exception as e:
            return deps.internal_error_response("Error saving vocabulary", e)

    @app.route("/review/due", methods=["GET"])
    def get_due_reviews():
        """Get review words, optionally prioritizing selected tags."""
        try:
            limit = deps.bounded_int_arg("limit", 20, 1, 100)
            min_new = deps.bounded_int_arg("min_new", 0, 0, limit)
            raw_tags = request.args.get("force_new_tags", "")
            force_new_tags = [t.strip() for t in raw_tags.split(",") if t.strip()] or None
            b1_priorities = deps.csv_arg("b1_priorities")
            due = vocab_store.get_due_reviews(
                deps.srs_vocab_file(),
                limit=limit,
                force_new_tags=force_new_tags,
                b1_priorities=b1_priorities,
                min_new=min_new,
            )
            deps.logger.info(
                "review_due limit=%s min_new=%s force_tags=%s priorities=%s count=%s key_sample=%s",
                limit,
                min_new,
                force_new_tags or [],
                b1_priorities or [],
                len(due),
                [entry.get("canonical_key") for entry in due[:8]],
            )
            deps.logger.info(
                "review_due_keys limit=%s priorities=%s keys=%s",
                limit,
                b1_priorities or [],
                [entry.get("canonical_key") for entry in due],
            )
            return jsonify({"count": len(due), "words": due})
        except ValueError as e:
            deps.logger.warning(
                "review_due invalid_request priorities=%s error=%s",
                deps.csv_arg("b1_priorities") or [],
                e,
            )
            return jsonify({"error": str(e)}), 400
        except Exception as e:
            return deps.internal_error_response("Error getting due reviews", e)

    @app.route("/review/record", methods=["POST"])
    def record_review():
        """Record a review grade for a word."""
        data = request.json or {}
        canonical_key = data.get("canonical_key", "").strip()
        grade = data.get("grade", "").strip().lower()

        if not canonical_key:
            return jsonify({"error": "canonical_key is required"}), 400
        if grade not in srs_module.GRADE_MAP:
            return jsonify(
                {"error": f"Invalid grade. Must be one of: {', '.join(srs_module.GRADE_MAP)}"}
            ), 400

        try:
            entry = vocab_store.record_review(
                deps.srs_vocab_file(),
                canonical_key,
                grade,
                lock_path=deps.vocab_lock_file(),
            )
            if entry is None:
                deps.logger.warning(
                    "review_record key=%s grade=%s status=not_found", canonical_key, grade
                )
                return jsonify({"error": "Word not found in SRS store"}), 404
            deps.logger.info(
                "review_record key=%s grade=%s status=recorded review_count=%s next_review_at=%s",
                canonical_key,
                grade,
                entry.get("review_count"),
                entry.get("next_review_at"),
            )
            return jsonify({"status": "recorded", "entry": entry})
        except Exception as e:
            return deps.internal_error_response("Error recording review", e)

    @app.route("/review/card/<canonical_key>", methods=["GET"])
    def get_review_card(canonical_key):
        """Generate an enriched review card for a word via LLM."""
        canonical_key = canonical_key.strip()
        if not canonical_key:
            return jsonify({"error": "canonical_key is required"}), 400

        store = vocab_store._read_srs_file(deps.srs_vocab_file())
        entry = store.get(canonical_key)
        if entry is None:
            return jsonify({"error": "Word not found in SRS store"}), 404

        is_verb = bool(entry.get("verb_analysis") and entry["verb_analysis"].get("is_verb"))
        word_context = json.dumps(
            {
                "word": canonical_key,
                "translation": entry.get("translation", ""),
                "is_verb": is_verb,
                "infinitive": (entry.get("verb_analysis") or {}).get("infinitive"),
                "auxiliary": (entry.get("verb_analysis") or {}).get(
                    "passato_prossimo_auxiliary"
                ),
            }
        )

        try:
            prompt = deps.load_prompt("review_card_prompt.md")
            resp = deps.groq_chat(
                "review_card",
                model=os.environ.get(
                    "REVIEW_CARD_MODEL", "meta-llama/llama-4-scout-17b-16e-instruct"
                ),
                messages=[
                    {"role": "system", "content": prompt},
                    {"role": "user", "content": word_context},
                ],
                response_format={"type": "json_object"},
                temperature=0.7,
            )
            card = json.loads(resp.choices[0].message.content)
        except Exception as e:
            deps.logger.error("LLM error for review card %s: %s", canonical_key, e)
            card = {
                "sample_sentence": entry.get("example_sentence", ""),
                "sample_translation": entry.get("example_translation", ""),
                "tense_used": None,
                "irregular_past_participle": None,
            }

        return jsonify(
            {
                "canonical_key": canonical_key,
                "translation": entry.get("translation", ""),
                "is_verb": is_verb,
                "verb_analysis": entry.get("verb_analysis"),
                "lookup_count": entry.get("lookup_count", 0),
                "notes": entry.get("notes", []),
                "sample_sentence": card.get("sample_sentence", ""),
                "sample_translation": card.get("sample_translation", ""),
                "tense_used": card.get("tense_used"),
                "irregular_past_participle": card.get("irregular_past_participle"),
                "article": card.get("article"),
            }
        )

    @app.route("/vocab/<canonical_key>", methods=["PATCH"])
    def patch_vocab(canonical_key):
        """Patch translation and/or canonical_key for a vocab entry."""
        canonical_key = canonical_key.strip()
        if not canonical_key:
            return jsonify({"error": "canonical_key is required"}), 400

        data = request.json or {}
        updates = {}
        if data.get("translation", "").strip():
            updates["translation"] = data["translation"].strip()
        if data.get("new_canonical_key", "").strip():
            updates["new_canonical_key"] = data["new_canonical_key"].strip()
        if "user_note" in data:
            updates["user_note"] = str(data.get("user_note") or "").strip()

        if not updates:
            return jsonify({"error": "Provide translation, new_canonical_key, or user_note"}), 400

        try:
            entry, err = vocab_store.patch_vocab(
                deps.srs_vocab_file(),
                canonical_key,
                updates,
                lock_path=deps.vocab_lock_file(),
            )
            if err == "not_found":
                return jsonify({"error": "Word not found"}), 404
            if err == "conflict":
                return jsonify({"error": deps.vocab_conflict_error}), 409

            legacy_updates = deps.sync_legacy_saved_vocab(canonical_key, updates)
            return jsonify({"status": "updated", "entry": entry, "legacy_updates": legacy_updates})
        except Exception as e:
            return deps.internal_error_response("Error patching vocabulary", e)

    @app.route("/review/hint", methods=["POST"])
    def get_review_hint():
        """Generate a single contextual hint sentence for a word."""
        data = request.json
        if not data or not data.get("canonical_key"):
            return jsonify({"error": "canonical_key required"}), 400

        canonical_key = data["canonical_key"].strip()
        store = vocab_store._read_srs_file(deps.srs_vocab_file())
        entry = store.get(canonical_key)
        if entry is None:
            return jsonify({"error": "Word not found"}), 404

        is_verb = bool(entry.get("verb_analysis") and entry["verb_analysis"].get("is_verb"))

        default_tenses = [
            "passato prossimo",
            "imperfetto",
            "futuro semplice",
            "condizionale presente",
            "trapassato prossimo",
            "imperativo",
        ]
        known_tenses = default_tenses + [
            "congiuntivo presente",
            "congiuntivo imperfetto",
        ]
        tenses = data.get("tenses") or default_tenses
        tenses = [t for t in tenses if t in known_tenses] or default_tenses
        chosen_tense = random.choice(tenses)

        b1_context = ""
        b1_sections = deps.b1_sections()
        if b1_sections:
            sec6 = b1_sections.get(6, "")
            sec7 = b1_sections.get(7, "")
            if sec6 or sec7:
                b1_context = (
                    "\n\nDraw the sentence from one of these B1 exam scenario domains "
                    "(scenarios and speaking prompts below). The sentence should feel "
                    "realistic and exam-appropriate — not a textbook example.\n\n"
                    + sec6
                    + "\n\n"
                    + sec7
                )

        prompt = (
            "Generate ONE natural Italian sentence (A2-B1 level) using the word "
            "in an everyday context. The sentence should serve as a context clue "
            "to help a learner remember the word's meaning — do NOT include an "
            "English translation. Return ONLY valid JSON." + b1_context + "\n\n"
        )
        if is_verb:
            prompt += (
                f'Try to conjugate "{canonical_key}" in {chosen_tense}, varying the '
                "subject (io/tu/lui/lei/noi/loro). If the sentence naturally calls "
                "for a different tense, that is fine — but you MUST report the tense "
                "you actually used in `tense_used`, not the one that was requested. "
                "Do not echo a tense label that does not match the verb form.\n\n"
            )
        else:
            prompt += f'Use "{canonical_key}" naturally in the sentence.\n\n'

        prompt += (
            '{"sentence": "...", "tense_used": '
            '"<actual Italian tense name you used, e.g. presente, passato prossimo, '
            "imperfetto, futuro semplice, condizionale presente, imperativo, "
            'congiuntivo presente, etc.>" or null if not a verb}'
        )

        try:
            resp = deps.groq_chat(
                "review_hint",
                model=os.environ.get("REVIEW_HINT_MODEL", "llama-3.1-8b-instant"),
                messages=[
                    {"role": "system", "content": prompt},
                    {"role": "user", "content": canonical_key},
                ],
                response_format={"type": "json_object"},
                temperature=0.6,
            )
            result = json.loads(resp.choices[0].message.content)
        except Exception as e:
            deps.logger.error("LLM error for hint %s: %s", canonical_key, e)
            return jsonify(
                {
                    "sentence": entry.get("example_sentence", ""),
                    "tense": None,
                }
            )

        tense_value = None
        if is_verb:
            tense_value = result.get("tense_used") or result.get("tense") or chosen_tense

        return jsonify(
            {
                "sentence": result.get("sentence", ""),
                "tense": tense_value,
            }
        )

    @app.route("/srs/stats", methods=["GET"])
    def get_srs_stats():
        """Get spaced repetition statistics."""
        b1_priorities = deps.csv_arg("b1_priorities")
        try:
            stats = vocab_store.get_stats(
                deps.srs_vocab_file(), b1_priorities=b1_priorities
            )
            return jsonify(stats)
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
        except Exception as e:
            return deps.internal_error_response("Error getting SRS stats", e)

    @app.route("/srs/tags", methods=["GET"])
    def list_srs_tags():
        """List known SRS tags for typeahead suggestions."""
        try:
            tags = vocab_store.merge_tag_lists(
                vocab_store.list_tags(deps.srs_vocab_file()),
                vocab_store.list_legacy_tags(deps.saved_vocab_file()),
            )
            return jsonify({"count": len(tags), "tags": tags})
        except Exception as e:
            return deps.internal_error_response("Error listing SRS tags", e)

    @app.route("/srs/words", methods=["GET"])
    def list_srs_words():
        """List SRS words filtered by category: new, due, or all."""
        category = request.args.get("category", "all")
        if category not in ("new", "due", "all"):
            return jsonify({"error": "category must be 'new', 'due', or 'all'"}), 400
        b1_priorities = deps.csv_arg("b1_priorities")
        try:
            words = vocab_store.list_words(
                deps.srs_vocab_file(), category, b1_priorities=b1_priorities
            )
            return jsonify({"words": words, "count": len(words)})
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
        except Exception as e:
            return deps.internal_error_response("Error listing SRS words", e)
