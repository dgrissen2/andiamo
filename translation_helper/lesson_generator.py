"""
Server-side lesson generation pipeline.

Three stages:
1. Content generation (OpenAI Responses API with structured JSON output)
2. Audio generation (ElevenLabs text-to-dialogue API)
3. SRT subtitle generation (from ElevenLabs voice_segments)

See docs/adr/001-lesson-generation-pipeline.md for architecture decisions.
"""

import base64
import datetime
import json
import logging
import os
import random
import re
import uuid

import llm_usage
import requests
from lesson_publisher import finalize_lesson
from lesson_audio_sync import (
    build_srt_from_cues,
    build_tts_inputs,
    normalize_dialogue,
    probe_audio_duration_ms,
    validate_voice_segments,
)
from openai import OpenAI

logger = logging.getLogger(__name__)

LESSON_OUTPUT_TOOL = {
    "type": "function",
    "name": "emit_lesson",
    "description": "Emit the final Italian lesson content as structured JSON.",
    "strict": True,
    "parameters": {
        "type": "object",
        "properties": {
            "dialogue": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "speaker": {"type": "string"},
                        "text": {"type": "string"},
                    },
                    "required": ["speaker", "text"],
                    "additionalProperties": False,
                },
            },
            "exercises": {"type": "string"},
            "answers": {"type": "string"},
        },
        "required": ["dialogue", "exercises", "answers"],
        "additionalProperties": False,
    },
}

CURRENT_TOPIC_PATTERNS = (
    re.compile(r"\b(today|latest|recent|current|news|headlines?|breaking)\b", re.I),
    re.compile(r"\b(elections?|laws?|public figures?|sports?|technology releases?)\b", re.I),
    re.compile(
        r"\b(january|february|march|april|may|june|july|august|september|"
        r"october|november|december)\s+\d{1,2},?\s+20\d{2}\b",
        re.I,
    ),
    re.compile(r"\b20\d{2}-\d{2}-\d{2}\b"),
)

VOICES = {
    "Genevra": {"voice_id": "QITiGyM4owEZrBEf0QV8", "gender": "F"},
    "Giusy": {"voice_id": "8KInRSd4DtD5L5gK7itu", "gender": "F"},
    "Carla": {"voice_id": "litDcG1avVppv4R90BLu", "gender": "F"},
    "Nora": {"voice_id": "zFA34HbdHBvF8WhlSusK", "gender": "F"},
    "Alessandra": {"voice_id": "Ap2b3ZnSIW7h0QbBbxCq", "gender": "F"},
    "Danilo": {"voice_id": "4YsN90HrCPrOCmBglwMA", "gender": "M"},
    "Matteo": {"voice_id": "MTgv1KRJpUnc34UMGTHK", "gender": "M"},
    "Alessandro": {"voice_id": "5wE9Co8DESyhUw0GgAHG", "gender": "M"},
    "Thomas": {"voice_id": "CITWdMEsnRduEUkNWXQv", "gender": "M"},
}


def pick_random_voices() -> list[str]:
    """Pick one random male and one random female voice."""
    males = [n for n, v in VOICES.items() if v["gender"] == "M"]
    females = [n for n, v in VOICES.items() if v["gender"] == "F"]
    return [random.choice(females), random.choice(males)]


PROMPTS_DIR = os.path.join(os.path.dirname(__file__), "prompts")


def _load_prompt(filename: str) -> str:
    path = os.path.join(PROMPTS_DIR, filename)
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def _needs_web_search(*texts: str | None) -> bool:
    haystack = "\n".join(text for text in texts if text)
    return any(pattern.search(haystack) for pattern in CURRENT_TOPIC_PATTERNS)


def _response_output_items(response) -> list:
    return list(getattr(response, "output", None) or [])


def _response_used_web_search(response) -> bool:
    return any(
        _output_item_value(item, "type") == "web_search_call"
        for item in _response_output_items(response)
    )


def _output_item_value(item, key: str):
    if isinstance(item, dict):
        return item.get(key)
    return getattr(item, key, None)


def _extract_lesson_content(response) -> dict:
    raw_text = getattr(response, "output_text", "") or ""
    if raw_text.strip():
        try:
            return json.loads(raw_text)
        except json.JSONDecodeError:
            pass

    for item in _response_output_items(response):
        if (
            _output_item_value(item, "type") == "function_call"
            and _output_item_value(item, "name") == "emit_lesson"
        ):
            arguments = _output_item_value(item, "arguments")
            if not isinstance(arguments, str):
                raise ValueError("Lesson output function call missing JSON arguments")
            return json.loads(arguments)

    raise ValueError("Failed to parse lesson content from GPT. Please try again.")


