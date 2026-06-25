"""Backfill B1 production assets for eligible SRS words.

Run from the repo root after setting OPENAI_API_KEY, for example:
    python translation_helper/tools/backfill_production_assets.py --limit 20
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

HELPER_DIR = Path(__file__).resolve().parents[1]
if str(HELPER_DIR) not in sys.path:
    sys.path.insert(0, str(HELPER_DIR))

import cost_ledger
import production_assets
import production_eligibility
import vocab_store


def _default_srs_path() -> Path:
    return HELPER_DIR / "srs_vocab.json"


def _default_data_dir() -> Path:
    return HELPER_DIR


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--srs-path", default=str(_default_srs_path()))
    parser.add_argument("--data-dir", default=str(_default_data_dir()))
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    ledger = cost_ledger.CostLedger(args.data_dir)
    store = vocab_store._read_srs_file(args.srs_path)
    attempted = 0
    repaired = 0

    for key, entry in store.items():
        if attempted >= args.limit:
            break
        if not isinstance(entry, dict) or not production_eligibility.is_eligible(entry):
            continue
        ready = production_assets.assets_are_ready(entry.get("production_assets"))
        if ready and not args.force:
            continue

        attempted += 1
        result = production_assets.generate_if_missing(
            args.srs_path,
            key,
            ledger,
            lock_path=args.srs_path + ".lock",
            force=args.force or entry.get("generation_status") in ("complete", "failed", "pending"),
        )
        if result["status"] in ("complete", "already_complete"):
            repaired += 1
            print(f"ready {key}")
        else:
            print(f"{result['status']} {key}")

    print(f"attempted={attempted} ready={repaired}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
