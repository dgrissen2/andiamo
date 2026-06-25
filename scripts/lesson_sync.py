"""Audio/caption synchronization validation utilities for lesson artifacts."""

from __future__ import annotations

import hashlib
import json
import math
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

DEFAULT_SYNC_TOLERANCE_MS = 250
FFPROBE_TIMEOUT_SECONDS = 30
APP_MANIFEST_REQUIRED_METADATA_KEYS = (
    "audioDurationMs",
    "lastCaptionEndMs",
    "captionCueCount",
    "audioSha256",
    "captionsSha256",
)
RUN_METADATA_REQUIRED_KEYS = (
    "audio_duration_ms",
    "last_caption_end_ms",
    "caption_cue_count",
    "audio_sha256",
    "captions_sha256",
    "caption_schema_version",
)
_SRT_TIMESTAMP_RE = re.compile(
    r"^(\d{2,}):(\d{2}):(\d{2}),(\d{3})\s*-->\s*"
    r"(\d{2,}):(\d{2}):(\d{2}),(\d{3})(?:\s+.*)?$"
)


class SyncValidationError(ValueError):
    """Raised when audio and caption artifacts cannot be proven to match."""


@dataclass(frozen=True)
class CaptionCue:
    index: int
    start_ms: int
    end_ms: int
    text: str


@dataclass(frozen=True)
class SyncReport:
    audio_path: str
    captions_label: str
    audio_duration_ms: int
    last_caption_end_ms: int
    cue_count: int
    audio_sha256: str
    captions_sha256: str


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def probe_audio_duration_ms(audio_path: Path) -> int:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(audio_path),
    ]
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=FFPROBE_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as exc:
        raise SyncValidationError(f"ffprobe timed out for {audio_path}") from exc
    if result.returncode != 0:
        raise SyncValidationError(f"ffprobe failed for {audio_path}: {result.stderr.strip()}")
    try:
        seconds = float(result.stdout.strip())
    except ValueError as exc:
        raise SyncValidationError(f"ffprobe returned invalid duration for {audio_path}") from exc
    if not math.isfinite(seconds) or seconds <= 0:
        raise SyncValidationError(f"audio duration must be finite and positive for {audio_path}")
    return round(seconds * 1000)


def parse_srt(srt_content: str) -> list[CaptionCue]:
    normalized = srt_content.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        raise SyncValidationError("caption file is empty")

    cues: list[CaptionCue] = []
    previous_end_ms = -1
    for block_number, block in enumerate(re.split(r"\n\s*\n", normalized), 1):
        lines = [line.rstrip() for line in block.split("\n")]
        if len(lines) < 3:
            raise SyncValidationError(f"SRT block {block_number} has fewer than 3 lines")
        try:
            cue_index = int(lines[0].strip())
        except ValueError as exc:
            raise SyncValidationError(f"SRT block {block_number} has invalid cue index") from exc
        expected_index = len(cues) + 1
        if cue_index != expected_index:
            raise SyncValidationError(
                f"SRT block {block_number} expected index {expected_index}, got {cue_index}"
            )

        match = _SRT_TIMESTAMP_RE.match(lines[1].strip())
        if not match:
            raise SyncValidationError(f"SRT block {block_number} has invalid timestamp")

        start_ms = _timestamp_parts_to_ms(match.groups()[:4])
        end_ms = _timestamp_parts_to_ms(match.groups()[4:])
        text = "\n".join(lines[2:]).strip()
        if not text:
            raise SyncValidationError(f"SRT block {block_number} has empty text")
        if end_ms <= start_ms:
            raise SyncValidationError(f"SRT block {block_number} has non-positive duration")
        if start_ms < previous_end_ms:
            raise SyncValidationError(f"SRT block {block_number} overlaps previous cue")

        cues.append(CaptionCue(cue_index, start_ms, end_ms, text))
        previous_end_ms = end_ms

    return cues


def format_srt(cues: list[CaptionCue]) -> str:
    blocks = []
    for cue in cues:
        blocks.append(
            f"{cue.index}\n"
            f"{_ms_to_srt_timestamp(cue.start_ms)} --> {_ms_to_srt_timestamp(cue.end_ms)}\n"
            f"{cue.text}"
        )
    return "\n\n".join(blocks) + "\n"


