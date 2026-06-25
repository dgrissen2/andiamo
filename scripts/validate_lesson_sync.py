#!/usr/bin/env python3
"""Validate audio/caption synchronization for lesson artifacts."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

try:
    from lesson_sync import (
        RUN_METADATA_REQUIRED_KEYS,
        SyncValidationError,
        validate_app_manifest,
        validate_lesson_artifact,
        validate_report_metadata,
    )
except ImportError:  # pragma: no cover
    from scripts.lesson_sync import (
        RUN_METADATA_REQUIRED_KEYS,
        SyncValidationError,
        validate_app_manifest,
        validate_lesson_artifact,
        validate_report_metadata,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="+", type=Path, help="Lesson roots or app asset dirs")
    args = parser.parse_args()

    failures: list[str] = []
    count = 0
    for path in args.paths:
        path_count = 0
        if not path.exists():
            failures.append(f"path does not exist: {path}")
            continue
        if path.is_file():
            failures.append(f"expected directory, got file: {path}")
            continue

        manifest_path = path / "lessons.json"
        if manifest_path.exists():
            try:
                for report in validate_app_manifest(path):
                    path_count += 1
                    count += 1
                    _print_report(report)
            except (OSError, json.JSONDecodeError, SyncValidationError) as exc:
                failures.append(str(exc))
            if path_count == 0:
                failures.append(f"{path}: validated 0 audio/caption artifacts")
                continue
            continue

        for audio_path in sorted(path.rglob("audio.mp3")):
            captions_path = audio_path.with_name("captions.srt")
            if not captions_path.exists():
                failures.append(f"{audio_path}: missing captions.srt")
                continue
            try:
                metadata = _load_metadata(audio_path.with_name("metadata.json"))
                report = validate_lesson_artifact(audio_path, captions_path)
                validate_report_metadata(
                    report,
                    metadata,
                    str(audio_path.with_name("metadata.json")),
                    required_keys=RUN_METADATA_REQUIRED_KEYS,
                )
                path_count += 1
                count += 1
                _print_report(report)
            except (OSError, json.JSONDecodeError, SyncValidationError) as exc:
                failures.append(str(exc))
        if path_count == 0:
            failures.append(f"{path}: validated 0 audio/caption artifacts")

    if failures:
        print("\nSync validation failed:")
        for failure in failures:
            print(f"- {failure}")
        return 1

    print(f"\n✅ Validated {count} audio/caption artifact(s)")
    return 0


def _print_report(report) -> None:
    print(
        "✓ "
        f"{report.captions_label} "
        f"audio={report.audio_duration_ms}ms "
        f"last_caption={report.last_caption_end_ms}ms"
    )


def _load_metadata(metadata_path: Path) -> dict[str, object]:
    if not metadata_path.exists():
        raise SyncValidationError(f"{metadata_path}: missing metadata.json")
    try:
        data = json.loads(metadata_path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise SyncValidationError(f"{metadata_path}: could not read metadata: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise SyncValidationError(f"{metadata_path}: invalid JSON") from exc
    if not isinstance(data, dict):
        raise SyncValidationError(f"{metadata_path}: metadata must be an object")
    return data


if __name__ == "__main__":
    raise SystemExit(main())
