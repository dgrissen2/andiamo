#!/usr/bin/env python3
"""Bundle validated Italian lessons into the mobile app asset manifest."""

from __future__ import annotations

import json
import re
import shutil
from datetime import datetime
from pathlib import Path

try:
    from lesson_sync import (
        RUN_METADATA_REQUIRED_KEYS,
        SyncReport,
        SyncValidationError,
        sha256_file,
        sha256_text,
        validate_lesson_artifact,
    )
except ImportError:  # pragma: no cover - used when imported as scripts.bundle_lessons
    from scripts.lesson_sync import (
        RUN_METADATA_REQUIRED_KEYS,
        SyncReport,
        SyncValidationError,
        sha256_file,
        sha256_text,
        validate_lesson_artifact,
    )


PROJECT_ROOT = Path(__file__).resolve().parent.parent
LESSONS_DIR = PROJECT_ROOT / "lessons"
OUTPUT_DIR = PROJECT_ROOT / "app" / "assets" / "lessons"

REQUIRED_RUN_FILES = ("audio.mp3", "captions.srt", "exercises.md", "answers.md", "metadata.json")


class MissingLessonRunError(SyncValidationError):
    """Raised when a lesson has no complete output run to bundle."""


def select_latest_validated_run(lesson_dir: Path) -> tuple[Path, SyncReport]:
    """Return the newest run, refusing to fall back if that run is incomplete or invalid."""
    run_dirs = [
        run_dir
        for run_dir in (lesson_dir / "output").glob("run_*")
        if run_dir.is_dir()
    ]
    run_dirs = sorted(run_dirs, key=_run_sort_key, reverse=True)
    if not run_dirs:
        raise MissingLessonRunError(f"{lesson_dir.name}: no output run found")

    run_dir = run_dirs[0]
    missing = [name for name in REQUIRED_RUN_FILES if not (run_dir / name).exists()]
    if missing:
        raise SyncValidationError(
            f"{run_dir}: latest output run is incomplete; missing {', '.join(missing)}"
        )

    metadata = _load_metadata(run_dir / "metadata.json")
    try:
        report = validate_lesson_artifact(
            run_dir / "audio.mp3",
            run_dir / "captions.srt",
            expected_metadata=metadata,
            required_metadata_keys=RUN_METADATA_REQUIRED_KEYS,
        )
    except SyncValidationError as exc:
        raise SyncValidationError(f"{run_dir}: {exc}") from exc
    return run_dir, report


def _run_sort_key(run_dir: Path) -> tuple[float, float]:
    """Sort by generation timestamp when present, then filesystem mtime."""
    metadata_path = run_dir / "metadata.json"
    mtime = run_dir.stat().st_mtime
    if not metadata_path.exists():
        return (mtime, mtime)
    try:
        data = json.loads(metadata_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return (mtime, mtime)
    if not isinstance(data, dict) or not isinstance(data.get("timestamp"), str):
        return (mtime, mtime)
    try:
        generated_at = datetime.fromisoformat(data["timestamp"]).timestamp()
    except ValueError:
        return (mtime, mtime)
    return (generated_at, mtime)


def _load_metadata(metadata_path: Path) -> dict[str, object]:
    if not metadata_path.exists():
        return {}
    try:
        data = json.loads(metadata_path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise SyncValidationError(f"{metadata_path}: could not read metadata: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise SyncValidationError(f"{metadata_path}: invalid JSON") from exc
    if not isinstance(data, dict):
        raise SyncValidationError(f"{metadata_path}: metadata must be an object")
    return data


def bundle_lessons(
    lessons_dir: Path = LESSONS_DIR,
    output_dir: Path = OUTPUT_DIR,
) -> int:
    """Bundle validated lesson runs and return the number of bundled lessons."""
    output_dir.mkdir(parents=True, exist_ok=True)
    selected_lessons: list[tuple[Path, Path, SyncReport]] = []
    lessons_data: list[dict[str, object]] = []

    for lesson_dir in sorted(lessons_dir.glob("202*-*")):
        try:
            run_dir, sync_report = select_latest_validated_run(lesson_dir)
        except MissingLessonRunError as exc:
            print(f"Skipping {lesson_dir.name} - {exc}")
            continue
        except SyncValidationError as exc:
            raise SyncValidationError(f"Refusing to bundle {lesson_dir.name}: {exc}") from exc
        selected_lessons.append((lesson_dir, run_dir, sync_report))

    if not selected_lessons:
        raise SyncValidationError(
            "No complete lesson runs found; refusing to write an empty bundle"
        )

    for lesson_dir, run_dir, sync_report in selected_lessons:
        lesson_name = re.sub(r"^\d{4}-\d{2}-\d{2}_", "", lesson_dir.name).replace("-", " ").title()
        lesson_id = lesson_dir.name
        lesson_output = output_dir / lesson_id
        lesson_output.mkdir(parents=True, exist_ok=True)

        shutil.copy2(run_dir / "audio.mp3", lesson_output / "audio.mp3")
        if sha256_file(lesson_output / "audio.mp3") != sync_report.audio_sha256:
            raise SyncValidationError(f"{run_dir}: audio changed during bundling")

        captions = (run_dir / "captions.srt").read_text(encoding="utf-8")
        if sha256_text(captions) != sync_report.captions_sha256:
            raise SyncValidationError(f"{run_dir}: captions changed during bundling")
        exercises = (run_dir / "exercises.md").read_text(encoding="utf-8")
        answers = (run_dir / "answers.md").read_text(encoding="utf-8")

        lessons_data.append(
            {
                "id": lesson_id,
                "title": lesson_name,
                "audioPath": f"{lesson_id}/audio.mp3",
                "captions": captions,
                "exercises": exercises,
                "answers": answers,
                "audioDurationMs": sync_report.audio_duration_ms,
                "lastCaptionEndMs": sync_report.last_caption_end_ms,
                "captionCueCount": sync_report.cue_count,
                "captionSchemaVersion": "srt_sync_v1",
                "audioSha256": sync_report.audio_sha256,
                "captionsSha256": sync_report.captions_sha256,
            }
        )

        print(f"✓ Bundled: {lesson_name}")

    manifest_path = output_dir / "lessons.json"
    tmp_manifest_path = output_dir / ".lessons.json.tmp"
    with tmp_manifest_path.open("w", encoding="utf-8") as f:
        json.dump(lessons_data, f, indent=2, ensure_ascii=False)
    tmp_manifest_path.replace(manifest_path)

    return len(lessons_data)


def main() -> int:
    try:
        count = bundle_lessons()
    except (OSError, SyncValidationError) as exc:
        print(f"Error: {exc}")
        return 1

    print(f"\n✅ Bundled {count} lessons to {OUTPUT_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
