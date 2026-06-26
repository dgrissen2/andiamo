from __future__ import annotations

import hashlib
import io
import json
from collections.abc import Iterator

import pytest

import audio_importer
import lesson_audio_sync
import lesson_quiz_generator
import server
from server import app

AUTH_HEADERS = {"X-API-Key": "test-key"}


@pytest.fixture
def import_env(tmp_path, monkeypatch) -> Iterator[None]:
    lessons_dir = tmp_path / "lessons"
    jobs_dir = tmp_path / "jobs"
    lessons_dir.mkdir()
    jobs_dir.mkdir()
    monkeypatch.setattr(server, "LESSON_API_KEY", "test-key")
    monkeypatch.setattr(server, "LESSONS_DIR", str(lessons_dir))
    monkeypatch.setattr(server, "JOBS_DIR", str(jobs_dir))
    yield


class _FakeThread:
    captured: dict = {}

    def __init__(self, target=None, args=(), daemon=None):
        _FakeThread.captured = {"target": target, "args": args, "daemon": daemon}

    def start(self):
        pass


def _metadata(**overrides):
    payload = {
        "title": "Radio Locale",
        "speaker_count": 1,
        "source_label": "third-party audio",
        "quiz_tenses": ["passato prossimo"],
    }
    payload.update(overrides)
    return payload


def test_import_audio_endpoint_queues_job(import_env, monkeypatch):
    monkeypatch.setattr(server.threading, "Thread", _FakeThread)

    response = app.test_client().post(
        "/lessons/import-audio",
        data={
            "metadata": json.dumps(_metadata()),
            "audio": (io.BytesIO(b"audio"), "radio.mp3"),
        },
        headers=AUTH_HEADERS,
    )

    assert response.status_code == 202
    job_id = response.get_json()["job_id"]
    assert _FakeThread.captured["target"] == server._run_audio_import
    assert _FakeThread.captured["args"][1]["title"] == "Radio Locale"
    assert _FakeThread.captured["args"][2] == b"audio"
    assert _FakeThread.captured["args"][3] == "radio.mp3"
    assert _FakeThread.captured["args"][4] == "audio/mpeg"

    status = app.test_client().get(
        f"/lessons/import-audio/{job_id}",
        headers=AUTH_HEADERS,
    ).get_json()
    assert status["status"] == "pending"
    assert status["topic"] == "Radio Locale"


def test_import_audio_endpoint_queues_source_url_job(import_env, monkeypatch):
    monkeypatch.setattr(server.threading, "Thread", _FakeThread)

    response = app.test_client().post(
        "/lessons/import-audio",
        data={
            "metadata": json.dumps(
                _metadata(source_url="https://example.com/podcast/feed.xml")
            ),
        },
        headers=AUTH_HEADERS,
    )

    assert response.status_code == 202
    assert _FakeThread.captured["target"] == server._run_audio_import
    assert _FakeThread.captured["args"][1]["source_url"] == (
        "https://example.com/podcast/feed.xml"
    )
    assert _FakeThread.captured["args"][2] is None
    assert _FakeThread.captured["args"][3] == "podcast.mp3"
    assert _FakeThread.captured["args"][4] == "audio/mpeg"


def test_import_rejects_multi_speaker_without_diarization(import_env):
    metadata = audio_importer.normalize_import_metadata(
        json.dumps(_metadata(speaker_count=2))
    )

    with pytest.raises(audio_importer.AudioImportError, match="Speaker separation"):
        audio_importer.import_audio_lesson(
            audio_bytes=b"audio",
            filename="radio.mp3",
            mime_type="audio/mpeg",
            metadata=metadata,
            lessons_dir=server.LESSONS_DIR,
        )


