"""sha256-keyed cluster cache (§1.5.4, E.1).

Cluster generation is expensive (LLM call per cluster), so we cache the
result keyed by sha256 of the canonical input fields. On cache hit, the
session intro returns immediately; on miss the precompute job queue (E.2)
generates asynchronously.

Storage layout:
    data/cluster_cache/<sha256_hex>.json

Atomic writes via tmp+rename under a flock so concurrent writers cannot
produce a partial file.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import logging
import os
from typing import Any

logger = logging.getLogger(__name__)


def _cache_dir(data_dir: str) -> str:
    return os.path.join(data_dir, "cluster_cache")


def _cache_path(data_dir: str, key: str) -> str:
    return os.path.join(_cache_dir(data_dir), f"{key}.json")


def _lock_path(data_dir: str, key: str) -> str:
    return os.path.join(_cache_dir(data_dir), f"{key}.lock")


def compute_key(
    target_words: list[str],
    *,
    cluster_type: str = "production",
    extra: dict[str, Any] | None = None,
) -> str:
    """Compute the sha256 cache key for a cluster.

    Per §1.5.4: key is sha256 of canonical JSON of
    {target_words: sorted, cluster_type, ...extra}.
    """
    payload: dict[str, Any] = {
        "target_words": sorted(target_words),
        "cluster_type": cluster_type,
    }
    if extra:
        payload["extra"] = dict(sorted(extra.items()))
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def read(data_dir: str, key: str) -> dict[str, Any] | None:
    """Read a cached cluster payload. Returns None on miss."""
    path = _cache_path(data_dir, key)
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return data
        return None
    except (json.JSONDecodeError, OSError):
        logger.warning("Corrupted cluster cache file %s — treating as miss", path)
        return None


def write(data_dir: str, key: str, payload: dict[str, Any]) -> str:
    """Atomically write a cluster payload under flock. Returns the cache path."""
    cache_dir = _cache_dir(data_dir)
    os.makedirs(cache_dir, exist_ok=True)
    lock = _lock_path(data_dir, key)
    path = _cache_path(data_dir, key)
    with open(lock, "w") as fd:
        fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False)
            os.replace(tmp, path)
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    return path


def delete(data_dir: str, key: str) -> bool:
    """Remove a cached entry. Returns True if it existed."""
    path = _cache_path(data_dir, key)
    if os.path.exists(path):
        os.remove(path)
        return True
    return False
