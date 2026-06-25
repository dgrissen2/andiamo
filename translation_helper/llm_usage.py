"""Per-call LLM usage + cost accounting (Groq + OpenAI).

Every LLM completion is recorded with {feature, provider, model, input/output
tokens, cost_usd, latency_ms} to ``DATA_DIR/llm_usage/YYYY-MM.jsonl`` and a
structured log line, so spend can be attributed to *what made the call*. This is
also the source of truth for the global daily cap (built on top of these records).

Wrap call sites with ``logged_chat`` (Groq/OpenAI chat) or ``logged_responses``
(OpenAI Responses API); both extract token usage from the response and record it.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

# USD per 1M tokens, (input, output). Approximate published rates — override any
# entry with env LLM_PRICE_<MODEL>="in,out" (model upper-cased, non-alnum -> _).
_PRICES: dict[str, tuple[float, float]] = {
    "llama-3.3-70b-versatile": (0.59, 0.79),
    "llama-3.1-8b-instant": (0.05, 0.08),
    "meta-llama/llama-4-scout-17b-16e-instruct": (0.11, 0.34),
    "openai/gpt-oss-20b": (0.10, 0.50),
    "gpt-4o": (2.50, 10.00),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4.1": (2.00, 8.00),
    "gpt-4.1-mini": (0.40, 1.60),
}
_DEFAULT_PRICE = (1.00, 3.00)  # conservative fallback for unknown models


def _price(model: str) -> tuple[float, float]:
    m = (model or "").strip()
    env_key = "LLM_PRICE_" + re.sub(r"[^A-Z0-9]+", "_", m.upper())
    raw = os.environ.get(env_key)
    if raw:
        try:
            inp, out = (float(x) for x in raw.split(","))
            return inp, out
        except (ValueError, TypeError):
            logger.warning("Bad %s=%r; using table/default", env_key, raw)
    return _PRICES.get(m.lower(), _DEFAULT_PRICE)


def compute_cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    inp_rate, out_rate = _price(model)
    return round(
        (input_tokens / 1_000_000) * inp_rate + (output_tokens / 1_000_000) * out_rate,
        6,
    )


def _usage_dir(data_dir: str | None) -> str:
    base = data_dir or os.environ.get("DATA_DIR") or "data"
    path = os.path.join(base, "llm_usage")
    os.makedirs(path, exist_ok=True)
    return path


def record_usage(
    feature: str,
    provider: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
    latency_ms: int,
    *,
    data_dir: str | None = None,
    ok: bool = True,
    extra: dict | None = None,
) -> float:
    """Append one usage record (JSONL, monthly file) + structured log; return cost."""
    input_tokens = int(input_tokens or 0)
    output_tokens = int(output_tokens or 0)
    cost = compute_cost_usd(model, input_tokens, output_tokens)
    now = datetime.now(timezone.utc)
    line = {
        "ts": now.isoformat(),
        "feature": feature,
        "provider": provider,
        "model": model,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": input_tokens + output_tokens,
        "cost_usd": cost,
        "latency_ms": int(latency_ms or 0),
        "ok": ok,
    }
    if extra:
        line.update(extra)
    try:
        fname = os.path.join(_usage_dir(data_dir), now.strftime("%Y-%m") + ".jsonl")
        with open(fname, "a", encoding="utf-8") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")
    except OSError as e:  # never let logging break a request
        logger.warning("llm_usage write failed: %s", e)
    logger.info(
        "LLM_USAGE feature=%s provider=%s model=%s in=%d out=%d cost=$%.5f ms=%d ok=%s",
        feature, provider, model, input_tokens, output_tokens, cost, line["latency_ms"], ok,
    )
    return cost


def _extract_chat_usage(resp) -> tuple[int, int]:
    u = getattr(resp, "usage", None)
    return (getattr(u, "prompt_tokens", 0) or 0, getattr(u, "completion_tokens", 0) or 0)


def _extract_responses_usage(resp) -> tuple[int, int]:
    u = getattr(resp, "usage", None)
    return (getattr(u, "input_tokens", 0) or 0, getattr(u, "output_tokens", 0) or 0)


def logged_chat(client, *, feature: str, provider: str = "groq", data_dir: str | None = None, **kwargs):
    """client.chat.completions.create(**kwargs) with usage/cost recording."""
    t0 = time.monotonic()
    try:
        resp = client.chat.completions.create(**kwargs)
    except Exception:
        record_usage(feature, provider, kwargs.get("model", ""), 0, 0,
                     int((time.monotonic() - t0) * 1000), data_dir=data_dir, ok=False)
        raise
    inp, out = _extract_chat_usage(resp)
    record_usage(feature, provider, kwargs.get("model", ""), inp, out,
                 int((time.monotonic() - t0) * 1000), data_dir=data_dir)
    return resp


def logged_responses(client, *, feature: str, provider: str = "openai", data_dir: str | None = None, **kwargs):
    """client.responses.create(**kwargs) with usage/cost recording."""
    t0 = time.monotonic()
    try:
        resp = client.responses.create(**kwargs)
    except Exception:
        record_usage(feature, provider, kwargs.get("model", ""), 0, 0,
                     int((time.monotonic() - t0) * 1000), data_dir=data_dir, ok=False)
        raise
    inp, out = _extract_responses_usage(resp)
    record_usage(feature, provider, kwargs.get("model", ""), inp, out,
                 int((time.monotonic() - t0) * 1000), data_dir=data_dir)
    return resp


def summarize(records: list[dict]) -> dict:
    """Aggregate usage records by feature and by day (for the report tool)."""
    by_feature: dict[str, dict] = {}
    by_day: dict[str, dict] = {}
    total = {"calls": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0}
    for r in records:
        for bucket, key in ((by_feature, r.get("feature", "?")), (by_day, (r.get("ts") or "")[:10])):
            b = bucket.setdefault(key, {"calls": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0})
            b["calls"] += 1
            b["input_tokens"] += int(r.get("input_tokens", 0))
            b["output_tokens"] += int(r.get("output_tokens", 0))
            b["cost_usd"] = round(b["cost_usd"] + float(r.get("cost_usd", 0.0)), 6)
        total["calls"] += 1
        total["input_tokens"] += int(r.get("input_tokens", 0))
        total["output_tokens"] += int(r.get("output_tokens", 0))
        total["cost_usd"] = round(total["cost_usd"] + float(r.get("cost_usd", 0.0)), 6)
    return {"total": total, "by_feature": by_feature, "by_day": by_day}
