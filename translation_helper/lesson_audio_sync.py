"""Server-side lesson audio timing and metadata validation."""

from __future__ import annotations

import hashlib
import json
import math
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

CAPTION_SCHEMA_VERSION = "server_srt_sync_v1"
SYNC_TOLERANCE_MS = 250
MAX_TRAILING_AUDIO_PADDING_MS = 10_000
FFPROBE_TIMEOUT_SECONDS = 30
MAX_DIALOGUE_LINES = 180
MAX_SPOKEN_TEXT_CHARS = 500

_COMMON_ABBREVIATIONS = {
    r"\bdott\.ssa": "dottoressa",
    r"\bdott\.": "dottore",
    r"\bsig\.ra": "signora",
    r"\bsig\.": "signor",
    r"\bn\.": "numero",
}
_NUMBER_WORDS = {
    0: "zero",
    1: "uno",
    2: "due",
    3: "tre",
    4: "quattro",
    5: "cinque",
    6: "sei",
    7: "sette",
    8: "otto",
    9: "nove",
    10: "dieci",
    11: "undici",
    12: "dodici",
    13: "tredici",
    14: "quattordici",
    15: "quindici",
    16: "sedici",
    17: "diciassette",
    18: "diciotto",
    19: "diciannove",
    20: "venti",
    30: "trenta",
    40: "quaranta",
    50: "cinquanta",
    60: "sessanta",
    70: "settanta",
    80: "ottanta",
    90: "novanta",
}
_FORBIDDEN_TTS_PATTERNS = (
    re.compile(r"\[[^\]\n]*\]"),
    re.compile(r"<[^>\n]*>"),
    re.compile(r"(?im)^\s*(ignore|system|assistant|developer|istruzioni?)\s*:"),
    re.compile(r"```"),
)


class LessonAudioSyncError(ValueError):
    """Raised when server-side lesson audio/caption artifacts cannot be proven valid."""


@dataclass(frozen=True)
class CaptionCue:
    index: int
    line_id: str
    dialogue_input_index: int
    start_ms: int
    end_ms: int
    text: str


def normalize_dialogue(dialogue: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Add stable line/display/spoken fields to generated dialogue lines."""
    if not isinstance(dialogue, list) or not dialogue:
        raise LessonAudioSyncError("dialogue must be a non-empty list")
    if len(dialogue) > MAX_DIALOGUE_LINES:
        raise LessonAudioSyncError(
            f"dialogue has {len(dialogue)} lines, max is {MAX_DIALOGUE_LINES}"
        )

    normalized: list[dict[str, Any]] = []
    seen_line_ids: set[str] = set()
    for index, line in enumerate(dialogue, start=1):
        if not isinstance(line, dict):
            raise LessonAudioSyncError(f"dialogue line {index} must be an object")
        speaker = _required_string(line, "speaker", index)
        display_text = (
            line.get("display_text")
            or line.get("text")
            or line.get("spoken_text")
            or ""
        )
        if not isinstance(display_text, str) or not display_text.strip():
            raise LessonAudioSyncError(f"dialogue line {index} missing display_text/text")
        line_id = line.get("line_id") or f"line_{index:03d}"
        if not isinstance(line_id, str) or not line_id.strip():
            raise LessonAudioSyncError(f"dialogue line {index} has invalid line_id")
        if line_id in seen_line_ids:
            raise LessonAudioSyncError(f"duplicate dialogue line_id: {line_id}")
        seen_line_ids.add(line_id)

        spoken_source = line.get("spoken_text") or display_text
        if not isinstance(spoken_source, str) or not spoken_source.strip():
            raise LessonAudioSyncError(f"dialogue line {index} missing spoken_text")
        normalized_line = dict(line)
        normalized_line["line_id"] = line_id
        normalized_line["speaker"] = speaker.strip()
        normalized_line["display_text"] = _collapse_spaces(display_text)
        normalized_line["spoken_text"] = normalize_spoken_text(spoken_source)
        validate_tts_text(normalized_line["spoken_text"], line_id)
        normalized_line["text"] = normalized_line["display_text"]
        normalized.append(normalized_line)

    return normalized


def normalize_spoken_text(text: str) -> str:
    """Normalize display text into the exact text sent to TTS."""
    normalized = _collapse_spaces(text)
    for pattern, replacement in _COMMON_ABBREVIATIONS.items():
        normalized = re.sub(pattern, replacement, normalized, flags=re.IGNORECASE)
    normalized = re.sub(r"\b\d{1,2}\b", _replace_number, normalized)
    normalized = re.sub(r"\b[A-Z]{2,5}\b", _replace_acronym, normalized)
    return _collapse_spaces(normalized)


def validate_tts_text(text: str, line_id: str) -> None:
    """Fail closed on provider-control markup or overlong TTS text."""
    if len(text) > MAX_SPOKEN_TEXT_CHARS:
        raise LessonAudioSyncError(
            f"{line_id}: spoken_text too long ({len(text)} > {MAX_SPOKEN_TEXT_CHARS})"
        )
    for pattern in _FORBIDDEN_TTS_PATTERNS:
        if pattern.search(text):
            raise LessonAudioSyncError(f"{line_id}: spoken_text contains forbidden TTS markup")


def build_tts_inputs(
    dialogue: list[dict[str, Any]],
    speaker_to_voice_id: dict[str, str],
) -> tuple[list[dict[str, str]], dict[str, Any]]:
    """Build ElevenLabs inputs from validated spoken text and assigned voice IDs."""
    inputs: list[dict[str, str]] = []
    manifest_inputs: list[dict[str, str]] = []
    for index, line in enumerate(dialogue):
        speaker = line["speaker"]
        voice_id = speaker_to_voice_id.get(speaker)
        if not voice_id:
            raise LessonAudioSyncError(f"Speaker '{speaker}' is missing a voice_id")
        text = line["spoken_text"]
        inputs.append({"text": text, "voice_id": voice_id})
        manifest_inputs.append(
            {
                "line_id": line["line_id"],
                "dialogue_input_index": str(index),
                "speaker": speaker,
                "text": text,
                "voice_id": voice_id,
            }
        )
    return inputs, {"inputs": manifest_inputs}


def validate_voice_segments(
    dialogue: list[dict[str, Any]],
    voice_segments: list[dict[str, Any]],
    audio_duration_ms: int | None = None,
) -> list[CaptionCue]:
    """Validate ElevenLabs timing segments and map them back to dialogue lines."""
    if not isinstance(voice_segments, list):
        raise LessonAudioSyncError("voice_segments must be a list")
    if len(voice_segments) != len(dialogue):
        raise LessonAudioSyncError(
            f"voice_segments count {len(voice_segments)} does not match "
            f"dialogue count {len(dialogue)}"
        )

    cues: list[CaptionCue] = []
    seen_indexes: set[int] = set()
    previous_end_ms = -1
    for cue_index, segment in enumerate(voice_segments, start=1):
        if not isinstance(segment, dict):
            raise LessonAudioSyncError(f"voice segment {cue_index} must be an object")
        input_index = _segment_input_index(segment, cue_index, len(dialogue))
        if input_index in seen_indexes:
            raise LessonAudioSyncError(
                f"voice segment {cue_index} has duplicate dialogue_input_index"
            )
        seen_indexes.add(input_index)

        start_ms = _segment_time_ms(segment, "start_time_seconds", cue_index)
        end_ms = _segment_time_ms(segment, "end_time_seconds", cue_index)
        if start_ms < 0 or end_ms < 0:
            raise LessonAudioSyncError(f"voice segment {cue_index} times must be non-negative")
        if start_ms < previous_end_ms:
            # Non-monotonic start: ElevenLabs occasionally returns a segment whose
            # start precedes the previous segment's end by a few ms. Clamp the start
            # forward to keep captions ordered instead of failing the whole lesson.
            start_ms = previous_end_ms
        if end_ms <= start_ms:
            end_ms = _repair_non_positive_segment_end(
                voice_segments,
                cue_index,
                start_ms,
                audio_duration_ms,
            )

        line = dialogue[input_index]
        cues.append(
            CaptionCue(
                index=cue_index,
                line_id=line["line_id"],
                dialogue_input_index=input_index,
                start_ms=start_ms,
                end_ms=end_ms,
                text=f"{line['speaker']}: {line['spoken_text']}",
            )
        )
        previous_end_ms = end_ms

    expected_indexes = set(range(len(dialogue)))
    if seen_indexes != expected_indexes:
        missing = sorted(expected_indexes - seen_indexes)
        raise LessonAudioSyncError(f"voice_segments missing dialogue indexes: {missing}")
    if audio_duration_ms is not None:
        cues = _extend_terminal_cue_for_trailing_audio(cues, audio_duration_ms)
    return cues


# Minimal caption duration (ms) used as a last-resort floor so a malformed
# ElevenLabs segment never fails the whole lesson over a few ms of timing.
_MIN_CUE_DURATION_MS = 10


def _extend_terminal_cue_for_trailing_audio(
    cues: list[CaptionCue],
    audio_duration_ms: int,
) -> list[CaptionCue]:
    """Absorb small provider-added trailing silence into the final caption cue."""
    if not cues:
        return cues
    final_cue = cues[-1]
    trailing_ms = audio_duration_ms - final_cue.end_ms
    if trailing_ms <= SYNC_TOLERANCE_MS:
        return cues
    if trailing_ms > MAX_TRAILING_AUDIO_PADDING_MS:
        return cues

    return [
        *cues[:-1],
        CaptionCue(
            index=final_cue.index,
            line_id=final_cue.line_id,
            dialogue_input_index=final_cue.dialogue_input_index,
            start_ms=final_cue.start_ms,
            end_ms=audio_duration_ms,
            text=final_cue.text,
        ),
    ]


def _repair_non_positive_segment_end(
    voice_segments: list[dict[str, Any]],
    cue_index: int,
    start_ms: int,
    audio_duration_ms: int | None,
) -> int:
    """Give a zero-length segment a valid end without ever failing the lesson.

    Prefer the next segment's start as a real boundary. Only the terminal segment
    may fall back to the probed audio duration -- using it for a middle segment
    would stretch one cue across the rest of the track and cascade every later
    segment into non-monotonic repair. As a last resort, floor to a minimal cue
    so captions stay monotonic and positive-length rather than discarding the
    whole lesson over a few ms of malformed ElevenLabs timing.
    """
    next_segment_index = cue_index
    is_terminal = next_segment_index >= len(voice_segments)
    if not is_terminal:
        next_start_ms = _segment_time_ms(
            voice_segments[next_segment_index],
            "start_time_seconds",
            cue_index + 1,
        )
        if next_start_ms > start_ms:
            return next_start_ms

    if is_terminal and audio_duration_ms is not None and audio_duration_ms > start_ms:
        return audio_duration_ms

    return start_ms + _MIN_CUE_DURATION_MS


def build_srt_from_cues(cues: list[CaptionCue]) -> str:
    """Render validated cues as SRT."""
    blocks = [
        f"{cue.index}\n"
        f"{_ms_to_srt_time(cue.start_ms)} --> {_ms_to_srt_time(cue.end_ms)}\n"
        f"{cue.text}"
        for cue in cues
    ]
    return "\n\n".join(blocks) + "\n"


def build_sync_metadata(
    audio_bytes: bytes,
    captions: str,
    dialogue: list[dict[str, Any]],
    cues: list[CaptionCue],
    tts_request_manifest: dict[str, Any],
) -> dict[str, Any]:
    """Build validated audio/caption metadata from encoded audio bytes."""
    if not cues:
        raise LessonAudioSyncError("cannot build metadata without caption cues")
    audio_duration_ms = probe_audio_duration_ms(audio_bytes)
    last_caption_end_ms = cues[-1].end_ms
    drift_ms = abs(audio_duration_ms - last_caption_end_ms)
    if drift_ms > SYNC_TOLERANCE_MS:
        raise LessonAudioSyncError(
            f"last caption ends at {last_caption_end_ms}ms, "
            f"audio duration is {audio_duration_ms}ms "
            f"(drift {drift_ms}ms > {SYNC_TOLERANCE_MS}ms)"
        )

    return {
        "audio_duration_ms": audio_duration_ms,
        "last_caption_end_ms": last_caption_end_ms,
        "caption_cue_count": len(cues),
        "audio_sha256": sha256_bytes(audio_bytes),
        "captions_sha256": sha256_text(captions),
        "dialogue_sha256": sha256_text(
            json.dumps(dialogue, ensure_ascii=False, sort_keys=True)
        ),
        "caption_schema_version": CAPTION_SCHEMA_VERSION,
        "tts_request_manifest": tts_request_manifest,
    }


def probe_audio_duration_ms(audio_bytes: bytes) -> int:
    """Probe encoded audio bytes with ffprobe and return duration in milliseconds."""
    with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as f:
        f.write(audio_bytes)
        temp_path = Path(f.name)
    try:
        cmd = [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(temp_path),
        ]
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=FFPROBE_TIMEOUT_SECONDS,
            )
        except subprocess.TimeoutExpired as exc:
            raise LessonAudioSyncError("ffprobe timed out for generated audio") from exc
        if result.returncode != 0:
            raise LessonAudioSyncError("ffprobe failed for generated audio")
        try:
            seconds = float(result.stdout.strip())
        except ValueError as exc:
            raise LessonAudioSyncError("ffprobe returned invalid audio duration") from exc
        if not math.isfinite(seconds) or seconds <= 0:
            raise LessonAudioSyncError("audio duration must be finite and positive")
        return round(seconds * 1000)
    finally:
        temp_path.unlink(missing_ok=True)


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _segment_input_index(segment: dict[str, Any], cue_index: int, dialogue_count: int) -> int:
    if "dialogue_input_index" not in segment or segment["dialogue_input_index"] is None:
        raise LessonAudioSyncError(f"voice segment {cue_index} missing dialogue_input_index")
    input_index = segment["dialogue_input_index"]
    if isinstance(input_index, bool) or not isinstance(input_index, int):
        raise LessonAudioSyncError(
            f"voice segment {cue_index} dialogue_input_index must be an integer"
        )
    if input_index < 0 or input_index >= dialogue_count:
        raise LessonAudioSyncError(
            f"voice segment {cue_index} dialogue_input_index out of range"
        )
    return input_index


def _segment_time_ms(segment: dict[str, Any], key: str, cue_index: int) -> int:
    value = segment.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise LessonAudioSyncError(f"voice segment {cue_index} {key} must be finite")
    if not math.isfinite(value):
        raise LessonAudioSyncError(f"voice segment {cue_index} {key} must be finite")
    return round(value * 1000)


def _replace_number(match: re.Match[str]) -> str:
    value = int(match.group(0))
    return _number_to_italian(value)


def _replace_acronym(match: re.Match[str]) -> str:
    return " ".join(match.group(0))


def _number_to_italian(value: int) -> str:
    if value in _NUMBER_WORDS:
        return _NUMBER_WORDS[value]
    tens = (value // 10) * 10
    ones = value % 10
    if tens in _NUMBER_WORDS and ones in _NUMBER_WORDS:
        stem = _NUMBER_WORDS[tens]
        if ones in (1, 8):
            stem = stem[:-1]
        return stem + _NUMBER_WORDS[ones]
    return str(value)


def _required_string(line: dict[str, Any], key: str, index: int) -> str:
    value = line.get(key)
    if not isinstance(value, str) or not value.strip():
        raise LessonAudioSyncError(f"dialogue line {index} missing {key}")
    return value


def _collapse_spaces(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def _ms_to_srt_time(ms: int) -> str:
    hours = ms // 3_600_000
    minutes = (ms % 3_600_000) // 60_000
    seconds = (ms % 60_000) // 1_000
    milliseconds = ms % 1_000
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{milliseconds:03d}"
