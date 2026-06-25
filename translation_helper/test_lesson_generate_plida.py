from __future__ import annotations

from collections.abc import Iterator

import pytest
import server
from server import app

AUTH_HEADERS = {"X-API-Key": "test-key"}


@pytest.fixture
def generate_env(tmp_path, monkeypatch) -> Iterator[None]:
    monkeypatch.setattr(server, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(server, "SAVED_VOCAB_FILE", str(tmp_path / "saved_vocab.json"))
    monkeypatch.setattr(server, "SRS_VOCAB_FILE", str(tmp_path / "srs_vocab.json"))
    monkeypatch.setattr(server, "LESSON_API_KEY", "test-key")
    lessons_dir = tmp_path / "lessons"
    lessons_dir.mkdir()
    jobs_dir = tmp_path / "jobs"
    jobs_dir.mkdir()
    monkeypatch.setattr(server, "LESSONS_DIR", str(lessons_dir))
    monkeypatch.setattr(server, "JOBS_DIR", str(jobs_dir))
    yield


class _FakeThread:
    captured: dict = {}

    def __init__(self, target=None, args=(), daemon=None):
        _FakeThread.captured = {"target": target, "args": args}

    def start(self):
        pass


def test_plida_categories_endpoint_returns_safe_parent_metadata(monkeypatch):
    monkeypatch.setattr(server, "LESSON_API_KEY", "test-key")
    response = app.test_client().get(
        "/lessons/plida-scenario-categories",
        headers=AUTH_HEADERS,
    )

    assert response.status_code == 200
    first = response.get_json()["categories"][0]
    assert first["category_id"]
    assert first["label"]
    assert "subcategory_count" in first
    assert "scenario_prompt" not in first
    assert "subcategories" not in first


def test_generate_from_plida_category_without_topic(generate_env, monkeypatch):
    monkeypatch.setattr(server.threading, "Thread", _FakeThread)

    response = app.test_client().post(
        "/lessons/generate",
        json={"plida_scenario_category_id": "telephone_calls"},
        headers=AUTH_HEADERS,
    )

    assert response.status_code == 202
    args = _FakeThread.captured["args"]
    assert args[1].startswith("Telephone calls: ")
    assert "PLIDA B1 listening scenario seed" in args[2]
    assert len(args[2]) > 500
    assert args[-2]["category_id"] == "telephone_calls"
    assert args[-1] == []

    job_id = response.get_json()["job_id"]
    job = app.test_client().get(
        f"/lessons/generate/{job_id}",
        headers=AUTH_HEADERS,
    ).get_json()
    assert job["topic"].startswith("Telephone calls: ")
    assert job["plida_scenario_seed"]["category_id"] == "telephone_calls"


def test_generate_rejects_invalid_plida_category(generate_env, monkeypatch):
    monkeypatch.setattr(server.threading, "Thread", _FakeThread)

    response = app.test_client().post(
        "/lessons/generate",
        json={"plida_scenario_category_id": "unknown"},
        headers=AUTH_HEADERS,
    )

    assert response.status_code == 400
    assert "Unknown PLIDA scenario category" in response.get_json()["error"]


def test_generation_error_job_retains_plida_metadata(generate_env, monkeypatch):
    seed = {
        "category_id": "telephone_calls",
        "subcategory_id": "telephone_calls.change_appointment",
    }

    def fake_generate_lesson(**kwargs):
        kwargs["update_status"]("generating_content", "Starting")
        raise RuntimeError("boom")

    monkeypatch.setattr(server.lesson_generator, "generate_lesson", fake_generate_lesson)

    server._run_generation(
        "job-plida-error",
        "Telephone calls: Change an appointment",
        "PLIDA description",
        "B1 level",
        ["Genevra", "Danilo"],
        0,
        "2026-06-04T00:00:00+00:00",
        plida_scenario_seed=seed,
    )

    response = app.test_client().get(
        "/lessons/generate/job-plida-error",
        headers=AUTH_HEADERS,
    )
    payload = response.get_json()
    assert payload["status"] == "error"
    assert payload["topic"] == "Telephone calls: Change an appointment"
    assert payload["plida_scenario_seed"] == seed
    assert payload["diagnostic"] == {
        "failed_stage": "generating_content",
        "exception_type": "RuntimeError",
        "exception_message": "boom",
    }