def remove_synthetic_intercue_pause(cues: list[CaptionCue], pause_ms: int) -> list[CaptionCue]:
    """Remove accumulated caption-only pauses from legacy per-chunk local bundles."""
    if pause_ms <= 0:
        return cues

    repaired: list[CaptionCue] = []
    for offset_count, cue in enumerate(cues):
        offset_ms = pause_ms * offset_count
        start_ms = cue.start_ms - offset_ms
        end_ms = cue.end_ms - offset_ms
        if start_ms < 0 or end_ms <= start_ms:
            raise SyncValidationError("synthetic pause repair would create invalid cue timing")
        repaired.append(CaptionCue(cue.index, start_ms, end_ms, cue.text))
    _validate_cue_sequence(repaired)
    return repaired


def validate_lesson_content(
    audio_path: Path,
    captions_text: str,
    *,
    captions_label: str,
    tolerance_ms: int = DEFAULT_SYNC_TOLERANCE_MS,
    expected_metadata: dict[str, object] | None = None,
    required_metadata_keys: tuple[str, ...] = (),
) -> SyncReport:
    cues = parse_srt(captions_text)
    audio_duration_ms = probe_audio_duration_ms(audio_path)
    last_caption_end_ms = cues[-1].end_ms
    drift_ms = abs(audio_duration_ms - last_caption_end_ms)
    if drift_ms > tolerance_ms:
        raise SyncValidationError(
            f"{captions_label}: last caption ends at {last_caption_end_ms}ms, "
            f"audio duration is {audio_duration_ms}ms (drift {drift_ms}ms > {tolerance_ms}ms)"
        )
    for cue in cues:
        if cue.start_ms > audio_duration_ms:
            raise SyncValidationError(
                f"{captions_label}: cue {cue.index} starts after audio ends"
            )

    report = SyncReport(
        audio_path=str(audio_path),
        captions_label=captions_label,
        audio_duration_ms=audio_duration_ms,
        last_caption_end_ms=last_caption_end_ms,
        cue_count=len(cues),
        audio_sha256=sha256_file(audio_path),
        captions_sha256=sha256_text(captions_text),
    )
    if expected_metadata is not None:
        validate_report_metadata(
            report,
            expected_metadata,
            captions_label,
            required_keys=required_metadata_keys,
        )
    return report


def validate_lesson_artifact(
    audio_path: Path,
    captions_path: Path,
    *,
    tolerance_ms: int = DEFAULT_SYNC_TOLERANCE_MS,
    expected_metadata: dict[str, object] | None = None,
    required_metadata_keys: tuple[str, ...] = (),
) -> SyncReport:
    captions_text = captions_path.read_text(encoding="utf-8")
    return validate_lesson_content(
        audio_path,
        captions_text,
        captions_label=str(captions_path),
        tolerance_ms=tolerance_ms,
        expected_metadata=expected_metadata,
        required_metadata_keys=required_metadata_keys,
    )


def report_to_metadata(report: SyncReport) -> dict[str, object]:
    return {
        "audio_duration_ms": report.audio_duration_ms,
        "last_caption_end_ms": report.last_caption_end_ms,
        "caption_cue_count": report.cue_count,
        "audio_sha256": report.audio_sha256,
        "captions_sha256": report.captions_sha256,
        "caption_schema_version": "srt_sync_v1",
    }


