"""Summarize LLM usage/cost from the JSONL logs.

Usage:
    python tools/llm_usage_report.py [file.jsonl ...]
With no args, reads $DATA_DIR/llm_usage/*.jsonl (default ./data/llm_usage).

Run on the Fly box (`fly ssh console`) to see live server spend, or point it at a
pulled JSONL. Live per-call lines also appear in `fly logs` as `LLM_USAGE ...`.
"""

from __future__ import annotations

import glob
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import llm_usage  # noqa: E402


def _load(paths: list[str]) -> list[dict]:
    if not paths:
        base = os.environ.get("DATA_DIR") or "data"
        paths = sorted(glob.glob(os.path.join(base, "llm_usage", "*.jsonl")))
    rows: list[dict] = []
    for p in paths:
        try:
            with open(p, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line:
                        rows.append(json.loads(line))
        except OSError as e:
            print(f"skip {p}: {e}", file=sys.stderr)
    return rows


def _table(title: str, d: dict, sort_by_cost: bool = True) -> None:
    print(f"\n{title}")
    print(f"  {'key':28} {'calls':>6} {'in_tok':>10} {'out_tok':>10} {'cost_usd':>10}")
    items = sorted(d.items(), key=lambda kv: -kv[1]["cost_usd"]) if sort_by_cost else sorted(d.items())
    for k, v in items:
        print(f"  {k:28.28} {v['calls']:>6} {v['input_tokens']:>10} {v['output_tokens']:>10} {v['cost_usd']:>10.4f}")


def main(argv: list[str]) -> int:
    rows = _load(argv[1:])
    if not rows:
        print("no usage records found")
        return 0
    s = llm_usage.summarize(rows)
    t = s["total"]
    print("=" * 72)
    print(
        f"TOTAL: {t['calls']} calls | in {t['input_tokens']} tok | out {t['output_tokens']} tok "
        f"| ${t['cost_usd']:.4f}"
    )
    print("=" * 72)
    _table("By feature (highest cost first):", s["by_feature"])
    _table("By day:", s["by_day"], sort_by_cost=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
