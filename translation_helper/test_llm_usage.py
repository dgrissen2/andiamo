"""Tests for llm_usage accounting (cost, JSONL recording, wrappers, summary)."""

from __future__ import annotations

import json
from types import SimpleNamespace

import llm_usage


def test_compute_cost_known_model():
    # gpt-4o = $2.50 in / $10 out per 1M tokens.
    cost = llm_usage.compute_cost_usd("gpt-4o", 1_000_000, 1_000_000)
    assert abs(cost - 12.50) < 1e-6


def test_compute_cost_unknown_model_uses_default():
    cost = llm_usage.compute_cost_usd("some-new-model", 1_000_000, 0)
    assert cost == 1.0  # default input rate


def test_compute_cost_env_override(monkeypatch):
    monkeypatch.setenv("LLM_PRICE_GPT_4O", "1,2")
    assert abs(llm_usage.compute_cost_usd("gpt-4o", 1_000_000, 1_000_000) - 3.0) < 1e-6


def test_record_usage_writes_jsonl(tmp_path):
    cost = llm_usage.record_usage(
        "review_exercises", "groq", "llama-3.3-70b-versatile", 1000, 500, 1234,
        data_dir=str(tmp_path),
    )
    assert cost > 0
    files = list((tmp_path / "llm_usage").glob("*.jsonl"))
    assert len(files) == 1
    row = json.loads(files[0].read_text().strip())
    assert row["feature"] == "review_exercises"
    assert row["input_tokens"] == 1000 and row["output_tokens"] == 500
    assert row["total_tokens"] == 1500
    assert row["cost_usd"] == cost
    assert row["latency_ms"] == 1234


def test_logged_chat_extracts_usage(tmp_path):
    class FakeClient:
        class chat:
            class completions:
                @staticmethod
                def create(**kwargs):
                    return SimpleNamespace(
                        usage=SimpleNamespace(prompt_tokens=42, completion_tokens=7),
                        choices=[SimpleNamespace(message=SimpleNamespace(content="{}"))],
                    )

    resp = llm_usage.logged_chat(
        FakeClient(), feature="produce_conjugation", provider="groq",
        data_dir=str(tmp_path), model="llama-3.3-70b-versatile", messages=[],
    )
    assert resp.choices[0].message.content == "{}"
    row = json.loads(next((tmp_path / "llm_usage").glob("*.jsonl")).read_text().strip())
    assert row["feature"] == "produce_conjugation"
    assert row["input_tokens"] == 42 and row["output_tokens"] == 7


def test_logged_chat_records_on_error(tmp_path):
    class BoomClient:
        class chat:
            class completions:
                @staticmethod
                def create(**kwargs):
                    raise RuntimeError("boom")

    try:
        llm_usage.logged_chat(
            BoomClient(), feature="review_exercises", provider="groq",
            data_dir=str(tmp_path), model="llama-3.3-70b-versatile", messages=[],
        )
    except RuntimeError:
        pass
    row = json.loads(next((tmp_path / "llm_usage").glob("*.jsonl")).read_text().strip())
    assert row["ok"] is False and row["feature"] == "review_exercises"


def test_summarize_aggregates_by_feature_and_day():
    rows = [
        {"ts": "2026-06-02T10:00:00+00:00", "feature": "produce_conjugation",
         "input_tokens": 100, "output_tokens": 50, "cost_usd": 0.001},
        {"ts": "2026-06-02T11:00:00+00:00", "feature": "produce_conjugation",
         "input_tokens": 100, "output_tokens": 50, "cost_usd": 0.001},
        {"ts": "2026-06-03T10:00:00+00:00", "feature": "review_exercises",
         "input_tokens": 200, "output_tokens": 80, "cost_usd": 0.002},
    ]
    s = llm_usage.summarize(rows)
    assert s["total"]["calls"] == 3
    assert s["by_feature"]["produce_conjugation"]["calls"] == 2
    assert abs(s["by_feature"]["produce_conjugation"]["cost_usd"] - 0.002) < 1e-9
    assert set(s["by_day"]) == {"2026-06-02", "2026-06-03"}