def _passes_include_tags(tags: list[str] | None, include_tags: list[str] | None) -> bool:
    """Keep a vocab entry under the global include-tags filter.

    An entry passes when no tag filter is active, the entry is untagged, or the
    entry carries at least one active include-tag (case-insensitive). Untagged
    words are always included; tagged words are included only on intersection.
    """
    if not include_tags:
        return True
    entry_tags = {str(t).strip().lower() for t in (tags or []) if str(t).strip()}
    if not entry_tags:
        return True
    active = {str(t).strip().lower() for t in include_tags if str(t).strip()}
    return bool(entry_tags & active)


def _load_saved_vocab(
    saved_vocab_file: str,
    vocab_days: int,
    include_tags: list[str] | None = None,
) -> list[dict]:
    """Load saved vocabulary filtered by recency and the global include-tags."""
    if vocab_days <= 0 or not os.path.exists(saved_vocab_file):
        return []

    with open(saved_vocab_file, "r", encoding="utf-8") as f:
        try:
            data = json.load(f)
        except json.JSONDecodeError:
            return []

    cutoff = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=vocab_days)
    filtered = []
    for entry in data:
        try:
            ts = datetime.datetime.fromisoformat(entry["timestamp"].replace("Z", "+00:00"))
            if ts >= cutoff and _passes_include_tags(
                entry.get("data", {}).get("tags"), include_tags
            ):
                filtered.append(entry)
        except (KeyError, ValueError):
            continue

    return filtered


def _format_vocab_words(vocab_entries: list[dict]) -> str:
    """Format vocab entries grouped by age bucket for the prompt."""
    if not vocab_entries:
        return ""

    now = datetime.datetime.now(datetime.timezone.utc)
    buckets = {"1-day": [], "7-day": [], "30-day": [], "60-day": []}

    for entry in vocab_entries:
        word_data = entry.get("data", {})
        italian = word_data.get("original_text", "")
        translation = word_data.get("translation", "")
        if not italian:
            continue

        # Sanitize translation to prevent prompt injection via LLM output
        safe_trans = (translation or "").replace("\n", " ").replace("#", "")[:100]
        line = f"- {italian} ({safe_trans})" if safe_trans else f"- {italian}"

        try:
            ts = datetime.datetime.fromisoformat(entry["timestamp"].replace("Z", "+00:00"))
            age_days = (now - ts).days
        except (KeyError, ValueError):
            age_days = 999

        if age_days <= 1:
            buckets["1-day"].append(line)
        elif age_days <= 7:
            buckets["7-day"].append(line)
        elif age_days <= 30:
            buckets["30-day"].append(line)
        else:
            buckets["60-day"].append(line)

    bucket_hints = {
        "1-day": "use PROMINENTLY",
        "7-day": "weave into dialogue AND exercises",
        "30-day": "use naturally in dialogue",
        "60-day": "use as distractors in multiple-choice",
    }
    sections = []
    for label, words in buckets.items():
        if words:
            hint = bucket_hints.get(label, "")
            sections.append(f"### {label} words ({hint}):\n" + "\n".join(words[:20]))

    if not sections:
        return ""

    return (
        "## VOCABULARY WORDS TO USE\n\n"
        "You MUST incorporate these words into the dialogue AND exercises. "
        "Every word should appear at least once. "
        "Use 1-day and 7-day words in fill-in-the-blank and sentence reordering exercises.\n\n"
        + "\n\n".join(sections)
    )


