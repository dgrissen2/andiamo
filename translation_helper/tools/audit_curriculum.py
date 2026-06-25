"""b1_curriculum.json audit (P.3 + P.5).

Reports:
  P.3 — content quality:
    * categories with empty subcategories or scenarios
    * categories with < MIN_SEED_WORDS example_seed_words
    * unused categories (no saved_vocab references)

  P.5 — reference integrity:
    * orphans: b1_category referenced by saved_vocab.json but missing from
      b1_curriculum.json (CI-fatal — script exits non-zero on orphans)

Usage:
    python tools/audit_curriculum.py
    python tools/audit_curriculum.py --json   # machine-readable output

Exit codes:
    0 — no orphans
    1 — orphan categories found (CI fail)
    2 — invocation error (file missing, JSON parse failed, etc.)
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any

DEFAULT_CURRICULUM = "translation_helper/b1_curriculum.json"
DEFAULT_VOCAB = "translation_helper/saved_vocab.json"
DEFAULT_REPORT = "docs/b1_curriculum_audit.md"
MIN_SEED_WORDS = 4


def load_json(path: str) -> Any:
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except json.JSONDecodeError as e:
        print(f"ERROR: failed to parse {path}: {e}", file=sys.stderr)
        sys.exit(2)


def collect_referenced_categories(saved_vocab: Any) -> set[str]:
    """Walk saved_vocab and collect every b1_category string referenced."""
    refs: set[str] = set()
    if not isinstance(saved_vocab, dict):
        return refs

    def walk(obj: Any) -> None:
        if isinstance(obj, dict):
            for k, v in obj.items():
                if k == "b1_category" and isinstance(v, str) and v:
                    refs.add(v)
                else:
                    walk(v)
        elif isinstance(obj, list):
            for item in obj:
                walk(item)

    walk(saved_vocab)
    return refs


def audit_curriculum(curriculum: dict[str, Any]) -> dict[str, Any]:
    findings: dict[str, Any] = {
        "empty_subcategories": [],
        "empty_scenarios": [],
        "low_seed_words": [],
        "category_count": 0,
    }
    categories = curriculum.get("categories") or []
    findings["category_count"] = len(categories)

    for cat in categories:
        if not isinstance(cat, dict):
            continue
        cid = cat.get("category_id", "<unknown>")
        subs = cat.get("subcategories") or []
        scenarios = cat.get("common_scenarios") or []
        seeds = cat.get("example_seed_words") or []
        if not subs:
            findings["empty_subcategories"].append(cid)
        if not scenarios:
            findings["empty_scenarios"].append(cid)
        if len(seeds) < MIN_SEED_WORDS:
            findings["low_seed_words"].append(
                {"id": cid, "count": len(seeds), "min": MIN_SEED_WORDS}
            )
    return findings


def reference_check(
    curriculum: dict[str, Any], saved_vocab: Any
) -> dict[str, list[str]]:
    defined = {
        cat["category_id"]
        for cat in (curriculum.get("categories") or [])
        if isinstance(cat, dict) and isinstance(cat.get("category_id"), str)
    }
    referenced = collect_referenced_categories(saved_vocab)
    orphans = sorted(referenced - defined)
    unused = sorted(defined - referenced)
    return {"orphans": orphans, "unused": unused, "all_defined": sorted(defined)}


def render_markdown(findings: dict[str, Any], refs: dict[str, list[str]]) -> str:
    # Total references = (defined that ARE referenced) + orphans (refs without a definition).
    referenced_count = (len(refs["all_defined"]) - len(refs["unused"])) + len(
        refs["orphans"]
    )
    lines = [
        "# b1_curriculum.json Audit Report",
        "",
        f"Categories defined: {findings['category_count']}",
        f"Categories referenced by saved_vocab.json: {referenced_count}",
        f"Orphans (referenced but missing): {len(refs['orphans'])}",
        f"Unused (defined but never referenced): {len(refs['unused'])}",
        "",
        "## P.3 — Content quality",
        "",
        "### Categories with empty subcategories",
        ", ".join(findings["empty_subcategories"]) or "_(none)_",
        "",
        "### Categories with empty scenarios",
        ", ".join(findings["empty_scenarios"]) or "_(none)_",
        "",
        f"### Categories with fewer than {MIN_SEED_WORDS} example_seed_words",
    ]
    if findings["low_seed_words"]:
        for entry in findings["low_seed_words"]:
            lines.append(f"- {entry['id']} ({entry['count']} of {entry['min']})")
    else:
        lines.append("_(none)_")
    lines.extend(
        [
            "",
            "## P.5 — Reference integrity",
            "",
            "### Orphans (saved_vocab → curriculum miss)",
        ]
    )
    if refs["orphans"]:
        for o in refs["orphans"]:
            lines.append(f"- {o}")
    else:
        lines.append("_(none — every referenced category exists)_")
    lines.extend(["", "### Unused (curriculum → saved_vocab miss)"])
    if refs["unused"]:
        for u in refs["unused"]:
            lines.append(f"- {u}")
    else:
        lines.append("_(none — every defined category is referenced somewhere)_")
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--curriculum", default=DEFAULT_CURRICULUM)
    parser.add_argument("--vocab", default=DEFAULT_VOCAB)
    parser.add_argument("--report", default=DEFAULT_REPORT)
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON")
    args = parser.parse_args(argv)

    curriculum = load_json(args.curriculum)
    if curriculum is None:
        print(f"ERROR: curriculum file not found: {args.curriculum}", file=sys.stderr)
        return 2

    saved_vocab = load_json(args.vocab) or {}

    findings = audit_curriculum(curriculum)
    refs = reference_check(curriculum, saved_vocab)

    if args.json:
        print(json.dumps({"findings": findings, "references": refs}, indent=2))
    else:
        report = render_markdown(findings, refs)
        if args.report:
            os.makedirs(os.path.dirname(args.report), exist_ok=True)
            with open(args.report, "w", encoding="utf-8") as f:
                f.write(report)
            print(f"Report written to {args.report}")
        print(f"Categories: {findings['category_count']}")
        print(f"Orphans:    {len(refs['orphans'])}")
        print(f"Unused:     {len(refs['unused'])}")
        if refs["orphans"]:
            print("\nORPHAN categories (referenced but missing):")
            for o in refs["orphans"]:
                print(f"  - {o}")

    return 1 if refs["orphans"] else 0


if __name__ == "__main__":
    sys.exit(main())