def validate_report_metadata(
    report: SyncReport,
    metadata: dict[str, object],
    label: str,
    *,
    required_keys: tuple[str, ...] = (),
) -> None:
    for key in required_keys:
        if key not in metadata:
            raise SyncValidationError(f"{label}: missing required sync metadata {key}")

    if "caption_schema_version" in metadata and metadata["caption_schema_version"] != "srt_sync_v1":
        raise SyncValidationError(
            f"{label}: caption_schema_version must be srt_sync_v1"
        )

    expected_values = {
        "audioSha256": report.audio_sha256,
        "audio_sha256": report.audio_sha256,
        "captionsSha256": report.captions_sha256,
        "captions_sha256": report.captions_sha256,
        "audioDurationMs": report.audio_duration_ms,
        "audio_duration_ms": report.audio_duration_ms,
        "lastCaptionEndMs": report.last_caption_end_ms,
        "last_caption_end_ms": report.last_caption_end_ms,
        "captionCueCount": report.cue_count,
        "caption_cue_count": report.cue_count,
    }
    for key, expected in expected_values.items():
        if key not in metadata:
            continue
        actual = metadata[key]
        if isinstance(expected, int):
            actual_int = _metadata_exact_int(actual, label, key)
            if actual_int != expected:
                raise SyncValidationError(
                    f"{label}: {key} mismatch: stored {actual_int}, actual {expected}"
                )
        elif str(actual) != expected:
            raise SyncValidationError(
                f"{label}: {key} mismatch: stored {actual}, actual {expected}"
            )

    if "total_duration_seconds" in metadata:
        try:
            total_duration_seconds = float(metadata["total_duration_seconds"])
        except (TypeError, ValueError) as exc:
            raise SyncValidationError(f"{label}: total_duration_seconds must be numeric") from exc
        if (
            isinstance(metadata["total_duration_seconds"], bool)
            or not math.isfinite(total_duration_seconds)
        ):
            raise SyncValidationError(f"{label}: total_duration_seconds must be finite")
        total_duration_ms = round(total_duration_seconds * 1000)
        if total_duration_ms != report.audio_duration_ms:
            raise SyncValidationError(
                f"{label}: total_duration_seconds mismatch: "
                f"stored {total_duration_ms}ms, actual {report.audio_duration_ms}ms"
            )


def validate_app_manifest(app_assets_dir: Path) -> list[SyncReport]:
    manifest_path = app_assets_dir / "lessons.json"
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise SyncValidationError(f"{manifest_path} must contain a lesson list")

    reports: list[SyncReport] = []
    for lesson in data:
        if not isinstance(lesson, dict):
            raise SyncValidationError(f"{manifest_path} contains a non-object lesson")
        lesson_id = str(lesson.get("id") or "")
        audio_path_value = str(lesson.get("audioPath") or "")
        captions = lesson.get("captions")
        if not lesson_id or not audio_path_value or not isinstance(captions, str):
            raise SyncValidationError(f"{manifest_path} lesson is missing id/audioPath/captions")
        audio_path = _contained_child_path(app_assets_dir, audio_path_value)
        reports.append(
            validate_lesson_content(
                audio_path,
                captions,
                captions_label=f"{manifest_path}:{lesson_id}",
                expected_metadata=lesson,
                required_metadata_keys=APP_MANIFEST_REQUIRED_METADATA_KEYS,
            )
        )
    return reports


def _timestamp_parts_to_ms(parts: tuple[str, str, str, str]) -> int:
    hours, minutes, seconds, milliseconds = (int(part) for part in parts)
    if minutes > 59 or seconds > 59:
        raise SyncValidationError("SRT timestamp minutes and seconds must be 00-59")
    return (
        hours * 3_600_000
        + minutes * 60_000
        + seconds * 1_000
        + milliseconds
    )


def _ms_to_srt_timestamp(ms: int) -> str:
    hours = ms // 3_600_000
    minutes = (ms % 3_600_000) // 60_000
    seconds = (ms % 60_000) // 1_000
    milliseconds = ms % 1_000
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{milliseconds:03d}"


def _validate_cue_sequence(cues: list[CaptionCue]) -> None:
    previous_end_ms = -1
    for cue in cues:
        if cue.end_ms <= cue.start_ms:
            raise SyncValidationError(f"cue {cue.index} has non-positive duration")
        if cue.start_ms < previous_end_ms:
            raise SyncValidationError(f"cue {cue.index} overlaps previous cue")
        previous_end_ms = cue.end_ms


def _metadata_exact_int(value: object, label: str, key: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise SyncValidationError(f"{label}: {key} must be an integer")
    return value


def _contained_child_path(root: Path, value: str) -> Path:
    candidate = (root / value).resolve()
    root_resolved = root.resolve()
    try:
        candidate.relative_to(root_resolved)
    except ValueError as exc:
        raise SyncValidationError(f"manifest audioPath escapes asset root: {value}") from exc
    return candidate