def test_import_audio_lesson_publishes_contract_and_quiz(import_env, monkeypatch):
    monkeypatch.setattr(audio_importer, "normalize_audio_to_mp3", lambda _data, _ext: b"mp3")
    monkeypatch.setattr(audio_importer, "probe_audio_duration_ms", lambda _data: 1000)
    monkeypatch.setattr(lesson_audio_sync, "probe_audio_duration_ms", lambda _data: 1000)
    metadata = audio_importer.normalize_import_metadata(
        json.dumps(_metadata(source_url="https://example.com/radio.mp3"))
    )

    lesson_id = audio_importer.import_audio_lesson(
        audio_bytes=b"audio",
        filename="radio.mp3",
        mime_type="audio/mpeg",
        metadata=metadata,
        lessons_dir=server.LESSONS_DIR,
        transcribe_fn=lambda _path: {
            "text": "Ciao a tutti.",
            "segments": [{"start": 0, "end": 0.8, "text": "Ciao a tutti."}],
        },
        quiz_fn=lambda title, dialogue, tenses: {
            "schema_version": lesson_quiz_generator.QUIZ_SCHEMA_VERSION,
            "exercises": "# E",
            "answers": "# A",
            "title": title,
            "tenses": tenses,
            "lines": len(dialogue),
        },
    )

    lesson_dir = server.os.path.join(server.LESSONS_DIR, lesson_id)
    with open(server.os.path.join(lesson_dir, "meta.json"), encoding="utf-8") as f:
        meta = json.load(f)
    with open(server.os.path.join(lesson_dir, "quiz.json"), encoding="utf-8") as f:
        quiz = json.load(f)

    assert meta["source"] == "audio_import"
    assert meta["captionSchemaVersion"] == "server_srt_sync_v1"
    assert meta["source_url"] == "https://example.com/radio.mp3"
    assert meta["audioDurationMs"] == 1000
    assert meta["lastCaptionEndMs"] == 1000
    assert meta["audioSha256"] == hashlib.sha256(b"mp3").hexdigest()
    assert "Narrator: Ciao a tutti." in meta["captions"]
    assert quiz["schema_version"] == lesson_quiz_generator.QUIZ_SCHEMA_VERSION
    assert quiz["tenses"] == ["passato prossimo"]


def test_import_audio_url_job_fetches_before_import(import_env, monkeypatch):
    captured: dict = {}

    monkeypatch.setattr(
        server.audio_importer,
        "fetch_audio_from_url",
        lambda source_url: (b"fetched-audio", "episode.mp3", "audio/mpeg"),
    )

    def fake_import_audio_lesson(**kwargs):
        captured.update(kwargs)
        return "lesson-from-url"

    monkeypatch.setattr(server.audio_importer, "import_audio_lesson", fake_import_audio_lesson)

    server._run_audio_import(
        "job-url",
        audio_importer.normalize_import_metadata(
            json.dumps(_metadata(source_url="https://example.com/feed.xml"))
        ),
        None,
        "podcast.mp3",
        "audio/mpeg",
        "2026-06-17T00:00:00+00:00",
    )

    assert captured["audio_bytes"] == b"fetched-audio"
    assert captured["filename"] == "episode.mp3"
    assert captured["mime_type"] == "audio/mpeg"
    status = app.test_client().get(
        "/lessons/import-audio/job-url",
        headers=AUTH_HEADERS,
    ).get_json()
    assert status["status"] == "complete"
    assert status["lesson_id"] == "lesson-from-url"


class _FakeResponse:
    def __init__(self, url: str, content_type: str, body: bytes):
        self.url = url
        self.headers = {
            "Content-Type": content_type,
            "Content-Length": str(len(body)),
        }
        self.status_code = 200
        self.is_redirect = False
        self.is_permanent_redirect = False
        self._body = body
        self.closed = False

    def iter_content(self, chunk_size: int):
        del chunk_size
        yield self._body

    def close(self):
        self.closed = True


class _RedirectResponse:
    def __init__(self, url: str, location: str):
        self.url = url
        self.headers = {"Location": location}
        self.status_code = 302
        self.is_redirect = True
        self.is_permanent_redirect = False
        self.closed = False

    def close(self):
        self.closed = True


def _fake_getaddrinfo(hostname, _port):
    if hostname in {"example.com", "cdn.example.com"}:
        return [(audio_importer.socket.AF_INET, None, None, None, ("93.184.216.34", 0))]
    if hostname in {"127.0.0.1", "localhost"}:
        return [(audio_importer.socket.AF_INET, None, None, None, ("127.0.0.1", 0))]
    raise audio_importer.socket.gaierror()


def test_fetch_audio_from_url_uses_first_rss_enclosure(monkeypatch):
    responses = [
        _FakeResponse(
            "https://example.com/feed.xml",
            "application/rss+xml",
            b"""
            <rss><channel><item>
              <enclosure url="https://cdn.example.com/episode.mp3" type="audio/mpeg" />
            </item></channel></rss>
            """,
        ),
        _FakeResponse("https://cdn.example.com/episode.mp3", "audio/mpeg", b"audio"),
    ]

    monkeypatch.setattr(audio_importer, "_request_public_url", lambda _url: responses.pop(0))

    audio_bytes, filename, mime_type = audio_importer.fetch_audio_from_url(
        "https://example.com/feed.xml"
    )

    assert audio_bytes == b"audio"
    assert filename == "episode.mp3"
    assert mime_type == "audio/mpeg"


def test_audio_url_redirect_to_private_host_is_rejected(monkeypatch):
    redirects = [
        _RedirectResponse(
            "https://example.com/feed.xml",
            "http://127.0.0.1/private.mp3",
        )
    ]
    monkeypatch.setattr(audio_importer.socket, "getaddrinfo", _fake_getaddrinfo)
    monkeypatch.setattr(audio_importer.requests, "get", lambda *_args, **_kwargs: redirects.pop(0))

    with pytest.raises(audio_importer.AudioImportError, match="host is not allowed"):
        audio_importer._request_public_url("https://example.com/feed.xml")


def test_audio_descriptor_link_to_private_host_is_rejected(monkeypatch):
    responses = [
        _FakeResponse(
            "https://example.com/feed.xml",
            "application/rss+xml",
            b"""
            <rss><channel><item>
              <enclosure url="http://127.0.0.1/private.mp3" type="audio/mpeg" />
            </item></channel></rss>
            """,
        )
    ]
    monkeypatch.setattr(audio_importer.socket, "getaddrinfo", _fake_getaddrinfo)
    monkeypatch.setattr(audio_importer.requests, "get", lambda *_args, **_kwargs: responses.pop(0))

    with pytest.raises(audio_importer.AudioImportError, match="host is not allowed"):
        audio_importer.fetch_audio_from_url("https://example.com/feed.xml")


def test_extract_audio_from_download_anchor():
    document = """
    <html>
      <body>
        <a href="/not-audio">Episode page</a>
        <a href="https://cdn.example.com/episode.m4a?token=abc&amp;download=1" download>
          Download file
        </a>
      </body>
    </html>
    """

    audio_url = audio_importer._extract_audio_url(document, "https://example.com/episode")

    assert audio_url == "https://cdn.example.com/episode.m4a?token=abc&download=1"


def test_podcast_url_validation_rejects_local_hosts():
    with pytest.raises(audio_importer.AudioImportError, match="http or https"):
        audio_importer._validate_public_url("file:///tmp/audio.mp3")

    with pytest.raises(audio_importer.AudioImportError, match="host is not allowed"):
        audio_importer._validate_public_url("http://localhost/audio.mp3")


def test_caption_split_preserves_long_run_on_text():
    text = " ".join(f"parola{i}" for i in range(120))

    chunks = audio_importer._split_caption_text(text, max_chars=80)

    assert all(len(chunk) <= 80 for chunk in chunks)
    assert "parola119" in " ".join(chunks)


def test_audio_import_job_errors_are_redacted(import_env, monkeypatch):
    monkeypatch.setattr(
        server.audio_importer,
        "import_audio_lesson",
        lambda **_kwargs: (_ for _ in ()).throw(
            RuntimeError("/data/lessons/private/audio.wav failed")
        ),
    )

    server._run_audio_import(
        "job-import-error",
        audio_importer.normalize_import_metadata(json.dumps(_metadata())),
        b"audio",
        "radio.mp3",
        "audio/mpeg",
        "2026-06-17T00:00:00+00:00",
    )

    response = app.test_client().get(
        "/lessons/import-audio/job-import-error",
        headers=AUTH_HEADERS,
    )
    payload = response.get_json()
    assert payload["status"] == "error"
    assert payload["error"] == audio_importer.PUBLIC_IMPORT_ERROR
    assert payload["diagnostic"]["exception_message"] == "<redacted-path> failed"