def _load_srs_vocab_for_lessons(
    srs_path: str,
    max_words: int = 30,
    include_tags: list[str] | None = None,
    vocab_days: int = 0,
) -> str:
    """
    Load vocabulary from SRS store, categorized by learning status.

    Categories:
    - Looked up often: lookup_count decayed by recency remains >= 3
    - New: review_count == 0
    - Due for review: next_review_at <= now
    - Recently added: first_seen_at falls inside vocab_days
    """
    if not os.path.exists(srs_path):
        return ""

    try:
        with open(srs_path, "r", encoding="utf-8") as f:
            store = json.load(f)
    except (json.JSONDecodeError, OSError):
        return ""

    if not isinstance(store, dict) or not store:
        return ""

    now = datetime.datetime.now(datetime.timezone.utc)

    looked_up_often, new_words, due, recently_added = [], [], [], []

    for entry in store.values():
        if not _passes_include_tags(entry.get("tags"), include_tags):
            continue
        key = entry.get("canonical_key", "")
        if not key:
            continue
        # Sanitize translation to prevent prompt injection via LLM output
        translation = (entry.get("translation", "") or "").replace("\n", " ").replace("#", "")[:100]
        line = f"- {key} ({translation})" if translation else f"- {key}"

        review_count = entry.get("review_count", 0)
        next_review = _parse_iso_datetime(entry.get("next_review_at"))
        decayed_lookup_count = _decayed_lookup_count(entry, now)

        # Classification precedence: each word appears in exactly one category.
        # Looked-up-often > New > Due > Recently-added (first match wins).
        if decayed_lookup_count >= 3:
            looked_up_often.append(line)
        elif review_count == 0:
            new_words.append(line)
        elif next_review and next_review <= now:
            due.append(line)
        elif _first_seen_within_days(entry, now, vocab_days):
            recently_added.append(line)

    sections = []
    if looked_up_often:
        sections.append(
            "### LOOKED UP OFTEN words (MUST appear in exercises):\n"
            + "\n".join(looked_up_often[:max_words])
        )
    if new_words:
        sections.append(
            "### NEW words (introduce naturally in dialogue):\n" + "\n".join(new_words[:10])
        )
    if due:
        sections.append("### DUE FOR REVIEW (reinforce in context):\n" + "\n".join(due[:10]))
    if recently_added:
        sections.append(
            "### RECENTLY ADDED words (use naturally in dialogue):\n"
            + "\n".join(recently_added[:10])
        )

    if not sections:
        return ""

    return (
        "## VOCABULARY WORDS TO USE\n\n"
        "You MUST incorporate these words into the dialogue AND exercises. "
        "Every looked-up-often word should appear at least once in exercises. "
        "New, due, and recently added words should appear in the dialogue.\n\n"
        + "\n\n".join(sections)
    )


def _slugify(text: str) -> str:
    """Convert text to ASCII-only URL-friendly slug."""
    text = text.lower().strip()
    text = re.sub(r"[^a-z0-9\s-]", "", text)
    text = re.sub(r"[-\s]+", "-", text)
    return text[:50].rstrip("-") or "lesson"


def _duration_instructions(duration_minutes: int) -> str:
    """Build dialogue length instruction from duration in minutes."""
    lines = duration_minutes * 15
    low = lines - 3
    high = lines + 3
    return (
        f"The dialogue should have approximately {low}-{high} lines "
        f"(~{duration_minutes} minute{'s' if duration_minutes != 1 else ''} "
        f"when spoken)"
    )


def _build_custom_content_section(
    mode: str | None,
    content: str,
) -> str:
    """Build the custom content section for the user prompt."""
    if mode == "story" and content:
        return (
            "## SOURCE STORY / GUIDE\n\n"
            "Base the dialogue on the themes, vocabulary, and situations "
            "in this text:\n\n"
            f"{content}\n"
        )
    if mode == "words" and content:
        word_lines = [f"- {w.strip()}" for w in content.split("\n") if w.strip()]
        return (
            "## CUSTOM WORD LIST\n\n"
            "Generate the dialogue using as many of these words as "
            "naturally possible:\n\n" + "\n".join(word_lines) + "\n"
        )
    return ""


CONTENT_MAX_ATTEMPTS = 3
LOOKUP_DECAY_DAYS = 7


def _parse_iso_datetime(value: str | None) -> datetime.datetime | None:
    """Parse an ISO timestamp into an aware UTC datetime, or return None."""
    if not value or not isinstance(value, str):
        return None
    try:
        parsed = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.timezone.utc)
    return parsed.astimezone(datetime.timezone.utc)


def _decayed_lookup_count(entry: dict, now: datetime.datetime) -> int:
    """Decay lookup_count by one every LOOKUP_DECAY_DAYS since last lookup."""
    try:
        lookup_count = int(entry.get("lookup_count", 0) or 0)
    except (TypeError, ValueError):
        lookup_count = 0
    if lookup_count <= 0:
        return 0

    last_lookup_at = _parse_iso_datetime(entry.get("last_lookup_at"))
    if last_lookup_at is None:
        return lookup_count

    days_since_lookup = max(0, (now - last_lookup_at).days)
    decay = days_since_lookup // LOOKUP_DECAY_DAYS
    return max(0, lookup_count - decay)


