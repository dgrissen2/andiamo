#!/usr/bin/env python3
"""Repair legacy local lesson captions that included caption-only inter-line pauses."""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

try:
    from lesson_sync import (
        RUN_METADATA_REQUIRED_KEYS,
        SyncValidationError,
        format_srt,
        parse_srt,
        probe_audio_duration_ms,
        remove_synthetic_intercue_pause,
        report_to_metadata,
        validate_lesson_artifact,
        validate_lesson_content,
        validate_report_metadata,
    )
except ImportError:  # pragma: no cover - used when imported as scripts.repair_legacy_pause_drift
    from scripts.lesson_sync import (
        RUN_METADATA_REQUIRED_KEYS,
        SyncValidationError,
        format_srt,
        parse_srt,
        probe_audio_duration_ms,
        remove_synthetic_intercue_pause,
        report_to_metadata,
        validate_lesson_artifact,
        validate_lesson_content,
        validate_report_metadata,
    )


def repair_run(run_dir: Path, *, dry_run: bool = False) -> bool:
    metadata_path = run_dir / "metadata.json"
    audio_path = run_dir / "audio.mp3"
    captions_path = run_dir / "captions.srt"
    if not audio_path.exists() or not captions_path.exists():
        return False

    metadata = _load_metadata(metadata_path)

    try:
        sync_report = validate_lesson_artifact(audio_path, captions_path)
        if metadata_path.exists():
            try:
                validate_report_metadata(
                    sync_report,
                    metadata,
                    str(metadata_path),
                    required_keys=RUN_METADATA_REQUIRED_KEYS,
                )
            except SyncValidationError:
                if not dry_run:
                    _write_metadata(metadata_path, metadata, sync_report, pause_ms=0)
                    print(f"✓ Updated metadata {metadata_path}")
                else:
                    print(f"Would update metadata {metadata_path}")
                return True
        return False
    except SyncValidationError:
        pass

    pause_ms = int(metadata.get("pause_ms") or 0)
    if pause_ms <= 0:
        pause_ms = infer_legacy_pause_ms(audio_path, captions_path)
    if pause_ms <= 0:
        return False

    original_text = captions_path.read_text(encoding="utf-8")
    repaired_cues = remove_synthetic_intercue_pause(parse_srt(original_text), pause_ms)
    repaired_text = format_srt(repaired_cues)
    sync_report = validate_lesson_content(
        audio_path,
        repaired_text,
        captions_label=str(captions_path),
    )

    if dry_run:
        print(f"Would repair {captions_path}")
        return True

    _atomic_write_text(captions_path, repaired_text)
    if metadata_path.exists():
        _write_metadata(metadata_path, metadata, sync_report, pause_ms=pause_ms)
    print(f"✓ Repaired {captions_path}")
    return True


def _write_metadata(
    metadata_path: Path,
    metadata: dict,
    sync_report,
    *,
    pause_ms: int,
) -> None:
    metadata.update(report_to_metadata(sync_report))
    metadata["total_duration_seconds"] = sync_report.audio_duration_ms / 1000.0
    if pause_ms > 0:
        metadata["legacy_pause_drift_repaired_at"] = datetime.now().isoformat()
        metadata["legacy_caption_pause_ms_removed"] = pause_ms
    else:
        metadata["sync_metadata_refreshed_at"] = datetime.now().isoformat()
    _atomic_write_text(
        metadata_path,
        json.dumps(metadata, indent=2, ensure_ascii=False) + "\n",
    )


def _atomic_write_text(path: Path, text: str) -> None:
    tmp_path = path.with_name(f".{path.name}.tmp")
    tmp_path.write_text(text, encoding="utf-8")
    tmp_path.replace(path)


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


def infer_legacy_pause_ms(audio_path: Path, captions_path: Path) -> int:
    cues = parse_srt(captions_path.read_text(encoding="utf-8"))
    if len(cues) <= 1:
        return 0
    drift_ms = cues[-1].end_ms - probe_audio_duration_ms(audio_path)
    expected_pause_ms = round(drift_ms / (len(cues) - 1))
    expected_drift_ms = expected_pause_ms * (len(cues) - 1)
    if abs(expected_pause_ms - 300) <= 5 and abs(expected_drift_ms - drift_ms) <= 50:
        return 300
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lessons_dir", nargs="?", type=Path, default=Path("lessons"))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    repaired_count = 0
    failures: list[str] = []
    for captions_path in sorted(args.lessons_dir.rglob("captions.srt")):
        try:
            if repair_run(captions_path.parent, dry_run=args.dry_run):
                repaired_count += 1
        except SyncValidationError as exc:
            failures.append(str(exc))

    if failures:
        print("\nRepair failed:")
        for failure in failures:
            print(f"- {failure}")
        return 1

    print(f"\n✅ Repaired {repaired_count} legacy run(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
