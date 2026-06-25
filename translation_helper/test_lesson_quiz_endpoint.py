"""Tests for the lazy, cached /lessons/<id>/quiz endpoint."""

from __future__ import annotations

import json
import os
from collections.abc import Iterator

import pytest
import server
from server import app

LESSON_ID = "2026-06-02_daily-life-ab12cd"


@pytest.fixture
def lessons_env(tmp_path, monkeypatch) -> Iterator[str]:
    lessons_dir = tmp_path / "lessons"
    lessons_dir.mkdir()
    monkeypatch.setattr(server, "LESSONS_DIR", str(lessons_dir))
    monkeypatch.setattr(server, "LESSON_API_KEY", "test-key")
    lesson_dir = lessons_dir / LESSON_ID
    lesson_dir.mkdir()
    (lesson_dir / "meta.json").write_text(
        json.dumps(
            {
                "id": LESSON_ID,
                "title": "Daily Life",
                "dialogue": [{"speaker": "Giulia", "spoken_text": "Ciao, come stai?"}],
            }
        ),
        encoding="utf-8",
    )
    yield str(lesson_dir)


class _FakeThread:
    started = 0

    def __init__(self, target=None, args=(), daemon=None):
        self.target = target
        self.args = args

    def start(self):
        _FakeThread.started += 1  # capture only; do not run (keeps pending marker)


def _post(tenses=None, api_key="test-key"):
    body = {"tenses": tenses} if tenses is not None else {}
    headers = {"X-API-Key": api_key} if api_key is not None else {}
    return app.test_client().post(f"/lessons/{LESSON_ID}/quiz", json=body, headers=headers)


def test_requires_api_key(lessons_env):
    resp = _post(api_key=None)
    assert resp.status_code == 401


def test_cache_hit_returns_200(lessons_env):
    with open(os.path.join(lessons_env, "quiz.json"), "w", encoding="utf-8") as f:
        json.dump(
            {
                "schema_version": server.lesson_quiz_generator.QUIZ_SCHEMA_VERSION,
                "exercises": "# Esercizi",
                "answers": "# Risposte",
            },
            f,
        )

    resp = _post()
    assert resp.status_code == 200
    assert resp.get_json()["status"] == "ready"
    assert resp.get_json()["exercises"] == "# Esercizi"


def test_stale_cache_enqueues_regeneration(lessons_env, monkeypatch):
    with open(os.path.join(lessons_env, "quiz.json"), "w", encoding="utf-8") as f:
        json.dump({"exercises": "# old", "answers": "# old"}, f)
    _FakeThread.started = 0
    monkeypatch.setattr(server.threading, "Thread", _FakeThread)

    resp = _post(["passato prossimo"])

    assert resp.status_code == 202
    assert resp.get_json()["status"] == "pending"
    assert _FakeThread.started == 1
    assert not os.path.exists(os.path.join(lessons_env, "quiz.json"))


def test_cache_miss_enqueues_202_and_starts_one_job(lessons_env, monkeypatch):
    _FakeThread.started = 0
    monkeypatch.setattr(server.threading, "Thread", _FakeThread)

    resp = _post(["passato prossimo"])
    assert resp.status_code == 202
    assert resp.get_json()["status"] == "pending"
    assert _FakeThread.started == 1
    assert os.path.exists(os.path.join(lessons_env, server.QUIZ_PENDING_FILENAME))


def test_concurrent_triggers_dedupe_to_one_job(lessons_env, monkeypatch):
    _FakeThread.started = 0
    monkeypatch.setattr(server.threading, "Thread", _FakeThread)

    first = _post(["imperfetto"])  # first trigger claims the job
    # Second sees pending marker and exercises _claim_quiz_job's time check.
    second = _post(["imperfetto"])

    # Both must succeed (the second poll evaluates the stale-marker time check).
    assert first.status_code == 202
    assert second.status_code == 202
    assert _FakeThread.started == 1


def test_unknown_lesson_returns_404(lessons_env):
    resp = app.test_client().post(
        "/lessons/2026-01-01_nope-zzzzzz/quiz", json={}, headers={"X-API-Key": "test-key"}
    )
    assert resp.status_code == 404


def test_worker_writes_cache_and_clears_pending(lessons_env, monkeypatch):
    monkeypatch.setattr(
        server.lesson_quiz_generator,
        "generate_quiz",
        lambda title, dialogue, tenses: {"exercises": "# E", "answers": "# R"},
    )
    server._claim_quiz_job(LESSON_ID)
    server._run_quiz_generation(LESSON_ID, ["passato prossimo"])

    quiz_path = os.path.join(lessons_env, "quiz.json")
    assert os.path.isfile(quiz_path)
    with open(quiz_path, encoding="utf-8") as f:
        assert json.load(f)["exercises"] == "# E"
    assert not os.path.exists(os.path.join(lessons_env, server.QUIZ_PENDING_FILENAME))


def test_worker_failure_leaves_no_cache_and_clears_pending(lessons_env, monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("llm down")

    monkeypatch.setattr(server.lesson_quiz_generator, "generate_quiz", boom)
    server._claim_quiz_job(LESSON_ID)
    server._run_quiz_generation(LESSON_ID, [])

    # No fallback quiz written; pending cleared so the next request retries.
    assert not os.path.exists(os.path.join(lessons_env, "quiz.json"))
    assert not os.path.exists(os.path.join(lessons_env, server.QUIZ_PENDING_FILENAME))
