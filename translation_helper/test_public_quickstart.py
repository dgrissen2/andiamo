"""No-key public quickstart smoke tests.

These tests define the OSS baseline: a contributor can install dependencies and
verify local wiring without paying for provider API calls. Provider-backed
lesson, analysis, and audio generation still require explicit keys.
"""

from pathlib import Path

import pytest
import server
from server import app

ROOT = Path(__file__).resolve().parents[1]
LOCAL_AUTH_HEADERS = {"X-API-Key": "test-key"}


def test_public_env_examples_are_localhost_and_keyless():
    root_env = ROOT / ".env.example"
    backend_env = ROOT / "translation_helper" / ".env.example"

    assert root_env.exists()
    assert not backend_env.exists()

    root_text = root_env.read_text(encoding="utf-8")

    assert "http://localhost:8080" in root_text
    for key in (
        "ANDIAMO_SERVER_URL=",
        "ANDIAMO_SERVER_PASSCODE=",
        "EXPO_PUBLIC_ANDIAMO_SERVER_URL=",
        "EXPO_PUBLIC_ANDIAMO_SERVER_PASSCODE=",
        "DATA_DIR=",
        "ANDIAMO_FLY_APP_NAME=",
        "ANDIAMO_FLY_REGION=",
        "ANDIAMO_FLY_VOLUME_NAME=",
        "ANDIAMO_FLY_VOLUME_SIZE=",
        "ANDIAMO_IOS_DEVICE=",
        "ANDIAMO_IOS_CONFIGURATION=",
        "OPENAI_API_KEY=",
        "GROQ_API_KEY=",
        "ELEVENLABS_API_KEY=",
    ):
        assert key in root_text


def test_public_guided_deploy_scripts_are_available_and_executable():
    for relative_path in (
        "scripts/deploy_andiamo_interactive.sh",
        "translation_helper/deploy.sh",
        "app/deploy.sh",
    ):
        path = ROOT / relative_path

        assert path.exists()
        assert path.stat().st_mode & 0o111


def test_local_health_route_does_not_require_paid_provider_keys(monkeypatch):
    for key in ("OPENAI_API_KEY", "GROQ_API_KEY", "ELEVENLABS_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(server, "LESSON_API_KEY", "test-key")

    response = app.test_client().get("/health", headers=LOCAL_AUTH_HEADERS)

    assert response.status_code == 200
    assert response.get_json()["status"] == "ok"


@pytest.mark.parametrize(
    ("path", "expected_text"),
    [
        ("/capture", b"Rapid capture"),
        ("/console", b"Vocabulary library"),
        ("/conjugation", b"Conjugation drill"),
    ],
)
def test_local_web_tools_are_served_without_paid_provider_keys(monkeypatch, path, expected_text):
    for key in ("OPENAI_API_KEY", "GROQ_API_KEY", "ELEVENLABS_API_KEY"):
        monkeypatch.delenv(key, raising=False)

    response = app.test_client().get(path)

    assert response.status_code == 200
    assert expected_text in response.data


def test_paid_llm_provider_fails_closed_without_key(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setattr(server, "_groq_client", None)

    with pytest.raises(RuntimeError, match="GROQ_API_KEY"):
        server._get_groq_client()
