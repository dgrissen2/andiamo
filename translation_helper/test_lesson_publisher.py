from __future__ import annotations

import json

import pytest

import lesson_audio_sync
from lesson_audio_sync import CaptionCue
from lesson_publisher import finalize_lesson


def _cue() -> CaptionCue:
    return CaptionCue(
        index=1,
        line_id="line_001",
        dialogue_input_index=0,
        start_ms=0,
        end_ms=1000,
        text="Narrator: Ciao.",
    )


def test_finalize_lesson_writes_sync_aliases_and_commit_metadata(tmp_path, monkeypatch):
    monkeypatch.setattr(lesson_audio_sync, "probe_audio_duration_ms", lambda _data: 1000)

    finalize_lesson(
        lessons_dir=str(tmp_path),
        lesson_id="lesson-1",
        title="Lesson",
        audio_bytes=b"mp3",
        captions="1\n00:00:00,000 --> 00:00:01,000\nNarrator: Ciao.\n",
        dialogue=[{"line_id": "line_001", "speaker": "Narrator", "text": "Ciao."}],
        cues=[_cue()],
        tts_request_manifest={"source": "test"},
        quiz_payload={"schema_version": "test", "exercises": "", "answers": ""},
    )

    lesson_dir = tmp_path / "lesson-1"
    assert (lesson_dir / "audio.mp3").read_bytes() == b"mp3"
    with open(lesson_dir / "meta.json", encoding="utf-8") as f:
        meta = json.load(f)
    assert meta["audioDurationMs"] == meta["audio_duration_ms"] == 1000
    assert meta["captionSchemaVersion"] == "server_srt_sync_v1"


def test_finalize_lesson_rejects_reserved_extra_metadata(tmp_path, monkeypatch):
    monkeypatch.setattr(lesson_audio_sync, "probe_audio_duration_ms", lambda _data: 1000)

    with pytest.raises(ValueError, match="reserved keys"):
        finalize_lesson(
            lessons_dir=str(tmp_path),
            lesson_id="lesson-1",
            title="Lesson",
            audio_bytes=b"mp3",
            captions="1\n00:00:00,000 --> 00:00:01,000\nNarrator: Ciao.\n",
            dialogue=[{"line_id": "line_001", "speaker": "Narrator", "text": "Ciao."}],
            cues=[_cue()],
            tts_request_manifest={"source": "test"},
            extra_metadata={"audioSha256": "bad"},
        )
