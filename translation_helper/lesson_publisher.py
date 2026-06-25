"""Shared lesson publishing finalizer for generated and imported lessons."""

from __future__ import annotations

import json
import os
import re
from typing import Any

from lesson_audio_sync import CaptionCue, build_sync_metadata

LESSON_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")
RESERVED_METADATA_KEYS = {
    "id",
    "title",
    "captions",
    "exercises",
    "answers",
    "dialogue",
    "audio_sha256",
    "captions_sha256",
    "dialogue_sha256",
    "audio_duration_ms",
    "last_caption_end_ms",
    "caption_cue_count",
    "caption_schema_version",
    "audioSha256",
    "captionsSha256",
    "dialogueSha256",
    "audioDurationMs",
    "lastCaptionEndMs",
    "captionCueCount",
    "captionSchemaVersion",
}


def finalize_lesson(
    *,
    lessons_dir: str,
    lesson_id: str,
    title: str,
    audio_bytes: bytes,
    captions: str,
    dialogue: list[dict[str, Any]],
    cues: list[CaptionCue],
    tts_request_manifest: dict[str, Any],
    exercises: str = "",
    answers: str = "",
    extra_metadata: dict[str, Any] | None = None,
    quiz_payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build sync metadata from final artifacts and publish a lesson directory."""
    if not LESSON_ID_RE.fullmatch(lesson_id):
        raise ValueError("lesson_id is invalid")
    sync_metadata = build_sync_metadata(
        audio_bytes,
        captions,
        dialogue,
        cues,
        tts_request_manifest,
    )
    metadata = {
        "id": lesson_id,
        "title": title,
        "captions": captions,
        "exercises": exercises,
        "answers": answers,
        "dialogue": dialogue,
        **sync_metadata,
        **_camel_sync_aliases(sync_metadata),
    }
    if extra_metadata:
        conflicts = RESERVED_METADATA_KEYS.intersection(extra_metadata)
        if conflicts:
            raise ValueError(f"extra_metadata contains reserved keys: {sorted(conflicts)}")
        metadata.update(extra_metadata)

    lesson_dir = os.path.join(lessons_dir, lesson_id)
    os.makedirs(lesson_dir, exist_ok=True)

    _write_bytes_atomic(os.path.join(lesson_dir, "audio.mp3"), audio_bytes)
    if quiz_payload is not None:
        _write_json_atomic(os.path.join(lesson_dir, "quiz.json"), quiz_payload)
    _write_json_atomic(os.path.join(lesson_dir, "meta.json"), metadata)
    return metadata


def _camel_sync_aliases(sync_metadata: dict[str, Any]) -> dict[str, Any]:
    return {
        "audioSha256": sync_metadata["audio_sha256"],
        "captionsSha256": sync_metadata["captions_sha256"],
        "dialogueSha256": sync_metadata["dialogue_sha256"],
        "audioDurationMs": sync_metadata["audio_duration_ms"],
        "lastCaptionEndMs": sync_metadata["last_caption_end_ms"],
        "captionCueCount": sync_metadata["caption_cue_count"],
        "captionSchemaVersion": sync_metadata["caption_schema_version"],
    }


def _write_json_atomic(path: str, payload: dict[str, Any]) -> None:
    tmp = f"{path}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        _fsync_parent(path)
    except Exception:
        _unlink_quietly(tmp)
        raise


def _write_bytes_atomic(path: str, payload: bytes) -> None:
    tmp = f"{path}.tmp"
    try:
        with open(tmp, "wb") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        _fsync_parent(path)
    except Exception:
        _unlink_quietly(tmp)
        raise


def _fsync_parent(path: str) -> None:
    fd = os.open(os.path.dirname(path) or ".", os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _unlink_quietly(path: str) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass
