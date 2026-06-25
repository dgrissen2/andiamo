"""/lessons/generate forwards the global include-tags filter to generation."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
import server
from server import app


@pytest.fixture
def generate_env(tmp_path, monkeypatch) -> Iterator[None]:
    monkeypatch.setattr(server, "SAVED_VOCAB_FILE", str(tmp_path / "saved_vocab.json"))
    monkeypatch.setattr(server, "SRS_VOCAB_FILE", str(tmp_path / "srs_vocab.json"))
    monkeypatch.setattr(server, "LESSON_API_KEY", "test-key")
    jobs_dir = tmp_path / "jobs"
    jobs_dir.mkdir()
    monkeypatch.setattr(server, "JOBS_DIR", str(jobs_dir))
    yield


class _FakeThread:
    """Captures the target args without running the generation pipeline."""

    captured: dict = {}

    def __init__(self, target=None, args=(), daemon=None):
        _FakeThread.captured = {"target": target, "args": args}

    def start(self):  # no-op: do not run real generation
        pass


def _post(include_tags):
    body = {"topic": "ordering coffee"}
    if include_tags is not None:
        body["include_tags"] = include_tags
    return app.test_client().post(
        "/lessons/generate", json=body, headers={"X-API-Key": "test-key"}
    )


def test_generate_forwards_include_tags(generate_env, monkeypatch):
    monkeypatch.setattr(server.threading, "Thread", _FakeThread)

    resp = _post(["B1", "verb"])

    assert resp.status_code == 202
    # include_tags is the final positional arg to _run_generation, normalized.
    include_tags = _FakeThread.captured["args"][-1]
    assert include_tags == ["b1", "verb"]


def test_generate_without_include_tags_yields_empty_filter(generate_env, monkeypatch):
    monkeypatch.setattr(server.threading, "Thread", _FakeThread)

    resp = _post(None)

    assert resp.status_code == 202
    assert _FakeThread.captured["args"][-1] == []
