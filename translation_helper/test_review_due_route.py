"""Tests for /review/due request contracts."""

import json

import server

AUTH_HEADERS = {"X-API-Key": "test-key"}


def _install_srs(monkeypatch, tmp_path, store):
    srs_path = tmp_path / "srs_vocab.json"
    srs_path.write_text(json.dumps(store), encoding="utf-8")
    monkeypatch.setattr(server, "SRS_VOCAB_FILE", str(srs_path))
    monkeypatch.setattr(server, "LESSON_API_KEY", "test-key")


def _entry(key, *, review_count=0, next_review_at="2026-01-01T00:00:00+00:00"):
    return {
        "canonical_key": key,
        "translation": key,
        "priority": "B1_CORE",
        "b1_category": "work_and_study",
        "review_count": review_count,
        "next_review_at": next_review_at,
        "tags": [],
    }


def test_review_due_route_honors_limit_and_new_floor(monkeypatch, tmp_path):
    store = {
        f"review-{idx:02d}": _entry(
            f"review-{idx:02d}",
            review_count=3,
            next_review_at=f"2026-01-01T00:{idx:02d}:00+00:00",
        )
        for idx in range(30)
    }
    store.update(
        {
            f"new-{idx:02d}": _entry(
                f"new-{idx:02d}",
                review_count=0,
                next_review_at=f"2026-01-02T00:{idx:02d}:00+00:00",
            )
            for idx in range(10)
        }
    )
    _install_srs(monkeypatch, tmp_path, store)

    resp = server.app.test_client().get(
        "/review/due?limit=20&min_new=5&b1_priorities=B1_CORE",
        headers=AUTH_HEADERS,
    )
    body = resp.get_json()

    assert resp.status_code == 200
    assert body["count"] == 20
    assert sum(1 for word in body["words"] if word["review_count"] == 0) == 5


def test_review_due_route_rejects_malformed_numeric_params(monkeypatch, tmp_path):
    _install_srs(monkeypatch, tmp_path, {"ciao": _entry("ciao")})

    client = server.app.test_client()
    for query in [
        "limit=nan",
        "limit=true",
        "limit=1.5",
        "limit=",
        "min_new=nan",
        "min_new=true",
        "min_new=1.5",
        "min_new=",
    ]:
        resp = client.get(
            f"/review/due?{query}&b1_priorities=B1_CORE",
            headers=AUTH_HEADERS,
        )
        body = resp.get_json()

        assert resp.status_code == 400
        assert "must be an integer" in body["error"]
