"""
MCP tools for the Italian learning API.

Defines MCP tools that call the same Python functions as the Flask endpoints,
avoiding HTTP round-trips. The tools are mounted alongside Flask in asgi_app.py.
"""

import datetime
import json
import logging
import os

import srs as srs_module
import vocab_store
from mcp.server.fastmcp import FastMCP
from mcp.server.streamable_http import TransportSecuritySettings

logger = logging.getLogger(__name__)

DATA_DIR = os.environ.get("DATA_DIR", ".")
SAVED_VOCAB_FILE = os.path.join(DATA_DIR, "saved_vocab.json")
SRS_VOCAB_FILE = os.path.join(DATA_DIR, "srs_vocab.json")
VOCAB_LOCK_FILE = os.path.join(DATA_DIR, ".vocab.lock")

FLY_HOST = os.environ.get("FLY_APP_NAME", "")
_allowed_hosts = ["127.0.0.1:*", "localhost:*", "[::1]:*"]
if FLY_HOST:
    _allowed_hosts.append(f"{FLY_HOST}.example.invalid")

mcp = FastMCP(
    "Italian Learning",
    stateless_http=True,
    json_response=True,
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=_allowed_hosts,
    ),
)


# ============ SRS REVIEW TOOLS ============


@mcp.tool()
def get_due_reviews(limit: int = 20) -> dict:
    """
    Get vocabulary words due for spaced repetition review.

    Returns words that are due or overdue, sorted by urgency (most overdue
    first). Use this to quiz the user on words they need to practice.

    Each word includes:
    - canonical_key: the word to quiz (infinitive for verbs)
    - original_texts: all surface forms the user has looked up
    - translation, example_sentence, verb_analysis
    - lookup_count: how many times the user looked it up (3+ = struggling)
    - ease_factor: SM-2 difficulty (< 1.8 = hard word)
    - interval_days: current review spacing
    """
    capped = min(max(1, limit), 100)
    due = vocab_store.get_due_reviews(SRS_VOCAB_FILE, limit=capped)
    return {"count": len(due), "words": due}


@mcp.tool()
def record_review(canonical_key: str, grade: str) -> dict:
    """
    Record the result of a vocabulary review.

    After quizzing the user on a word, record how well they recalled it.
    This updates the spaced repetition schedule.

    Args:
        canonical_key: The exact canonical_key from get_due_reviews.
        grade: One of:
            - "again" — completely forgot (resets interval to 1 day)
            - "hard"  — barely remembered (short interval increase)
            - "good"  — remembered with effort (normal progression)
            - "easy"  — instant recall (large interval increase)
    """
    canonical_key = canonical_key.strip()
    grade = grade.strip().lower()

    if not canonical_key:
        return {"error": "canonical_key is required"}
    if grade not in srs_module.GRADE_MAP:
        return {"error": f"Invalid grade. Must be one of: {', '.join(srs_module.GRADE_MAP)}"}

    entry = vocab_store.record_review(
        SRS_VOCAB_FILE,
        canonical_key,
        grade,
        lock_path=VOCAB_LOCK_FILE,
    )
    if entry is None:
        return {"error": "Word not found in SRS store"}
    return {"status": "recorded", "entry": entry}


@mcp.tool()
def get_srs_stats() -> dict:
    """
    Get spaced repetition statistics.

    Returns:
    - total_words: total words in the SRS system
    - due_now: words currently due for review
    - never_reviewed: words saved but never reviewed

    Call this at the start of conversations to proactively mention
    due words: "You have 12 words due for review."
    """
    return vocab_store.get_stats(SRS_VOCAB_FILE)


# ============ VOCABULARY TOOLS ============


@mcp.tool()
def get_recent_words(limit: int = 20, days: int | None = None) -> dict:
    """
    Get recently saved Italian vocabulary words.

    Returns the most recently saved words with translations and verb info.
    Use this to review what the user has been studying recently.
    """
    if not os.path.exists(SAVED_VOCAB_FILE):
        return {"count": 0, "words": [], "message": "No saved words yet."}

    with open(SAVED_VOCAB_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)

    if days is not None:
        cutoff = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days)
        data = [
            e
            for e in data
            if datetime.datetime.fromisoformat(e["timestamp"].replace("Z", "+00:00")) >= cutoff
        ]

    data.sort(key=lambda x: x["timestamp"], reverse=True)
    recent = data[:limit]

    result = []
    for entry in recent:
        word_data = entry.get("data", {})
        va = word_data.get("verb_analysis")
        result.append(
            {
                "saved_at": entry["timestamp"],
                "italian_text": word_data.get("original_text", ""),
                "translation": word_data.get("translation", ""),
                "example": word_data.get("example_sentence", ""),
                "tags": word_data.get("tags", []),
                "user_note": word_data.get("user_note", ""),
                "is_verb": va.get("is_verb", False) if va else False,
                "infinitive": va.get("infinitive") if va else None,
                "auxiliary": va.get("passato_prossimo_auxiliary") if va else None,
            }
        )

    return {"count": len(result), "total_saved": len(data), "words": result}


@mcp.tool()
def get_srs_tags() -> dict:
    """List known vocabulary tags for capture-time typeahead suggestions."""
    tags = vocab_store.merge_tag_lists(
        vocab_store.list_tags(SRS_VOCAB_FILE),
        vocab_store.list_legacy_tags(SAVED_VOCAB_FILE),
    )
    return {"count": len(tags), "tags": tags}


# ============ LESSON LEARNINGS TOOLS ============


@mcp.tool()
def save_lesson_learnings(title: str, summary: str, content: str) -> dict:
    """
    Save lesson learning notes from a quiz or study session.

    Store structured notes about what the user learned or struggled with.
    Content should be markdown formatted.
    """
    import fcntl
    from contextlib import contextmanager

    learnings_file = os.path.join(DATA_DIR, "lesson_learnings.json")

    @contextmanager
    def _lock():
        fd = open(VOCAB_LOCK_FILE, "w")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            fd.close()

    entry = {
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "title": title,
        "summary": summary,
        "content": content,
    }

    with _lock():
        current_data = []
        if os.path.exists(learnings_file):
            with open(learnings_file, "r", encoding="utf-8") as f:
                try:
                    current_data = json.load(f)
                except json.JSONDecodeError:
                    current_data = []
        current_data.append(entry)
        tmp = learnings_file + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(current_data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, learnings_file)

    return {
        "status": "saved",
        "count": len(current_data),
        "timestamp": entry["timestamp"],
    }


@mcp.tool()
def list_lessons() -> list[dict]:
    """
    List all generated Italian lessons on the server.

    Returns metadata for each lesson including id, title, captions, etc.
    """
    lessons_dir = os.path.join(DATA_DIR, "lessons")
    lessons = []
    if not os.path.isdir(lessons_dir):
        return lessons
    for name in sorted(os.listdir(lessons_dir)):
        meta_path = os.path.join(lessons_dir, name, "meta.json")
        if os.path.isfile(meta_path):
            try:
                with open(meta_path, "r", encoding="utf-8") as f:
                    lessons.append(json.load(f))
            except (json.JSONDecodeError, OSError):
                continue
    return lessons
