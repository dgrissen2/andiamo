"""Dry-run audit of B1_CORE / B1_PLUS / B1_NA vocabulary labels.

The audit never mutates vocab data. It compares the currently stored label to
a fresh classifier pass that ignores existing metadata and aligns to
translation_helper/prompts/b1_primer.md difficulty criteria.

Usage:
    source activate.sh
    python translation_helper/tools/audit_b1_categories.py
    python translation_helper/tools/audit_b1_categories.py --out docs/b1_category_audit.md
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import requests

ROOT = Path(__file__).resolve().parents[2]
HELPER_DIR = ROOT / "translation_helper"
if str(HELPER_DIR) not in sys.path:
    sys.path.insert(0, str(HELPER_DIR))

import b1_classifier  # noqa: E402

DEFAULT_SERVER_BASE = "http://localhost:8080"
DEFAULT_LOCAL_SRS = ROOT / "translation_helper" / "srs_vocab.json"
DEFAULT_REPORT = ROOT / "docs" / "b1_category_audit.md"


def _load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _load_local_rows(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    store = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(store, dict):
        raise ValueError(f"{path} must contain an SRS object")
    rows = []
    for entry in store.values():
        if isinstance(entry, dict):
            rows.append(b1_classifier.audit_word(entry))
    return rows


def _load_server_rows(server_base: str, api_key: str) -> list[dict[str, Any]]:
    if not api_key:
        raise ValueError("ANDIAMO_SERVER_PASSCODE is required for server audit")
    response = requests.post(
        f"{server_base.rstrip('/')}/srs/b1/audit",
        headers={"X-API-Key": api_key, "Content-Type": "application/json"},
        json={},
        timeout=60,
    )
    response.raise_for_status()
    payload = response.json()
    rows = payload.get("rows", [])
    if not isinstance(rows, list):
        raise ValueError("Server audit response must include a list in 'rows'")
    return rows


def _counts(rows: list[dict[str, Any]], field: str) -> Counter:
    return Counter(str(row.get(field) or "MISSING") for row in rows)


def _escape_cell(value: object) -> str:
    text = str(value or "")
    return text.replace("|", "\\|").replace("\n", " ").strip()


def _render_section(name: str, rows: list[dict[str, Any]]) -> list[str]:
    changed = [row for row in rows if row.get("changed")]
    lines = [
        f"## {name}",
        "",
        f"Total words audited: {len(rows)}",
        f"Changed in dry run: {len(changed)}",
        f"Current priority counts: {dict(_counts(rows, 'current_priority'))}",
        f"Proposed priority counts: {dict(_counts(rows, 'proposed_priority'))}",
        "",
        "| Italian | English translation | Current category | Proposed category | Change | B1 exam justification |",
        "|---|---|---:|---:|---:|---|",
    ]
    for row in sorted(rows, key=lambda r: (not r.get("changed"), r.get("italian") or "")):
        current = f"{row.get('current_priority')} / {row.get('current_category')}"
        proposed = f"{row.get('proposed_priority')} / {row.get('proposed_category')}"
        change = "YES" if row.get("changed") else "no"
        lines.append(
            "| "
            + " | ".join(
                [
                    _escape_cell(row.get("italian") or row.get("canonical_key")),
                    _escape_cell(row.get("translation")),
                    _escape_cell(current),
                    _escape_cell(proposed),
                    change,
                    _escape_cell(row.get("proposed_justification")),
                ]
            )
            + " |"
        )
    lines.append("")
    return lines


def render_report(
    *,
    local_rows: list[dict[str, Any]],
    server_rows: list[dict[str, Any]],
    server_base: str,
    local_srs: Path,
) -> str:
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    local_keys = {row.get("canonical_key") for row in local_rows}
    server_keys = {row.get("canonical_key") for row in server_rows}
    lines = [
        "# B1 Category Dry-Run Audit",
        "",
        f"Generated: {now}",
        "",
        "No vocabulary labels were changed.",
        "",
        f"Classification basis: {b1_classifier.B1_CLASSIFICATION_BASIS}",
        "",
        "## Local/Server Sync Diagnosis",
        "",
        f"Local SRS file: `{local_srs}`",
        f"Server base: `{server_base}`",
        "",
        "Local and Fly are separate stores: local capture writes to the JSON file above, "
        "while the deployed app writes to Fly's mounted `/data` volume. The capture webapp "
        "now defaults local hosting to the deployed Fly API; use `?api=local` only when "
        "you intentionally want local-only writes.",
        "",
        f"Only in local: {len(local_keys - server_keys)}",
        f"Only on server: {len(server_keys - local_keys)}",
        f"In both: {len(local_keys & server_keys)}",
        "",
    ]
    lines.extend(_render_section("Local Words", local_rows))
    lines.extend(_render_section("Server Words", server_rows))
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--server-base", default=DEFAULT_SERVER_BASE)
    parser.add_argument(
        "--api-key",
        default=os.environ.get("ANDIAMO_SERVER_PASSCODE")
        or os.environ.get("LESSON_API_KEY", ""),
    )
    parser.add_argument("--local-srs", type=Path, default=DEFAULT_LOCAL_SRS)
    parser.add_argument("--out", type=Path, default=DEFAULT_REPORT)
    parser.add_argument("--skip-server", action="store_true")
    args = parser.parse_args()

    _load_dotenv(ROOT / ".env")
    api_key = args.api_key or os.environ.get("ANDIAMO_SERVER_PASSCODE") or os.environ.get(
        "LESSON_API_KEY", ""
    )

    local_rows = _load_local_rows(args.local_srs)
    server_rows = [] if args.skip_server else _load_server_rows(args.server_base, api_key)
    report = render_report(
        local_rows=local_rows,
        server_rows=server_rows,
        server_base=args.server_base,
        local_srs=args.local_srs,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(report, encoding="utf-8")
    print(f"Wrote {args.out}")
    print(f"Local rows: {len(local_rows)}; server rows: {len(server_rows)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
