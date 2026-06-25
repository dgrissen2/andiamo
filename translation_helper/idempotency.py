"""Idempotency enforcement for /record and /evaluate (§1.5.5, ADR-004).

Two file-backed dedupe namespaces with 24h TTL:
  - data/dedupe_record.json   → keyed by attempt_id
  - data/dedupe_evaluate.json → keyed by evaluation_id

Plus a uniqueness map for (user_id, key, session_id, attempt_number):
  - data/idempotency_uniqueness.json
  - Rebuilt on startup from production_attempts JSONL
"""

from __future__ import annotations

import contextlib
import datetime
import fcntl
import json
import logging
import os
from collections.abc import Callable, Generator
from typing import Any, TypeVar

_T = TypeVar("_T")

import production_attempts  # noqa: E402

logger = logging.getLogger(__name__)

_TTL_HOURS = 24


def _now_utc() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def _read_json(path: str) -> dict[str, Any]:
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)  # type: ignore[no-any-return]
    except (json.JSONDecodeError, OSError):
        logger.critical("Corrupted JSON file %s — returning empty dict (fail-open)", path)
        return {}


def _write_json(path: str, data: dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, path)


def _prune_expired(dedupe: dict[str, Any], now: datetime.datetime) -> dict[str, Any]:
    """Remove entries older than TTL."""
    cutoff = (now - datetime.timedelta(hours=_TTL_HOURS)).isoformat()
    return {k: v for k, v in dedupe.items() if v.get("ts", "") > cutoff}


