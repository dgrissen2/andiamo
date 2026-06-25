"""Business logic for POST /review/production/ripcord (§15.6).

Three ripcord actions:
  - skip: mark as deferred, schedule 7 days out
  - practice_tomorrow: keep status, reschedule 1 day
  - downgrade: reset to weak, schedule 1 day (like an Again)
"""

from __future__ import annotations

import datetime
from typing import Any

import production_store
import vocab_store

VALID_ACTIONS = {"skip", "practice_tomorrow", "downgrade"}


def validate_request(data: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if not data.get("key"):
        errors.append("missing required field: key")
    action = data.get("action", "")
    if not action:
        errors.append("missing required field: action")
    elif action not in VALID_ACTIONS:
        errors.append(f"invalid action: {action!r}")
    return errors


def process_ripcord(
    data: dict[str, Any],
    *,
    srs_path: str,
    lock_path: str,
    now_iso: str | None = None,
) -> dict[str, Any]:
    now = now_iso or datetime.datetime.now(datetime.timezone.utc).isoformat()
    key = data["key"]
    action = data["action"]

    entry = production_store.read_entry_for_production(srs_path, key)
    if entry is None:
        return {
            "status_code": 404,
            "body": {"ok": False, "error": "word not found"},
        }

    ps = dict(
        entry.get("production_srs", vocab_store._DEFAULT_PRODUCTION_SRS)
    )

    if action == "skip":
        ps["interval_days"] = 7.0
        ps["next_due_at"] = (
            datetime.datetime.fromisoformat(now)
            + datetime.timedelta(days=7)
        ).isoformat()

    elif action == "practice_tomorrow":
        ps["interval_days"] = 1.0
        ps["next_due_at"] = (
            datetime.datetime.fromisoformat(now)
            + datetime.timedelta(days=1)
        ).isoformat()

    elif action == "downgrade":
        ps["status"] = "weak"
        ps["consecutive_correct"] = 0
        ps["interval_days"] = 1.0
        ps["graduation_eligible"] = False
        ps["next_due_at"] = (
            datetime.datetime.fromisoformat(now)
            + datetime.timedelta(days=1)
        ).isoformat()

    production_store.write_production_state(
        srs_path, key, ps, lock_path=lock_path
    )

    return {
        "status_code": 200,
        "body": {
            "ok": True,
            "action": action,
            "next_due_at": ps.get("next_due_at"),
            "production_status": ps.get("status"),
        },
    }
