"""Tests for lesson content generation OpenAI request configuration."""

import json

import lesson_generator
import pytest


def _lesson_payload():
    return {
        "dialogue": [{"speaker": "Genevra", "text": "Ciao."}],
        "exercises": "# Esercizi\n\n## Esercizio 1: Comprensione\n",
        "answers": "# Risposte\n\n## Esercizio 1: Comprensione\n",
    }


def test_generate_content_uses_structured_json_without_web_search(monkeypatch, tmp_path):
    captured = {}

    class FakeResponses:
        def create(self, **kwargs):
            captured.update(kwargs)
            return type(
                "FakeResponse",
                (),
                {"output_text": json.dumps(_lesson_payload())},
            )()

    class FakeOpenAI:
        def __init__(self):
            self.responses = FakeResponses()

    monkeypatch.setattr(lesson_generator, "OpenAI", FakeOpenAI)

    lesson_generator.generate_content(
        topic="comprare mobili per casa",
        description="",
        level_instructions="B1",
        speaker_names=["Genevra", "Danilo"],
        saved_vocab_file=str(tmp_path / "saved_vocab.json"),
        vocab_days=0,
    )

    assert "tools" not in captured
    assert "tool_choice" not in captured
    assert captured["text"] == {"format": {"type": "json_object"}}
    assert "current topics" in captured["instructions"]
    assert "do not invent facts that were not confirmed" in captured["instructions"]
    assert "ci" in captured["instructions"]
    assert "ne" in captured["instructions"]
    assert "trapassato prossimo" in captured["instructions"]
    assert "futuro anteriore" in captured["instructions"]
    assert "red-herring phrases" in captured["instructions"]
    assert "obviously silly options" in captured["instructions"]


def test_generate_content_makes_web_search_available_for_current_topics(
    monkeypatch,
    tmp_path,
):
    captured = {}

    class FakeResponses:
        def create(self, **kwargs):
            captured.update(kwargs)
            return type(
                "FakeResponse",
                (),
                {
                    "output_text": "",
                    "output": [
                        type("FakeWebSearchCall", (), {"type": "web_search_call"})(),
                        type(
                            "FakeFunctionCall",
                            (),
                            {
                                "type": "function_call",
                                "name": "emit_lesson",
                                "arguments": json.dumps(_lesson_payload()),
                            },
                        )(),
                    ],
                },
            )()

    class FakeOpenAI:
        def __init__(self):
            self.responses = FakeResponses()

    monkeypatch.setattr(lesson_generator, "OpenAI", FakeOpenAI)

    content = lesson_generator.generate_content(
        topic="June 1 2026 News in Italy",
        description="",
        level_instructions="B1",
        speaker_names=["Genevra", "Danilo"],
        saved_vocab_file=str(tmp_path / "saved_vocab.json"),
        vocab_days=0,
    )

    assert content["dialogue"][0]["text"] == "Ciao."
    assert "text" not in captured
    assert captured["tools"][0] == {"type": "web_search"}
    assert captured["tools"][1]["name"] == "emit_lesson"
    assert captured["tools"][1]["strict"] is True
    assert captured["tool_choice"] == "auto"
    assert "call emit_lesson" in captured["instructions"]


def test_generate_content_retries_when_required_field_missing(monkeypatch, tmp_path):
    """A single malformed completion should be retried, not fail the whole job."""
    calls = {"n": 0}
    missing_answers = {
        "dialogue": [{"speaker": "Genevra", "text": "Ciao."}],
        "exercises": "# Esercizi\n",
    }

    class FakeResponses:
        def create(self, **kwargs):
            calls["n"] += 1
            payload = missing_answers if calls["n"] == 1 else _lesson_payload()
            return type("FakeResponse", (), {"output_text": json.dumps(payload)})()

    class FakeOpenAI:
        def __init__(self):
            self.responses = FakeResponses()

    monkeypatch.setattr(lesson_generator, "OpenAI", FakeOpenAI)

    content = lesson_generator.generate_content(
        topic="comprare mobili per casa",
        description="",
        level_instructions="B1",
        speaker_names=["Genevra", "Danilo"],
        saved_vocab_file=str(tmp_path / "saved_vocab.json"),
        vocab_days=0,
    )

    assert calls["n"] == 2
    assert content["answers"].startswith("# Risposte")


def test_generate_content_raises_after_exhausting_retries(monkeypatch, tmp_path):
    """When every attempt is malformed, generation fails after the retry budget."""
    calls = {"n": 0}
    always_bad = {"dialogue": [], "exercises": "x"}  # never includes 'answers'

    class FakeResponses:
        def create(self, **kwargs):
            calls["n"] += 1
            return type("FakeResponse", (), {"output_text": json.dumps(always_bad)})()

    class FakeOpenAI:
        def __init__(self):
            self.responses = FakeResponses()

    monkeypatch.setattr(lesson_generator, "OpenAI", FakeOpenAI)

    with pytest.raises(ValueError, match="after 3 attempts"):
        lesson_generator.generate_content(
            topic="comprare mobili per casa",
            description="",
            level_instructions="B1",
            speaker_names=["Genevra", "Danilo"],
            saved_vocab_file=str(tmp_path / "saved_vocab.json"),
            vocab_days=0,
        )

    assert calls["n"] == lesson_generator.CONTENT_MAX_ATTEMPTS
