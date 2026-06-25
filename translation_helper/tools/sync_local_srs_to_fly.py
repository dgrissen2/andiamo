"""Dry-run and optional missing-only sync from local SRS JSON to Fly.

Default mode is read-only:
    source activate.sh
    python translation_helper/tools/sync_local_srs_to_fly.py

Apply mode exists for a separately approved backfill:
    source activate.sh
    python translation_helper/tools/sync_local_srs_to_fly.py --apply --confirm-apply

Apply only posts missing words to Fly /save with sync_mode=missing_only.
Existing Fly words are never replayed through /save.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
from pathlib import Path
from typing import Any

import requests

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_LOCAL_SRS = ROOT / "translation_helper" / "srs_vocab.json"
DEFAULT_SERVER_BASE = "http://localhost:8080"
DEFAULT_REPORT_DIR = ROOT / "translation_helper" / "sync_reports"


def _load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def load_local_store(path: Path) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain an SRS object")
    return {str(key): value for key, value in data.items() if isinstance(value, dict)}


def fetch_server_words(server_base: str, api_key: str) -> list[dict[str, Any]]:
    if not api_key:
        raise ValueError("ANDIAMO_SERVER_PASSCODE is required to inspect Fly SRS words")
    response = requests.get(
        f"{server_base.rstrip('/')}/srs/words?category=all",
        headers={"X-API-Key": api_key},
        timeout=60,
    )
    response.raise_for_status()
    payload = response.json()
    words = payload.get("words", [])
    if not isinstance(words, list):
        raise ValueError("Fly /srs/words response must include a list in 'words'")
    return [word for word in words if isinstance(word, dict)]


def diff_local_to_server(
    local_store: dict[str, dict[str, Any]],
    server_words: list[dict[str, Any]],
) -> dict[str, Any]:
    server_keys = {
        str(word.get("canonical_key") or "").strip()
        for word in server_words
        if str(word.get("canonical_key") or "").strip()
    }
    missing_on_fly = []
    already_on_fly = []
    for key, entry in sorted(local_store.items()):
        canonical_key = str(entry.get("canonical_key") or key).strip()
        if not canonical_key:
            continue
        if canonical_key in server_keys:
            already_on_fly.append(canonical_key)
        else:
            missing_entry = dict(entry)
            missing_entry.setdefault("canonical_key", canonical_key)
            missing_on_fly.append(missing_entry)
    return {
        "missing_on_fly": missing_on_fly,
        "already_on_fly": already_on_fly,
        "server_count": len(server_keys),
        "local_count": len(local_store),
    }


def _first_original_text(entry: dict[str, Any]) -> str:
    original_texts = entry.get("original_texts")
    if isinstance(original_texts, list):
        for text in original_texts:
            if isinstance(text, str) and text.strip():
                return text.strip()
    return str(entry.get("canonical_key") or "").strip()


def build_save_payload(entry: dict[str, Any]) -> dict[str, Any]:
    original_text = _first_original_text(entry)
    payload: dict[str, Any] = {
        "sync_mode": "missing_only",
        "original_text": original_text,
        "translation": entry.get("translation", ""),
        "srs_snapshot": entry,
    }
    for field in (
        "example_sentence",
        "example_translation",
        "cloze_word",
        "verb_analysis",
        "tags",
    ):
        if field in entry:
            payload[field] = entry[field]
    notes = entry.get("notes")
    if isinstance(notes, list) and notes:
        last_note = notes[-1]
        if isinstance(last_note, dict) and last_note.get("text"):
            payload["user_note"] = last_note["text"]
    return payload


def _timestamp() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + ("\n" if rows else ""),
        encoding="utf-8",
    )


def apply_missing_entries(
    *,
    server_base: str,
    api_key: str,
    entries: list[dict[str, Any]],
    log_path: Path,
) -> dict[str, Any]:
    applied: list[str] = []
    skipped: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []
    log_rows: list[dict[str, Any]] = []
    endpoint = f"{server_base.rstrip('/')}/save"
    headers = {"X-API-Key": api_key, "Content-Type": "application/json"}

    with requests.Session() as session:
        for entry in entries:
            canonical_key = str(entry.get("canonical_key") or "").strip()
            save_payload = build_save_payload(entry)
            try:
                response = session.post(
                    endpoint,
                    headers=headers,
                    json=save_payload,
                    timeout=60,
                )
            except requests.RequestException as exc:
                row = {"canonical_key": canonical_key, "status": "failed", "error": str(exc)}
                failed.append(row)
                log_rows.append(row)
                continue

            try:
                payload = response.json()
            except ValueError as exc:
                row = {
                    "canonical_key": canonical_key,
                    "status": "failed",
                    "http_status": response.status_code,
                    "error": f"Non-JSON response: {exc}",
                    "response_text": response.text[:500],
                }
                failed.append(row)
                log_rows.append(row)
                continue

            if not response.ok or payload.get("error"):
                row = {
                    "canonical_key": canonical_key,
                    "status": "failed",
                    "http_status": response.status_code,
                    "error": payload.get("error") or response.text[:500],
                }
                failed.append(row)
                log_rows.append(row)
                continue

            if payload.get("status") == "skipped":
                row = {
                    "canonical_key": canonical_key,
                    "status": "skipped",
                    "reason": payload.get("reason", "unknown"),
                }
                skipped.append(row)
                log_rows.append(row)
                continue

            if payload.get("status") == "saved":
                applied.append(canonical_key)
                log_rows.append({"canonical_key": canonical_key, "status": "applied"})
                continue

            row = {
                "canonical_key": canonical_key,
                "status": "failed",
                "http_status": response.status_code,
                "error": f"Unexpected /save status: {payload.get('status')!r}",
            }
            failed.append(row)
            log_rows.append(row)

    write_jsonl(log_path, log_rows)
    return {"applied": applied, "skipped": skipped, "failed": failed, "log_path": str(log_path)}


def summarize(diff: dict[str, Any]) -> dict[str, Any]:
    return {
        "local_count": diff["local_count"],
        "server_count": diff["server_count"],
        "missing_on_fly_count": len(diff["missing_on_fly"]),
        "already_on_fly_count": len(diff["already_on_fly"]),
        "missing_on_fly": [
            entry.get("canonical_key", "") for entry in diff["missing_on_fly"]
        ],
        "already_on_fly": diff["already_on_fly"],
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--local-srs", type=Path, default=DEFAULT_LOCAL_SRS)
    parser.add_argument("--server-base", default=DEFAULT_SERVER_BASE)
    parser.add_argument("--api-key", default="")
    parser.add_argument("--report-out", type=Path)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--confirm-apply", action="store_true")
    parser.add_argument("--report-dir", type=Path, default=DEFAULT_REPORT_DIR)
    args = parser.parse_args()

    _load_dotenv(ROOT / ".env")
    api_key = args.api_key or os.environ.get("ANDIAMO_SERVER_PASSCODE") or os.environ.get(
        "LESSON_API_KEY", ""
    )
    local_store = load_local_store(args.local_srs)
    server_words = fetch_server_words(args.server_base, api_key)
    diff = diff_local_to_server(local_store, server_words)
    summary = summarize(diff)

    if args.report_out:
        write_json(args.report_out, summary)

    print(json.dumps(summary, ensure_ascii=False, indent=2))

    if not args.apply:
        print("Dry run only. No words were synced.")
        return 0
    if not args.confirm_apply:
        print("Refusing apply without --confirm-apply. No words were synced.")
        return 2
    if not diff["missing_on_fly"]:
        print("No missing words to sync. No snapshot or apply log was written.")
        return 0

    timestamp = _timestamp()
    snapshot_path = args.report_dir / f"fly_snapshot_{timestamp}.json"
    log_path = args.report_dir / f"local_to_fly_apply_{timestamp}.jsonl"
    write_json(snapshot_path, {"server_base": args.server_base, "words": server_words})
    result = apply_missing_entries(
        server_base=args.server_base,
        api_key=api_key,
        entries=diff["missing_on_fly"],
        log_path=log_path,
    )
    print(json.dumps({"snapshot_path": str(snapshot_path), **result}, ensure_ascii=False, indent=2))
    return 1 if result["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
