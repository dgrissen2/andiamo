from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest


MODULE_PATH = Path(__file__).with_name("sync_local_srs_to_fly.py")
SPEC = importlib.util.spec_from_file_location("sync_local_srs_to_fly", MODULE_PATH)
assert SPEC and SPEC.loader
sync_tool = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(sync_tool)


def test_diff_reports_missing_on_fly_and_existing_words():
    local = {
        "ciao": {"canonical_key": "ciao", "translation": "hello"},
        "bagaglio": {"canonical_key": "bagaglio", "translation": "luggage"},
    }
    server = [{"canonical_key": "ciao"}]

    diff = sync_tool.diff_local_to_server(local, server)
    summary = sync_tool.summarize(diff)

    assert summary["missing_on_fly"] == ["bagaglio"]
    assert summary["already_on_fly"] == ["ciao"]
    assert summary["missing_on_fly_count"] == 1


def test_build_save_payload_uses_missing_only_and_embeds_snapshot():
    entry = {
        "canonical_key": "il bagaglio",
        "original_texts": ["il bagaglio"],
        "translation": "the luggage",
        "example_sentence": "Ho perso il bagaglio.",
        "example_translation": "I lost the luggage.",
        "tags": ["travel"],
        "notes": [{"text": "airport word", "added_at": "2026-05-01T00:00:00+00:00"}],
        "lookup_count": 4,
    }

    payload = sync_tool.build_save_payload(entry)

    assert payload["sync_mode"] == "missing_only"
    assert payload["original_text"] == "il bagaglio"
    assert payload["translation"] == "the luggage"
    assert payload["tags"] == ["travel"]
    assert payload["user_note"] == "airport word"
    assert payload["srs_snapshot"] == entry


def test_load_local_store_rejects_non_object(tmp_path):
    path = tmp_path / "srs_vocab.json"
    path.write_text(json.dumps([]), encoding="utf-8")

    with pytest.raises(ValueError, match="must contain an SRS object"):
        sync_tool.load_local_store(path)


def test_apply_missing_entries_posts_to_save_with_api_key(monkeypatch, tmp_path):
    calls = []

    class FakeResponse:
        ok = True
        status_code = 200
        text = "{}"

        def json(self):
            return {"status": "saved", "srs": {"canonical_key": "ciao"}}

        def raise_for_status(self):
            return None

    class FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def post(self, endpoint, *, headers, json, timeout):
            calls.append(
                {
                    "endpoint": endpoint,
                    "headers": headers,
                    "json": json,
                    "timeout": timeout,
                }
            )
            return FakeResponse()

    monkeypatch.setattr(sync_tool.requests, "Session", FakeSession)

    result = sync_tool.apply_missing_entries(
        server_base="https://example.test",
        api_key="secret",
        entries=[{"canonical_key": "ciao", "original_texts": ["ciao"], "translation": "hello"}],
        log_path=tmp_path / "apply.jsonl",
    )

    assert result["applied"] == ["ciao"]
    assert not result["failed"]
    assert calls[0]["endpoint"] == "https://example.test/save"
    assert calls[0]["headers"]["X-API-Key"] == "secret"
    assert calls[0]["json"]["sync_mode"] == "missing_only"
    assert (tmp_path / "apply.jsonl").exists()
