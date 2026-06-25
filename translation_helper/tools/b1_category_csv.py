"""Export and apply editable B1 category audit CSVs.

Export:
    source activate.sh
    python translation_helper/tools/b1_category_csv.py export

Apply edited rows:
    source activate.sh
    python translation_helper/tools/b1_category_csv.py apply --target server --dry-run
    python translation_helper/tools/b1_category_csv.py apply --target server

Only rows with apply=YES are uploaded/applied.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

import requests

ROOT = Path(__file__).resolve().parents[2]
HELPER_DIR = ROOT / "translation_helper"
if str(HELPER_DIR) not in sys.path:
    sys.path.insert(0, str(HELPER_DIR))

import b1_classifier  # noqa: E402
import vocab_store  # noqa: E402
from audit_b1_categories import (  # noqa: E402
    DEFAULT_LOCAL_SRS,
    DEFAULT_SERVER_BASE,
    _load_dotenv,
    _load_local_rows,
    _load_server_rows,
)

DEFAULT_CSV = ROOT / "docs" / "b1_category_audit_editable.csv"
FIELDNAMES = [
    "store",
    "canonical_key",
    "italian",
    "english_translation",
    "current_priority",
    "current_category",
    "proposed_priority",
    "proposed_category",
    "reviewed_priority",
    "reviewed_category",
    "apply",
    "changed_in_dry_run",
    "b1_exam_justification",
    "review_note",
]
APPLY_VALUES = {"yes", "y", "true", "1", "apply"}


def _load_local_entries(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    store = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(store, dict):
        raise ValueError(f"{path} must contain an SRS object")
    return [entry for entry in store.values() if isinstance(entry, dict)]


def _load_llm_rows(
    *,
    server_base: str,
    api_key: str,
    entries: list[dict[str, Any]] | None = None,
    canonical_keys: list[str] | None = None,
    batch_size: int = 25,
) -> list[dict[str, Any]]:
    if not api_key:
        raise ValueError("ANDIAMO_SERVER_PASSCODE is required for LLM audit")
    payload: dict[str, Any] = {"batch_size": batch_size}
    if entries is not None:
        payload["entries"] = entries
    if canonical_keys is not None:
        payload["canonical_keys"] = canonical_keys
    response = requests.post(
        f"{server_base.rstrip('/')}/srs/b1/audit/llm",
        headers={"X-API-Key": api_key, "Content-Type": "application/json"},
        json=payload,
        timeout=180,
    )
    if response.status_code >= 400:
        raise requests.HTTPError(
            f"{response.status_code} from LLM audit endpoint: {response.text[:1000]}",
            response=response,
        )
    data = response.json()
    rows = data.get("rows", [])
    if not isinstance(rows, list):
        raise ValueError("LLM audit response must include a list in 'rows'")
    return rows


def _chunks(items: list[Any], size: int) -> list[list[Any]]:
    return [items[start : start + size] for start in range(0, len(items), size)]


def _load_llm_rows_resilient(
    *,
    server_base: str,
    api_key: str,
    entries: list[dict[str, Any]] | None = None,
    canonical_keys: list[str] | None = None,
    batch_size: int,
    attempt: int = 1,
) -> list[dict[str, Any]]:
    try:
        return _load_llm_rows(
            server_base=server_base,
            api_key=api_key,
            entries=entries,
            canonical_keys=canonical_keys,
            batch_size=batch_size,
        )
    except Exception:
        if attempt < 3:
            time.sleep(attempt)
            return _load_llm_rows_resilient(
                server_base=server_base,
                api_key=api_key,
                entries=entries,
                canonical_keys=canonical_keys,
                batch_size=batch_size,
                attempt=attempt + 1,
            )
        items = entries if entries is not None else canonical_keys
        if not items or len(items) <= 1:
            raise
        midpoint = len(items) // 2
        left = items[:midpoint]
        right = items[midpoint:]
        if entries is not None:
            return _load_llm_rows_resilient(
                server_base=server_base,
                api_key=api_key,
                entries=left,  # type: ignore[arg-type]
                batch_size=max(1, min(batch_size, len(left))),
            ) + _load_llm_rows_resilient(
                server_base=server_base,
                api_key=api_key,
                entries=right,  # type: ignore[arg-type]
                batch_size=max(1, min(batch_size, len(right))),
            )
        return _load_llm_rows_resilient(
            server_base=server_base,
            api_key=api_key,
            canonical_keys=left,  # type: ignore[arg-type]
            batch_size=max(1, min(batch_size, len(left))),
        ) + _load_llm_rows_resilient(
            server_base=server_base,
            api_key=api_key,
            canonical_keys=right,  # type: ignore[arg-type]
            batch_size=max(1, min(batch_size, len(right))),
        )


def _load_llm_rows_for_entries(
    *,
    server_base: str,
    api_key: str,
    entries: list[dict[str, Any]],
    batch_size: int,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for chunk in _chunks(entries, batch_size):
        rows.extend(
            _load_llm_rows_resilient(
                server_base=server_base,
                api_key=api_key,
                entries=chunk,
                batch_size=batch_size,
            )
        )
    return rows


def _load_server_llm_rows(
    *,
    server_base: str,
    api_key: str,
    batch_size: int,
) -> list[dict[str, Any]]:
    server_rows = _load_server_rows(server_base, api_key)
    keys = [str(row.get("canonical_key") or "") for row in server_rows if row.get("canonical_key")]
    rows: list[dict[str, Any]] = []
    for chunk in _chunks(keys, batch_size):
        rows.extend(
            _load_llm_rows_resilient(
                server_base=server_base,
                api_key=api_key,
                canonical_keys=chunk,
                batch_size=batch_size,
            )
        )
    return rows


def _normalize_priority(value: str) -> str:
    text = (value or "").strip().upper()
    aliases = {
        "CORE": b1_classifier.PRIORITY_CORE,
        "B1_CORE": b1_classifier.PRIORITY_CORE,
        "PLUS": b1_classifier.PRIORITY_PLUS,
        "B1_PLUS": b1_classifier.PRIORITY_PLUS,
        "NA": b1_classifier.PRIORITY_NA,
        "N/A": b1_classifier.PRIORITY_NA,
        "B1_NA": b1_classifier.PRIORITY_NA,
    }
    if text not in aliases:
        raise ValueError(f"Invalid reviewed_priority: {value!r}")
    return aliases[text]


def _metadata_from_row(row: dict[str, str]) -> dict[str, Any]:
    priority = _normalize_priority(row.get("reviewed_priority", ""))
    category = b1_classifier.normalize_category(row.get("reviewed_category") or "uncategorized")
    note = (row.get("review_note") or "").strip()
    base_reason = "Manual CSV B1 audit override."
    reason = f"{base_reason} {note}" if note else base_reason
    return {
        "priority": priority,
        "b1_exam_priority": priority in {b1_classifier.PRIORITY_CORE, b1_classifier.PRIORITY_PLUS},
        "b1_category": category,
        "b1_subcategory": "manual_csv_review",
        "b1_difficulty_tag": priority,
        "b1_exam_frequency": 5
        if priority == b1_classifier.PRIORITY_CORE
        else 3
        if priority == b1_classifier.PRIORITY_PLUS
        else 0,
        "b1_priority_reason": reason,
        "b1_priority_confidence": 1.0,
        "b1_priority_source": "csv_audit:manual_override",
        "b1_priority_reviewed_at": dt.datetime.now(dt.timezone.utc).isoformat(),
    }


def _csv_row(store: str, row: dict[str, Any]) -> dict[str, str]:
    proposed_priority = str(row.get("proposed_priority") or "")
    proposed_category = str(row.get("proposed_category") or "")
    return {
        "store": store,
        "canonical_key": str(row.get("canonical_key") or ""),
        "italian": str(row.get("italian") or row.get("canonical_key") or ""),
        "english_translation": str(row.get("translation") or ""),
        "current_priority": str(row.get("current_priority") or ""),
        "current_category": str(row.get("current_category") or ""),
        "proposed_priority": proposed_priority,
        "proposed_category": proposed_category,
        "reviewed_priority": proposed_priority,
        "reviewed_category": proposed_category,
        "apply": "",
        "changed_in_dry_run": "YES" if row.get("changed") else "no",
        "b1_exam_justification": str(row.get("proposed_justification") or ""),
        "review_note": "",
    }


def export_csv(args: argparse.Namespace) -> int:
    _load_dotenv(ROOT / ".env")
    api_key = args.api_key or os.environ.get("ANDIAMO_SERVER_PASSCODE") or os.environ.get(
        "LESSON_API_KEY", ""
    )
    if args.audit_mode == "llm":
        local_entries = [] if args.skip_local else _load_local_entries(args.local_srs)
        local_rows = (
            []
            if args.skip_local
            else _load_llm_rows_for_entries(
                server_base=args.server_base,
                api_key=api_key,
                entries=local_entries,
                batch_size=args.batch_size,
            )
        )
        server_rows = (
            []
            if args.skip_server
            else _load_server_llm_rows(
                server_base=args.server_base,
                api_key=api_key,
                batch_size=args.batch_size,
            )
        )
    else:
        local_rows = [] if args.skip_local else _load_local_rows(args.local_srs)
        server_rows = [] if args.skip_server else _load_server_rows(args.server_base, api_key)
    rows = [_csv_row("local", row) for row in local_rows]
    rows.extend(_csv_row("server", row) for row in server_rows)
    rows.sort(key=lambda row: (row["store"], row["changed_in_dry_run"] != "YES", row["italian"]))

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDNAMES)
        writer.writeheader()
        writer.writerows(rows)

    print(f"Wrote {args.out}")
    print(f"Rows: {len(rows)} local={len(local_rows)} server={len(server_rows)}")
    print("Edit reviewed_priority/reviewed_category, set apply=YES, then run apply.")
    return 0


def _load_csv_classifications(path: Path, target: str) -> list[dict[str, Any]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        rows = list(reader)

    classifications = []
    for row in rows:
        if (row.get("store") or "").strip().lower() != target:
            continue
        if (row.get("apply") or "").strip().lower() not in APPLY_VALUES:
            continue
        canonical_key = (row.get("canonical_key") or "").strip()
        if not canonical_key:
            continue
        classifications.append(
            {
                "canonical_key": canonical_key,
                "b1_metadata": _metadata_from_row(row),
            }
        )
    return classifications


def _apply_server(args: argparse.Namespace, classifications: list[dict[str, Any]]) -> dict[str, Any]:
    api_key = args.api_key or os.environ.get("ANDIAMO_SERVER_PASSCODE") or os.environ.get(
        "LESSON_API_KEY", ""
    )
    if not api_key:
        raise ValueError("ANDIAMO_SERVER_PASSCODE is required for server apply")
    response = requests.post(
        f"{args.server_base.rstrip('/')}/srs/b1/apply",
        headers={"X-API-Key": api_key, "Content-Type": "application/json"},
        json={"classifications": classifications},
        timeout=60,
    )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict):
        raise ValueError("Server apply response must be an object")
    return payload


def apply_csv(args: argparse.Namespace) -> int:
    _load_dotenv(ROOT / ".env")
    classifications = _load_csv_classifications(args.csv, args.target)
    print(f"Selected rows for {args.target}: {len(classifications)}")
    if args.dry_run:
        print(json.dumps(classifications[:20], ensure_ascii=False, indent=2))
        if len(classifications) > 20:
            print(f"... {len(classifications) - 20} more")
        return 0
    if not classifications:
        print("Nothing to apply. Set apply=YES on rows you want to upload.")
        return 0
    if args.target == "server":
        result = _apply_server(args, classifications)
    else:
        result = vocab_store.apply_b1_metadata(str(args.local_srs), classifications)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers(dest="command", required=True)

    export_parser = subparsers.add_parser("export")
    export_parser.add_argument("--out", type=Path, default=DEFAULT_CSV)
    export_parser.add_argument("--server-base", default=DEFAULT_SERVER_BASE)
    export_parser.add_argument(
        "--api-key",
        default=os.environ.get("ANDIAMO_SERVER_PASSCODE")
        or os.environ.get("LESSON_API_KEY", ""),
    )
    export_parser.add_argument("--local-srs", type=Path, default=DEFAULT_LOCAL_SRS)
    export_parser.add_argument("--audit-mode", choices=["rules", "llm"], default="rules")
    export_parser.add_argument("--batch-size", type=int, default=25)
    export_parser.add_argument("--skip-local", action="store_true")
    export_parser.add_argument("--skip-server", action="store_true")
    export_parser.set_defaults(func=export_csv)

    apply_parser = subparsers.add_parser("apply")
    apply_parser.add_argument("--csv", type=Path, default=DEFAULT_CSV)
    apply_parser.add_argument("--target", choices=["local", "server"], required=True)
    apply_parser.add_argument("--server-base", default=DEFAULT_SERVER_BASE)
    apply_parser.add_argument(
        "--api-key",
        default=os.environ.get("ANDIAMO_SERVER_PASSCODE")
        or os.environ.get("LESSON_API_KEY", ""),
    )
    apply_parser.add_argument("--local-srs", type=Path, default=DEFAULT_LOCAL_SRS)
    apply_parser.add_argument("--dry-run", action="store_true")
    apply_parser.set_defaults(func=apply_csv)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