def _first_seen_within_days(entry: dict, now: datetime.datetime, vocab_days: int) -> bool:
    """Return whether an SRS entry was first added within the selected time bucket."""
    if vocab_days <= 0:
        return False
    first_seen_at = _parse_iso_datetime(entry.get("first_seen_at"))
    if first_seen_at is None:
        return False
    cutoff = now - datetime.timedelta(days=vocab_days)
    return first_seen_at >= cutoff


def _validate_lesson_content(content: dict) -> None:
    """Ensure GPT returned all required lesson fields, else raise ValueError."""
    for field in ("dialogue", "exercises", "answers"):
        if field not in content:
            raise ValueError(f"GPT response missing '{field}' field")


def _request_lesson_content(
    client: OpenAI,
    system_prompt: str,
    user_prompt: str,
    use_web_search: bool,
    topic: str,
) -> dict:
    """Call the OpenAI Responses API once and parse the lesson JSON."""
    if use_web_search:
        response = llm_usage.logged_responses(
            client,
            feature="lesson_generation",
            provider="openai",
            model="gpt-4o",
            instructions=(
                f"{system_prompt}\n\n"
                "For current factual details, use the web_search tool when needed. "
                "When the lesson is complete, call emit_lesson with the final lesson JSON."
            ),
            input=user_prompt,
            tools=[{"type": "web_search"}, LESSON_OUTPUT_TOOL],
            tool_choice="auto",
        )
        logger.info(
            "OpenAI response for topic %s used web_search=%s",
            topic,
            _response_used_web_search(response),
        )
    else:
        response = llm_usage.logged_responses(
            client,
            feature="lesson_generation",
            provider="openai",
            model="gpt-4o",
            instructions=system_prompt,
            input=user_prompt,
            text={"format": {"type": "json_object"}},
        )
    return _extract_lesson_content(response)


def generate_content(
    topic: str,
    description: str,
    level_instructions: str,
    speaker_names: list[str],
    saved_vocab_file: str,
    vocab_days: int,
    duration_minutes: int = 3,
    custom_content_mode: str | None = None,
    custom_content: str = "",
    include_tags: list[str] | None = None,
) -> dict:
    """
    Stage 1: Generate lesson content using OpenAI Responses API.

    Returns parsed JSON with dialogue, exercises, and answers.
    """
    system_prompt = _load_prompt("system_prompt.md")
    user_template = _load_prompt("user_prompt.md")

    system_prompt = system_prompt.replace("{level_instructions}", level_instructions)
    system_prompt = system_prompt.replace(
        "{duration_instructions}", _duration_instructions(duration_minutes)
    )

    # Try SRS-informed vocab first, fall back to legacy age-bucket format
    srs_path = os.path.join(os.path.dirname(saved_vocab_file), "srs_vocab.json")
    vocab_section = ""
    if os.path.exists(srs_path) and vocab_days > 0:
        vocab_section = _load_srs_vocab_for_lessons(
            srs_path,
            include_tags=include_tags,
            vocab_days=vocab_days,
        )
    if not vocab_section:
        vocab_entries = _load_saved_vocab(saved_vocab_file, vocab_days, include_tags=include_tags)
        vocab_section = _format_vocab_words(vocab_entries)
    custom_section = _build_custom_content_section(custom_content_mode, custom_content)

    speaker_str = " and ".join(speaker_names)
    desc_line = f"\n{description}" if description else ""

    user_prompt = user_template.replace("{topic}", topic)
    user_prompt = user_prompt.replace("{description}", desc_line)
    user_prompt = user_prompt.replace("{speaker_names}", speaker_str)
    user_prompt = user_prompt.replace("{vocab_section}", vocab_section)
    user_prompt = user_prompt.replace("{custom_content_section}", custom_section)

    client = OpenAI()
    use_web_search = _needs_web_search(topic, description, custom_content)

    logger.info("Calling OpenAI Responses API for topic: %s (web_search=%s)", topic, use_web_search)

    # GPT-4o intermittently returns content missing a required field (e.g. 'answers'),
    # which previously killed the whole job on the first bad response. Retry a few times
    # before giving up so a single malformed completion no longer fails generation.
    last_error: ValueError | None = None
    for attempt in range(1, CONTENT_MAX_ATTEMPTS + 1):
        try:
            content = _request_lesson_content(
                client, system_prompt, user_prompt, use_web_search, topic
            )
            _validate_lesson_content(content)
        except (json.JSONDecodeError, ValueError) as error:
            last_error = error
            logger.warning(
                "Lesson content attempt %d/%d failed for topic %s: %s",
                attempt,
                CONTENT_MAX_ATTEMPTS,
                topic,
                error,
            )
            continue

        logger.info("Content generated: %d dialogue lines", len(content["dialogue"]))
        return content

    raise ValueError(
        f"Failed to generate valid lesson content after {CONTENT_MAX_ATTEMPTS} attempts: "
        f"{last_error}"
    )


