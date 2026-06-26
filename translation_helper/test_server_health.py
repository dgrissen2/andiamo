"""Tests for server health payload."""

import cluster_precompute
import server
from server import app

AUTH_HEADERS = {"X-API-Key": "test-key"}


def test_health_includes_precompute_status(monkeypatch):
    monkeypatch.setattr(server, "LESSON_API_KEY", "test-key")
    client = app.test_client()
    response = client.get("/health", headers=AUTH_HEADERS)
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["status"] == "ok"
    assert "precompute" in payload
    assert "queue_depth" in payload["precompute"]
    assert "last_run_ts_ms" in payload["precompute"]
    assert "last_status" in payload["precompute"]


def test_health_redacts_precompute_failure(monkeypatch):
    monkeypatch.setattr(server, "LESSON_API_KEY", "test-key")

    def fail_health(_data_dir):
        raise RuntimeError("/home/example/sandbox/precompute.json failed")

    monkeypatch.setattr(cluster_precompute, "get_health", fail_health)

    client = app.test_client()
    response = client.get("/health", headers=AUTH_HEADERS)
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["status"] == "ok"
    assert payload["precompute"] == {
        "status": "unavailable",
        "error": server.PRECOMPUTE_HEALTH_ERROR,
        "queue_depth": None,
        "last_run_ts_ms": None,
        "last_status": "unavailable",
    }
    assert "/home/example/sandbox" not in str(payload)
