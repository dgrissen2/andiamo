"""Tests for lesson audio/caption synchronization gates."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from scripts.lesson_sync import (
    RUN_METADATA_REQUIRED_KEYS,
    SyncValidationError,
    format_srt,
    parse_srt,
    remove_synthetic_intercue_pause,
    report_to_metadata,
    validate_app_manifest,
    validate_lesson_artifact,
    validate_lesson_content,
    validate_report_metadata,
)
from scripts.repair_legacy_pause_drift import repair_run


def _write_silent_mp3(path: Path, duration_seconds: float) -> None:
    result = subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=44100:cl=mono",
            "-t",
            str(duration_seconds),
            "-q:a",
            "9",
            "-acodec",
            "libmp3lame",
            str(path),
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def test_validator_rejects_caption_timeline_longer_than_audio(tmp_path: Path) -> None:
    audio_path = tmp_path / "audio.mp3"
    captions_path = tmp_path / "captions.srt"
    _write_silent_mp3(audio_path, 1.0)
    captions_path.write_text(
        "1\n"
        "00:00:00,000 --> 00:00:00,500\n"
        "Marco: Prima frase.\n\n"
        "2\n"
        "00:00:01,200 --> 00:00:01,600\n"
        "Giulia: Seconda frase.\n",
        encoding="utf-8",
    )

    with pytest.raises(SyncValidationError, match="last caption ends"):
        validate_lesson_artifact(audio_path, captions_path, tolerance_ms=250)


def test_validator_accepts_caption_timeline_matching_audio(tmp_path: Path) -> None:
    audio_path = tmp_path / "audio.mp3"
    captions_path = tmp_path / "captions.srt"
    _write_silent_mp3(audio_path, 1.0)
    captions_path.write_text(
        "1\n"
        "00:00:00,000 --> 00:00:00,450\n"
        "Marco: Prima frase.\n\n"
        "2\n"
        "00:00:00,500 --> 00:00:00,950\n"
        "Giulia: Seconda frase.\n",
        encoding="utf-8",
    )

    report = validate_lesson_artifact(audio_path, captions_path, tolerance_ms=250)

    assert report.cue_count == 2
    assert abs(report.audio_duration_ms - report.last_caption_end_ms) <= 250
    assert len(report.audio_sha256) == 64
    assert len(report.captions_sha256) == 64


def test_parse_srt_rejects_non_monotonic_cues() -> None:
    with pytest.raises(SyncValidationError, match="overlaps"):
        parse_srt(
            "1\n"
            "00:00:00,000 --> 00:00:01,000\n"
            "Marco: Prima frase.\n\n"
            "2\n"
            "00:00:00,900 --> 00:00:01,400\n"
            "Giulia: Seconda frase.\n"
        )


def test_parse_srt_rejects_duplicate_cue_indices() -> None:
    with pytest.raises(SyncValidationError, match="expected index 2"):
        parse_srt(
            "1\n"
            "00:00:00,000 --> 00:00:00,500\n"
            "Marco: Prima frase.\n\n"
            "1\n"
            "00:00:00,500 --> 00:00:01,000\n"
            "Giulia: Seconda frase.\n"
        )


def test_parse_srt_rejects_invalid_timestamp_ranges() -> None:
    with pytest.raises(SyncValidationError, match="00-59"):
        parse_srt(
            "1\n"
            "00:00:60,000 --> 00:01:01,000\n"
            "Marco: Prima frase.\n"
        )


def test_remove_synthetic_intercue_pause_retimes_legacy_captions() -> None:
    cues = parse_srt(
        "1\n"
        "00:00:00,000 --> 00:00:00,500\n"
        "Marco: Prima frase.\n\n"
        "2\n"
        "00:00:00,800 --> 00:00:01,200\n"
        "Giulia: Seconda frase.\n\n"
        "3\n"
        "00:00:01,500 --> 00:00:01,900\n"
        "Marco: Terza frase.\n"
    )

    repaired = remove_synthetic_intercue_pause(cues, pause_ms=300)

    assert [cue.start_ms for cue in repaired] == [0, 500, 900]
    assert [cue.end_ms for cue in repaired] == [500, 900, 1300]
    assert "00:00:00,500 --> 00:00:00,900" in format_srt(repaired)


def test_repair_validates_before_overwriting_captions(tmp_path: Path) -> None:
    run_dir = tmp_path / "run_100000"
    run_dir.mkdir()
    audio_path = run_dir / "audio.mp3"
    captions_path = run_dir / "captions.srt"
    metadata_path = run_dir / "metadata.json"
    _write_silent_mp3(audio_path, 1.0)
    original = (
        "1\n"
        "00:00:00,000 --> 00:00:00,500\n"
        "Marco: Prima frase.\n\n"
        "2\n"
        "00:00:00,800 --> 00:00:01,600\n"
        "Giulia: Seconda frase.\n"
    )
    captions_path.write_text(original, encoding="utf-8")
    metadata_path.write_text('{"pause_ms": 800}', encoding="utf-8")

    with pytest.raises(SyncValidationError):
        repair_run(run_dir)

    assert captions_path.read_text(encoding="utf-8") == original


def test_validate_lesson_content_rejects_metadata_hash_mismatch(tmp_path: Path) -> None:
    audio_path = tmp_path / "audio.mp3"
    _write_silent_mp3(audio_path, 1.0)
    captions = "1\n00:00:00,000 --> 00:00:00,950\nMarco: Prima frase.\n"

    with pytest.raises(SyncValidationError, match="audioSha256 mismatch"):
        validate_lesson_content(
            audio_path,
            captions,
            captions_label="manifest:test",
            expected_metadata={"audioSha256": "wrong"},
        )


def test_validate_report_metadata_requires_sync_fields(tmp_path: Path) -> None:
    audio_path = tmp_path / "audio.mp3"
    captions_path = tmp_path / "captions.srt"
    _write_silent_mp3(audio_path, 1.0)
    captions_path.write_text(
        "1\n00:00:00,000 --> 00:00:00,950\nMarco: Prima frase.\n",
        encoding="utf-8",
    )
    report = validate_lesson_artifact(audio_path, captions_path)

    with pytest.raises(SyncValidationError, match="missing required sync metadata"):
        validate_report_metadata(
            report,
            {},
            "metadata.json",
            required_keys=RUN_METADATA_REQUIRED_KEYS,
        )


def test_validate_report_metadata_rejects_bool_duration(tmp_path: Path) -> None:
    audio_path = tmp_path / "audio.mp3"
    captions_path = tmp_path / "captions.srt"
    _write_silent_mp3(audio_path, 1.0)
    captions_path.write_text(
        "1\n00:00:00,000 --> 00:00:00,950\nMarco: Prima frase.\n",
        encoding="utf-8",
    )
    report = validate_lesson_artifact(audio_path, captions_path)

    with pytest.raises(SyncValidationError, match="audioDurationMs must be an integer"):
        validate_report_metadata(report, {"audioDurationMs": True}, "manifest:test")


def test_bundler_selects_latest_validated_run(tmp_path: Path) -> None:
    from scripts.bundle_lessons import select_latest_validated_run

    lesson_dir = tmp_path / "2026-01-01_test"
    old_run = lesson_dir / "output" / "run_100000"
    new_run = lesson_dir / "output" / "run_110000"
    for run in (old_run, new_run):
        run.mkdir(parents=True)
        (run / "exercises.md").write_text("# Esercizi\n", encoding="utf-8")
        (run / "answers.md").write_text("# Risposte\n", encoding="utf-8")
        (run / "metadata.json").write_text("{}", encoding="utf-8")

    _write_silent_mp3(old_run / "audio.mp3", 1.0)
    (old_run / "captions.srt").write_text(
        "1\n00:00:00,000 --> 00:00:00,900\nMarco: Vecchio.\n",
        encoding="utf-8",
    )
    _write_silent_mp3(new_run / "audio.mp3", 1.0)
    (new_run / "captions.srt").write_text(
        "1\n00:00:00,000 --> 00:00:01,700\nMarco: Rotto.\n",
        encoding="utf-8",
    )

    with pytest.raises(SyncValidationError, match="run_110000"):
        select_latest_validated_run(lesson_dir)


def test_bundler_refuses_latest_incomplete_run_without_fallback(tmp_path: Path) -> None:
    from scripts.bundle_lessons import select_latest_validated_run

    lesson_dir = tmp_path / "2026-01-01_test"
    old_run = lesson_dir / "output" / "run_100000"
    new_run = lesson_dir / "output" / "run_110000"
    for run in (old_run, new_run):
        run.mkdir(parents=True)
    for name in ("exercises.md", "answers.md"):
        (old_run / name).write_text("# ok\n", encoding="utf-8")
    _write_silent_mp3(old_run / "audio.mp3", 1.0)
    (old_run / "captions.srt").write_text(
        "1\n00:00:00,000 --> 00:00:00,950\nMarco: Vecchio.\n",
        encoding="utf-8",
    )
    (old_run / "metadata.json").write_text("{}", encoding="utf-8")
    _write_silent_mp3(new_run / "audio.mp3", 1.0)

    with pytest.raises(SyncValidationError, match="latest output run is incomplete"):
        select_latest_validated_run(lesson_dir)


def test_bundler_uses_mtime_for_latest_run(tmp_path: Path) -> None:
    from scripts.bundle_lessons import select_latest_validated_run

    lesson_dir = tmp_path / "2026-01-01_test"
    old_run = lesson_dir / "output" / "run_235900"
    new_run = lesson_dir / "output" / "run_000100"
    for run in (old_run, new_run):
        run.mkdir(parents=True)
    for name in ("exercises.md", "answers.md", "metadata.json"):
        (old_run / name).write_text("{}", encoding="utf-8")
    _write_silent_mp3(old_run / "audio.mp3", 1.0)
    (old_run / "captions.srt").write_text(
        "1\n00:00:00,000 --> 00:00:00,950\nMarco: Vecchio.\n",
        encoding="utf-8",
    )
    _write_silent_mp3(new_run / "audio.mp3", 1.0)

    with pytest.raises(SyncValidationError, match="run_000100"):
        select_latest_validated_run(lesson_dir)


def test_bundler_prefers_metadata_timestamp_over_run_name(tmp_path: Path) -> None:
    from scripts.bundle_lessons import select_latest_validated_run

    lesson_dir = tmp_path / "2026-01-01_test"
    old_run = lesson_dir / "output" / "run_235900"
    new_run = lesson_dir / "output" / "run_000100"
    for run in (old_run, new_run):
        run.mkdir(parents=True)
        for name in ("exercises.md", "answers.md"):
            (run / name).write_text("# ok\n", encoding="utf-8")
        _write_silent_mp3(run / "audio.mp3", 1.0)
        (run / "captions.srt").write_text(
            "1\n00:00:00,000 --> 00:00:00,950\nMarco: Ciao.\n",
            encoding="utf-8",
        )
        report = validate_lesson_artifact(run / "audio.mp3", run / "captions.srt")
        metadata = report_to_metadata(report)
        metadata["total_duration_seconds"] = report.audio_duration_ms / 1000.0
        metadata["timestamp"] = (
            "2026-01-01T23:59:00"
            if run == old_run
            else "2026-01-02T00:01:00"
        )
        (run / "metadata.json").write_text(
            json.dumps(metadata),
            encoding="utf-8",
        )

    selected_run, _ = select_latest_validated_run(lesson_dir)

    assert selected_run == new_run


def test_bundler_refuses_corrupt_metadata(tmp_path: Path) -> None:
    from scripts.bundle_lessons import select_latest_validated_run

    lesson_dir = tmp_path / "2026-01-01_test"
    run_dir = lesson_dir / "output" / "run_100000"
    run_dir.mkdir(parents=True)
    for name in ("exercises.md", "answers.md"):
        (run_dir / name).write_text("# ok\n", encoding="utf-8")
    _write_silent_mp3(run_dir / "audio.mp3", 1.0)
    (run_dir / "captions.srt").write_text(
        "1\n00:00:00,000 --> 00:00:00,950\nMarco: Rotto.\n",
        encoding="utf-8",
    )
    (run_dir / "metadata.json").write_text("{not json", encoding="utf-8")

    with pytest.raises(SyncValidationError, match="invalid JSON"):
        select_latest_validated_run(lesson_dir)


def test_sync_cli_fails_on_missing_captions(tmp_path: Path) -> None:
    audio_path = tmp_path / "audio.mp3"
    _write_silent_mp3(audio_path, 1.0)

    result = subprocess.run(
        ["python", "scripts/validate_lesson_sync.py", str(tmp_path)],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
    )

    assert result.returncode == 1
    assert "missing captions.srt" in result.stdout


def test_sync_cli_fails_on_nonexistent_path(tmp_path: Path) -> None:
    result = subprocess.run(
        ["python", "scripts/validate_lesson_sync.py", str(tmp_path / "missing")],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
    )

    assert result.returncode == 1
    assert "path does not exist" in result.stdout


def test_app_manifest_rejects_audio_paths_outside_asset_root(tmp_path: Path) -> None:
    app_assets_dir = tmp_path / "assets"
    app_assets_dir.mkdir()
    (app_assets_dir / "lessons.json").write_text(
        "["
        "{"
        '"id": "escape",'
        '"audioPath": "../outside/audio.mp3",'
        '"captions": "1\\n00:00:00,000 --> 00:00:00,500\\nMarco: Ciao.\\n"'
        "}"
        "]",
        encoding="utf-8",
    )

    with pytest.raises(SyncValidationError, match="escapes asset root"):
        validate_app_manifest(app_assets_dir)


def test_app_manifest_requires_sync_metadata(tmp_path: Path) -> None:
    app_assets_dir = tmp_path / "assets"
    lesson_dir = app_assets_dir / "lesson"
    lesson_dir.mkdir(parents=True)
    _write_silent_mp3(lesson_dir / "audio.mp3", 1.0)
    (app_assets_dir / "lessons.json").write_text(
        "["
        "{"
        '"id": "lesson",'
        '"audioPath": "lesson/audio.mp3",'
        '"captions": "1\\n00:00:00,000 --> 00:00:00,950\\nMarco: Ciao.\\n"'
        "}"
        "]",
        encoding="utf-8",
    )

    with pytest.raises(SyncValidationError, match="missing required sync metadata"):
        validate_app_manifest(app_assets_dir)