def generate_audio(
    dialogue: list[dict],
    voice_names: list[str],
) -> tuple[bytes, list[dict], dict]:
    """
    Stage 2: Generate audio using ElevenLabs text-to-dialogue API.

    Returns (audio_bytes, voice_segments, tts_request_manifest).
    """
    api_key = os.environ.get("ELEVENLABS_API_KEY")
    if not api_key:
        raise ValueError("ELEVENLABS_API_KEY not configured")

    name_to_voice_id = {}
    for name in voice_names:
        if name not in VOICES:
            raise ValueError(f"Unknown voice: {name}")
        name_to_voice_id[name] = VOICES[name]["voice_id"]

    inputs, request_manifest = build_tts_inputs(dialogue, name_to_voice_id)

    payload = {
        "inputs": inputs,
        "model_id": "eleven_v3",
        "language_code": "it",
    }

    logger.info("Calling ElevenLabs text-to-dialogue API with %d inputs", len(inputs))
    resp = requests.post(
        "https://api.elevenlabs.io/v1/text-to-dialogue/with-timestamps",
        headers={
            "xi-api-key": api_key,
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=120,
    )
    if not resp.ok:
        try:
            err_detail = resp.json().get("detail", resp.text[:200])
        except (json.JSONDecodeError, ValueError):
            err_detail = resp.text[:200]
        raise ValueError(f"ElevenLabs API error ({resp.status_code}): {err_detail}")

    result = resp.json()
    audio_base64 = result.get("audio_base64", "")
    voice_segments = result.get("voice_segments", [])

    if not audio_base64:
        raise ValueError("ElevenLabs returned empty audio")

    # Fix voice_segments timing using character-level alignment data,
    # which is more reliable than the segment-level timestamps.
    alignment = result.get("alignment", {})
    char_starts = alignment.get("character_start_times_seconds", [])
    char_ends = alignment.get("character_end_times_seconds", [])
    if char_starts and char_ends:
        for seg in voice_segments:
            cs = seg.get("character_start_index", 0)
            ce = seg.get("character_end_index", len(char_starts))
            if (
                isinstance(cs, int)
                and not isinstance(cs, bool)
                and isinstance(ce, int)
                and not isinstance(ce, bool)
                and 0 <= cs < len(char_starts)
                and 0 < ce <= len(char_ends)
                and ce > cs
            ):
                aligned_start = char_starts[cs]
                aligned_end = char_ends[ce - 1]
                if aligned_end > aligned_start:
                    seg["start_time_seconds"] = aligned_start
                    seg["end_time_seconds"] = aligned_end

    audio_bytes = base64.b64decode(audio_base64)

    max_audio_size = 50 * 1024 * 1024  # 50MB
    if len(audio_bytes) > max_audio_size:
        raise ValueError("Audio file too large (>50MB)")
    logger.info(
        "Audio generated: %d bytes, %d segments",
        len(audio_bytes),
        len(voice_segments),
    )

    request_manifest.update(
        {
            "model_id": payload["model_id"],
            "language_code": payload["language_code"],
            "input_count": len(inputs),
        }
    )
    return audio_bytes, voice_segments, request_manifest


def build_srt(
    dialogue: list[dict],
    voice_segments: list[dict],
) -> str:
    """
    Stage 3: Build SRT subtitles from dialogue text + ElevenLabs timing.

    voice_segments contain: {start_time_seconds, end_time_seconds, dialogue_input_index}
    We map each segment back to the original dialogue line for speaker name + text.
    """
    normalized_dialogue = normalize_dialogue(dialogue)
    cues = validate_voice_segments(normalized_dialogue, voice_segments)
    return build_srt_from_cues(cues)


def _seconds_to_srt_time(seconds: float) -> str:
    """Convert seconds to SRT timestamp format: HH:MM:SS,mmm"""
    total_ms = int(seconds * 1000)
    hours = total_ms // 3600000
    minutes = (total_ms % 3600000) // 60000
    secs = (total_ms % 60000) // 1000
    ms = total_ms % 1000
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def _make_title(topic: str) -> str:
    """Create a display title from the topic string."""
    return topic.strip().title()


def _build_production_followups(content: dict) -> list[dict]:
    """Build production_followups list per spec §19 / §13.7 (E.7).

    Each followup is a paraphrase prompt derived from the lesson's exercises.
    Schema (forward-compatible — only fields downstream consumers need):
        {
          "type": "paraphrase",
          "prompt_en": str,
          "target_it": str,
          "active_tenses": [str],
          "tagged_words": [str],
        }
    """
    exercises = content.get("exercises") or []
    answers = content.get("answers") or []
    if not isinstance(exercises, list) or not isinstance(answers, list):
        return []

    followups: list[dict] = []
    for i, ex in enumerate(exercises):
        if not isinstance(ex, dict):
            continue
        prompt_en = ex.get("prompt_en") or ex.get("question") or ex.get("english")
        if not prompt_en or not isinstance(prompt_en, str):
            continue
        target_it = ""
        if i < len(answers) and isinstance(answers[i], dict):
            target_it = answers[i].get("italian") or answers[i].get("answer", "")
        if not target_it:
            continue
        followups.append(
            {
                "type": "paraphrase",
                "prompt_en": prompt_en.strip(),
                "target_it": target_it.strip(),
                "active_tenses": ex.get("tenses") or [],
                "tagged_words": ex.get("tagged_words") or [],
            }
        )
    return followups


def generate_lesson(
    topic: str,
    description: str,
    level_instructions: str,
    voice_names: list[str],
    saved_vocab_file: str,
    vocab_days: int,
    lessons_dir: str,
    update_status: callable,
    duration_minutes: int = 3,
    custom_content_mode: str | None = None,
    custom_content: str = "",
    plida_scenario_seed: dict | None = None,
    include_tags: list[str] | None = None,
) -> str:
    """
    Run the full lesson generation pipeline.

    Args:
        topic: Lesson topic (e.g., "ordering coffee at a bar")
        description: Optional additional context
        level_instructions: Level and grammar focus text
        voice_names: List of 2 speaker names (e.g., ["Giulia", "Marco"])
        saved_vocab_file: Path to saved_vocab.json
        vocab_days: Number of days of vocab to include (0 = none)
        lessons_dir: Path to lessons directory
        update_status: Callback to update job status
        duration_minutes: Target lesson audio length in minutes
        custom_content_mode: "story", "words", or None
        custom_content: User-provided story or word list text
        plida_scenario_seed: Optional PLIDA catalog metadata that seeded the lesson

    Returns:
        lesson_id string
    """
    update_status("generating_content", "Generating dialogue and exercises...")

    content = generate_content(
        topic=topic,
        description=description,
        level_instructions=level_instructions,
        speaker_names=voice_names,
        saved_vocab_file=saved_vocab_file,
        vocab_days=vocab_days,
        duration_minutes=duration_minutes,
        custom_content_mode=custom_content_mode,
        custom_content=custom_content,
        include_tags=include_tags,
    )
    content["dialogue"] = normalize_dialogue(content["dialogue"])

    update_status("generating_audio", "Generating audio...")

    audio_bytes, voice_segments, tts_request_manifest = generate_audio(
        dialogue=content["dialogue"],
        voice_names=voice_names,
    )

    audio_duration_ms = probe_audio_duration_ms(audio_bytes)
    cues = validate_voice_segments(
        content["dialogue"],
        voice_segments,
        audio_duration_ms=audio_duration_ms,
    )
    srt_content = build_srt_from_cues(cues)

    today = datetime.date.today().isoformat()
    slug = _slugify(topic)
    suffix = uuid.uuid4().hex[:6]
    lesson_id = f"{today}_{slug}-{suffix}"
    title = _make_title(topic)

    extra_metadata = {
        # §19 / §13.7 — production followups derived from the lesson's exercises.
        # Forward-compatible: existing consumers ignore this field.
        "production_followups": _build_production_followups(content),
    }
    if plida_scenario_seed:
        extra_metadata["plida_scenario_seed"] = plida_scenario_seed

    finalize_lesson(
        lessons_dir=lessons_dir,
        lesson_id=lesson_id,
        title=title,
        audio_bytes=audio_bytes,
        captions=srt_content,
        dialogue=content["dialogue"],
        cues=cues,
        tts_request_manifest=tts_request_manifest,
        exercises=content["exercises"],
        answers=content["answers"],
        extra_metadata=extra_metadata,
    )

    logger.info("Lesson saved: %s (%d bytes audio)", lesson_id, len(audio_bytes))
    update_status("complete", "Lesson created!", lesson_id=lesson_id)

    return lesson_id
