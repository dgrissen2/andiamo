"""Local benchmark (no Fly): produce-conjugation quality/cost across providers.

Compares OpenAI gpt-4o vs Groq llama-3.3-70b-versatile vs Groq
llama-3.1-8b-instant on the SAME produce-conjugation prompt + payloads. Records
each model's generated sentences, latency, tokens, and cost, prints a summary,
and writes a full side-by-side to planning/produce_model_benchmark.md for a
language-learning-expert review.

Usage:
    set -a; source /home/example/andiamo-private/.env; set +a   # GROQ + OPENAI keys
    python translation_helper/tools/benchmark_produce_models.py
"""

from __future__ import annotations

import json
import os
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
_TH = os.path.dirname(_HERE)
sys.path.insert(0, _TH)
import llm_usage  # noqa: E402

_ENV_PATH = "/home/example/andiamo-private/.env"
KNOWN_TENSES = [
    "presente", "passato prossimo", "imperfetto", "futuro semplice",
    "condizionale presente", "trapassato prossimo", "imperativo",
    "congiuntivo presente", "congiuntivo imperfetto",
]
MODELS = [
    ("groq", "llama-3.3-70b-versatile"),
    ("groq", "meta-llama/llama-4-scout-17b-16e-instruct"),
    ("groq", "openai/gpt-oss-20b"),
]

# Representative verbs: regular -are, irregular essere-compound, reflexive, -isc.
VERBS = [
    ("parlare", [("presente", "io"), ("passato prossimo", "noi"), ("imperfetto", "voi")]),
    ("andare", [("presente", "lui/lei"), ("passato prossimo", "io"), ("futuro semplice", "loro")]),
    ("alzarsi", [("presente", "io"), ("passato prossimo", "noi")]),
    ("finire", [("presente", "tu"), ("imperfetto", "loro"), ("congiuntivo presente", "lui/lei")]),
]


def _load_env(path: str) -> None:
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            v = v.strip().strip('"').strip("'")
            os.environ.setdefault(k.strip(), v)


def _payload(verb: str, cells: list[tuple[str, str]]) -> dict:
    return {
        "verb": verb,
        "frame": "",
        "cells": [{"tense": t, "person": p} for t, p in cells],
        "supported_tenses": KNOWN_TENSES,
        "b1_category": "daily_life",
        "target_words": 7,
        "min_words": 6,
        "max_words": 8,
    }


def _client(provider: str):
    if provider == "groq":
        from groq import Groq
        return Groq(api_key=os.environ.get("GROQ_API_KEY", ""))
    from openai import OpenAI
    return OpenAI(api_key=os.environ.get("OPENAI_API_KEY", ""))


def _call(provider: str, model: str, prompt: str, payload: dict):
    client = _client(provider)
    t0 = time.monotonic()
    resp = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": prompt},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ],
        response_format={"type": "json_object"},
        temperature=0.3,
    )
    dt = int((time.monotonic() - t0) * 1000)
    u = resp.usage
    pin, pout = (u.prompt_tokens or 0), (u.completion_tokens or 0)
    data = json.loads(resp.choices[0].message.content)
    return data.get("sentences", []), dt, pin, pout, llm_usage.compute_cost_usd(model, pin, pout)


def main() -> int:
    _load_env(_ENV_PATH)
    prompt = open(os.path.join(_TH, "prompts", "conjugation_produce_prompt.md"), encoding="utf-8").read()
    md = ["# Produce-conjugation model benchmark\n",
          "Same prompt + payloads; gpt-4o vs Groq 70b vs Groq 8b-instant.\n"]
    totals = {m: {"calls": 0, "in": 0, "out": 0, "cost": 0.0, "ms": 0, "errors": 0} for _, m in MODELS}

    for verb, cells in VERBS:
        md.append(f"\n## {verb}  cells={cells}\n")
        payload = _payload(verb, cells)
        for provider, model in MODELS:
            try:
                sents, dt, pin, pout, cost = _call(provider, model, prompt, payload)
                t = totals[model]
                t["calls"] += 1; t["in"] += pin; t["out"] += pout; t["cost"] += cost; t["ms"] += dt
                md.append(f"\n### {model} ({provider})  {dt}ms  in={pin} out={pout} ${cost:.5f}\n")
                for s in sents:
                    md.append(
                        f"- ({s.get('tense')}, {s.get('person')}) subj={s.get('subject')!r} "
                        f"verb={s.get('conjugated_verb')!r} :: {s.get('sentence')}  — _{s.get('translation')}_"
                    )
                print(f"[OK ] {verb:9s} {model:26s} {dt:5d}ms ${cost:.5f} ({len(sents)} sents)")
            except Exception as e:  # noqa: BLE001
                totals[model]["errors"] += 1
                msg = str(e)[:140]
                md.append(f"\n### {model} ({provider})  ERROR: {msg}\n")
                print(f"[ERR] {verb:9s} {model:26s} {msg}")

    md.append("\n## Totals\n")
    md.append("| model | calls | err | in_tok | out_tok | cost_usd | avg_ms |")
    md.append("|---|---|---|---|---|---|---|")
    print("\n=== TOTALS ===")
    for _, model in MODELS:
        t = totals[model]
        avg = t["ms"] // t["calls"] if t["calls"] else 0
        md.append(f"| {model} | {t['calls']} | {t['errors']} | {t['in']} | {t['out']} | ${t['cost']:.5f} | {avg} |")
        print(f"  {model:26s} calls={t['calls']} err={t['errors']} cost=${t['cost']:.5f} avg={avg}ms")

    out = os.path.join(_TH, "..", "planning", "produce_model_benchmark_round2.md")
    out = os.path.abspath(out)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    print(f"\nFull side-by-side written to: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