class IdempotencyStore:
    """File-backed idempotency enforcement with flock serialization."""

    def __init__(self, data_dir: str, lock_path: str | None = None) -> None:
        self.data_dir = data_dir
        self.record_path = os.path.join(data_dir, "dedupe_record.json")
        self.evaluate_path = os.path.join(data_dir, "dedupe_evaluate.json")
        self.uniqueness_path = os.path.join(data_dir, "idempotency_uniqueness.json")
        self.lock_path = lock_path or os.path.join(data_dir, "idempotency.lock")
        self.attempts_dir: str | None = None

    def _with_lock(self, fn: Callable[[], _T]) -> _T:
        os.makedirs(os.path.dirname(self.lock_path), exist_ok=True)
        with open(self.lock_path, "w") as fd:
            fcntl.flock(fd, fcntl.LOCK_EX)
            try:
                return fn()
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)

    @contextlib.contextmanager
    def hold_lock(self) -> Generator[None, None, None]:
        """Hold the idempotency flock for a caller-controlled critical section.

        Use with check_record_raw / commit_record_raw to make the
        entire check → mutate → commit sequence atomic.
        """
        os.makedirs(os.path.dirname(self.lock_path), exist_ok=True)
        with open(self.lock_path, "w") as fd:
            fcntl.flock(fd, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)

    # ─── /record raw (lock-free) variants ───

    def check_record_raw(
        self,
        attempt_id: str,
        user_id: str,
        key: str,
        session_id: str,
        attempt_number: int,
    ) -> dict[str, Any]:
        """Check /record idempotency without acquiring the lock.

        Caller must hold the lock via hold_lock().
        """
        now = _now_utc()
        uniqueness = _read_json(self.uniqueness_path)
        if not uniqueness and os.path.exists(self.uniqueness_path) and self.attempts_dir:
            logger.warning("Uniqueness map empty/corrupted — rebuilding from JSONL")
            self._rebuild_uniqueness_raw()
            uniqueness = _read_json(self.uniqueness_path)
        record_dedupe = _prune_expired(_read_json(self.record_path), now)

        ukey = f"{user_id}\x1f{key}\x1f{session_id}"

        existing = uniqueness.get(ukey, {})
        if existing:
            latest = max(int(an) for an in existing.keys())
            if attempt_number < latest:
                return {
                    "accepted": False,
                    "deduped": True,
                    "reason": "regression",
                    "status_code": 409,
                }

        an_key = str(attempt_number)
        if an_key in existing:
            prev_attempt_id = existing[an_key].get("attempt_id")
            if prev_attempt_id and prev_attempt_id != attempt_id:
                return {
                    "accepted": False,
                    "deduped": True,
                    "reason": "duplicate_attempt_number",
                    "status_code": 409,
                }

        if attempt_id in record_dedupe:
            return {
                "accepted": False,
                "deduped": True,
                "reason": None,
                "cached_result": record_dedupe[attempt_id].get("result"),
                "status_code": 200,
            }

        return {"accepted": True, "deduped": False, "reason": None}

    def commit_record_raw(
        self,
        attempt_id: str,
        user_id: str,
        key: str,
        session_id: str,
        attempt_number: int,
        result: dict[str, Any] | None = None,
    ) -> None:
        """Record accepted attempt without acquiring the lock.

        Caller must hold the lock via hold_lock().
        """
        now = _now_utc()
        record_dedupe = _prune_expired(_read_json(self.record_path), now)
        uniqueness = _read_json(self.uniqueness_path)

        record_dedupe[attempt_id] = {
            "ts": now.isoformat(),
            "result": result,
        }

        ukey = f"{user_id}\x1f{key}\x1f{session_id}"
        if ukey not in uniqueness:
            uniqueness[ukey] = {}
        uniqueness[ukey][str(attempt_number)] = {
            "attempt_id": attempt_id,
            "ts": now.isoformat(),
        }

        _write_json(self.record_path, record_dedupe)
        _write_json(self.uniqueness_path, uniqueness)

    # ─── /record locked convenience methods ───

    def check_record(
        self,
        attempt_id: str,
        user_id: str,
        key: str,
        session_id: str,
        attempt_number: int,
    ) -> dict[str, Any]:
        """Check /record idempotency (self-locking)."""

        def _check() -> dict[str, Any]:
            return self.check_record_raw(
                attempt_id,
                user_id,
                key,
                session_id,
                attempt_number,
            )

        return self._with_lock(_check)

    def commit_record(
        self,
        attempt_id: str,
        user_id: str,
        key: str,
        session_id: str,
        attempt_number: int,
        result: dict[str, Any] | None = None,
    ) -> None:
        """Record accepted attempt (self-locking)."""

        def _commit() -> None:
            self.commit_record_raw(
                attempt_id,
                user_id,
                key,
                session_id,
                attempt_number,
                result,
            )

        self._with_lock(_commit)

    # ─── /evaluate precedence (§1.5.5) ───

    def claim_evaluate(self, evaluation_id: str) -> dict[str, Any]:
        """Atomically claim an evaluation before side effects.

        The caller must claim before budget charge or LLM work. A completed
        duplicate returns the cached result; an in-flight duplicate returns a
        deduped in-progress verdict so it cannot double-spend.
        """

        def _check() -> dict[str, Any]:
            now = _now_utc()
            eval_dedupe = _prune_expired(_read_json(self.evaluate_path), now)

            if evaluation_id in eval_dedupe:
                status = eval_dedupe[evaluation_id].get("status", "complete")
                if status == "pending":
                    return {
                        "accepted": False,
                        "deduped": True,
                        "reason": "in_progress",
                        "status_code": 202,
                    }
                return {
                    "accepted": False,
                    "deduped": True,
                    "cached_result": eval_dedupe[evaluation_id].get("result"),
                    "status_code": 200,
                }

            eval_dedupe[evaluation_id] = {
                "ts": now.isoformat(),
                "status": "pending",
                "result": None,
            }
            _write_json(self.evaluate_path, eval_dedupe)
            return {"accepted": True, "deduped": False}

        return self._with_lock(_check)

    def check_evaluate(self, evaluation_id: str) -> dict[str, Any]:
        """Backward-compatible alias for claiming an evaluation."""
        return self.claim_evaluate(evaluation_id)

    def commit_evaluate(
        self,
        evaluation_id: str,
        result: dict[str, Any] | None = None,
    ) -> None:
        """Record accepted evaluation in dedupe map."""

        def _commit() -> None:
            now = _now_utc()
            eval_dedupe = _prune_expired(_read_json(self.evaluate_path), now)
            eval_dedupe[evaluation_id] = {
                "ts": now.isoformat(),
                "status": "complete",
                "result": result,
            }
            _write_json(self.evaluate_path, eval_dedupe)

        self._with_lock(_commit)

    def release_evaluate(self, evaluation_id: str) -> None:
        """Release an in-flight evaluation claim after a non-committed failure."""

        def _release() -> None:
            eval_dedupe = _read_json(self.evaluate_path)
            existing = eval_dedupe.get(evaluation_id)
            if isinstance(existing, dict) and existing.get("status") == "pending":
                eval_dedupe.pop(evaluation_id, None)
                _write_json(self.evaluate_path, eval_dedupe)

        self._with_lock(_release)

    # ─── Rebuild on startup (ADR-004) ───

    def _rebuild_uniqueness_raw(self) -> int:
        """Rebuild uniqueness map without acquiring lock (caller holds it)."""
        if not self.attempts_dir:
            return 0
        months = production_attempts.list_months(self.attempts_dir)
        lines = production_attempts.read_lines(self.attempts_dir, months=months)
        uniqueness: dict[str, dict[str, dict[str, str]]] = {}

        for line in lines:
            if line.get("event") != "record":
                continue
            uid = line.get("user_id", "")
            k = line.get("key", "")
            sid = line.get("session_id", "")
            an = line.get("attempt_number")
            aid = line.get("attempt_id", "")
            ts = line.get("ts", "")

            if not all([uid, k, sid, an is not None, aid]):
                continue

            ukey = f"{uid}\x1f{k}\x1f{sid}"
            if ukey not in uniqueness:
                uniqueness[ukey] = {}
            uniqueness[ukey][str(an)] = {"attempt_id": aid, "ts": ts}

        _write_json(self.uniqueness_path, uniqueness)
        return len(uniqueness)

    def rebuild_from_attempts(self, attempts_dir: str) -> int:
        """Rebuild uniqueness map from all persisted monthly JSONL shards.

        Returns the number of uniqueness entries rebuilt.
        """
        self.attempts_dir = attempts_dir

        def _rebuild() -> int:
            return self._rebuild_uniqueness_raw()

        return self._with_lock(_rebuild)

    # ─── Polish P.4: TTL pruning of uniqueness map ───

    def prune_uniqueness_map(
        self,
        now: datetime.datetime | None = None,
        ttl_days: int = 14,
    ) -> int:
        """Drop uniqueness entries older than `ttl_days` (P.4 v1.3).

        The uniqueness map grows unbounded as users practice. Entries are
        only used to reject duplicate (user, key, session, attempt_number)
        replays — once the session is well past, they're dead weight.
        Default 14 days covers the longest plausible offline-replay
        window (the offline queue itself caps at ~5 MB / a few thousand
        entries, all stamped within a couple weeks).

        Returns the number of attempt-number entries removed.
        """
        if ttl_days <= 0:
            raise ValueError("ttl_days must be a positive integer")
        cutoff_dt = (now or _now_utc()) - datetime.timedelta(days=ttl_days)
        cutoff_iso = cutoff_dt.isoformat()

        def _prune() -> int:
            uniqueness = _read_json(self.uniqueness_path)
            if not uniqueness:
                return 0
            removed = 0
            new_map: dict[str, dict[str, Any]] = {}
            for ukey, attempt_map in uniqueness.items():
                if not isinstance(attempt_map, dict):
                    continue
                kept: dict[str, Any] = {}
                for an, entry in attempt_map.items():
                    if not isinstance(entry, dict):
                        removed += 1
                        continue
                    ts = entry.get("ts", "")
                    if isinstance(ts, str) and ts and ts >= cutoff_iso:
                        kept[an] = entry
                    else:
                        removed += 1
                if kept:
                    new_map[ukey] = kept
            _write_json(self.uniqueness_path, new_map)
            return removed

        return self._with_lock(_prune)
