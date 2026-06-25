"""Per-user state file storage (F.1).

Each user has a JSON file at `data/users/<user_id>.json` that tracks:
  - clusters_seen: set of scenario_cluster_id strings (sha256 hex)
  - other forward-compatible fields can be added without migration

All mutating ops run under a per-user flock so concurrent appends from
different Gunicorn workers don't lose entries.
"""

from __future__ import annotations

import fcntl
import json
import logging
import os
import re
from typing import Any

logger = logging.getLogger(__name__)

_USER_ID_RE = re.compile(r"^[a-zA-Z0-9_-]+$")
_SCENARIO_CLUSTER_ID_RE = re.compile(r"^[a-f0-9]{64}$")
MAX_CLUSTERS_SEEN = 1000


def _validate_user_id(user_id: str) -> None:
    if not user_id or not _USER_ID_RE.match(user_id):
        raise ValueError(f"invalid user_id: {user_id!r}")


def _users_dir(data_dir: str) -> str:
    return os.path.join(data_dir, "users")


def _user_path(data_dir: str, user_id: str) -> str:
    return os.path.join(_users_dir(data_dir), f"{user_id}.json")


def _lock_path(data_dir: str, user_id: str) -> str:
    return os.path.join(_users_dir(data_dir), f"{user_id}.lock")


def _read_unlocked(path: str) -> dict[str, Any]:
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, OSError):
        logger.warning("Corrupted user file %s — returning empty", path)
        return {}


def _write_unlocked(path: str, data: dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, path)


def read_user(data_dir: str, user_id: str) -> dict[str, Any]:
    _validate_user_id(user_id)
    return _read_unlocked(_user_path(data_dir, user_id))


def read_clusters_seen(data_dir: str, user_id: str) -> list[str]:
    user = read_user(data_dir, user_id)
    seen = user.get("clusters_seen") or []
    if not isinstance(seen, list):
        return []
    return [
        s
        for s in seen
        if isinstance(s, str) and _SCENARIO_CLUSTER_ID_RE.match(s)
    ]


def add_cluster_seen(data_dir: str, user_id: str, scenario_cluster_id: str) -> list[str]:
    """Atomically append a cluster_id to the user's clusters_seen list.

    Returns the new clusters_seen list. No-op if already present.
    """
    _validate_user_id(user_id)
    if not isinstance(scenario_cluster_id, str) or not _SCENARIO_CLUSTER_ID_RE.match(
        scenario_cluster_id
    ):
        raise ValueError("scenario_cluster_id must be a 64-character lowercase hex string")

    users_dir = _users_dir(data_dir)
    os.makedirs(users_dir, exist_ok=True)
    path = _user_path(data_dir, user_id)
    lock = _lock_path(data_dir, user_id)

    with open(lock, "w") as fd:
        fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            user = _read_unlocked(path)
            seen_raw = user.get("clusters_seen") or []
            seen = (
                [
                    s
                    for s in seen_raw
                    if isinstance(s, str) and _SCENARIO_CLUSTER_ID_RE.match(s)
                ]
                if isinstance(seen_raw, list)
                else []
            )
            if scenario_cluster_id not in seen:
                if len(seen) >= MAX_CLUSTERS_SEEN:
                    raise ValueError("clusters_seen limit exceeded")
                seen.append(scenario_cluster_id)
                user["clusters_seen"] = seen
                _write_unlocked(path, user)
            return list(seen)
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
