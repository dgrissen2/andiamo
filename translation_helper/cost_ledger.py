"""Cost ceiling enforcement for LLM calls (§1.5.7).

Pre-D (Milestones A–C): global env-var cap COST_PRE_LEDGER_DAILY_CAP_USD.
Post-D (this module): per-user-day ledger with charge/settle/refund semantics.

Pattern (ADR-002 + ADR-004):
    1. `pre_charge(user_id, projected_usd)` reserves budget under flock,
       returns charge_id. Raises BudgetExceededError if cap would be exceeded.
    2. Caller invokes the LLM.
    3. On success: `settle(charge_id, actual_usd)` adjusts the ledger
       (refunds difference if actual < projected).
    4. On failure: `refund(charge_id)` removes the reservation.

All transitions run under a single flock so two workers cannot both pass
the cap check before either commits.
"""

from __future__ import annotations

import datetime
import fcntl
import json
import logging
import os
from collections.abc import Callable
from typing import Any, TypeVar

_T = TypeVar("_T")

logger = logging.getLogger(__name__)

DEFAULT_DAILY_CAP_USD = 0.05
DEFAULT_USER_DAILY_CAP_USD = 1.00
DEFAULT_GLOBAL_DAILY_CAP_USD = 0.0
DEFAULT_SHADOW_CAP_RATIO = 0.8  # P.1 §22.1: shadow cap fires at 80% of real cap


def _now_utc() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def _today_str() -> str:
    return _now_utc().strftime("%Y-%m-%d")


class CostLedger:
    """Flock-serialized daily cost tracking."""

    def __init__(self, data_dir: str, lock_path: str | None = None) -> None:
        self.data_dir = data_dir
        self.ledger_path = os.path.join(data_dir, "cost_ledger.json")
        self.lock_path = lock_path or os.path.join(data_dir, "cost.lock")
        self.daily_cap_usd = float(
            os.environ.get("COST_PRE_LEDGER_DAILY_CAP_USD", str(DEFAULT_DAILY_CAP_USD))
        )

    def _with_lock(self, fn: Callable[[], _T]) -> _T:
        os.makedirs(os.path.dirname(self.lock_path), exist_ok=True)
        with open(self.lock_path, "w") as fd:
            fcntl.flock(fd, fcntl.LOCK_EX)
            try:
                return fn()
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)

    def _read_ledger(self) -> dict[str, Any]:
        if not os.path.exists(self.ledger_path):
            return {}
        try:
            with open(self.ledger_path, "r", encoding="utf-8") as f:
                return json.load(f)  # type: ignore[no-any-return]
        except (json.JSONDecodeError, OSError):
            logger.critical("Corrupted cost ledger %s — returning empty dict", self.ledger_path)
            return {}

    def _write_ledger(self, data: dict[str, Any]) -> None:
        os.makedirs(os.path.dirname(self.ledger_path), exist_ok=True)
        tmp = self.ledger_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, self.ledger_path)

    def get_today_spend(self) -> float:
        """Return total spend for today (UTC) across all users."""

        def _read() -> float:
            ledger = self._read_ledger()
            today = _today_str()
            return float(ledger.get(today, {}).get("total_usd", 0.0))

        return self._with_lock(_read)

    @staticmethod
    def _validate_cost(cost_usd: float) -> None:
        import math as _math

        if not _math.isfinite(cost_usd) or cost_usd < 0:
            raise ValueError(f"cost_usd must be a finite non-negative number, got {cost_usd!r}")

    def check_budget(self, projected_cost_usd: float) -> bool:
        """Check if projected cost fits within today's budget.

        Returns True if the cost is within budget, False if it would exceed.
        """
        self._validate_cost(projected_cost_usd)

        def _check() -> bool:
            ledger = self._read_ledger()
            today = _today_str()
            current: float = float(ledger.get(today, {}).get("total_usd", 0.0))
            return (current + projected_cost_usd) <= self.daily_cap_usd

        return self._with_lock(_check)

    def record_charge(self, cost_usd: float, description: str = "") -> float:
        """Record an LLM charge. Returns new total for today.

        Raises BudgetExceededError if charge would exceed cap.
        """
        self._validate_cost(cost_usd)

        def _charge() -> float:
            ledger = self._read_ledger()
            today = _today_str()
            day_entry = ledger.get(today, {"total_usd": 0.0, "charges": []})
            new_total: float = float(day_entry["total_usd"]) + cost_usd

            if new_total > self.daily_cap_usd:
                raise BudgetExceededError(
                    f"Daily cap ${self.daily_cap_usd:.2f} would be exceeded "
                    f"(current ${day_entry['total_usd']:.4f} + ${cost_usd:.4f})"
                )

            day_entry["total_usd"] = new_total
            day_entry["charges"].append(
                {
                    "ts": _now_utc().isoformat(),
                    "cost_usd": cost_usd,
                    "description": description,
                }
            )
            ledger[today] = day_entry
            self._write_ledger(ledger)
            return new_total

        return self._with_lock(_charge)

    # ─── Per-user-day ledger (Milestone D) ───

    def _user_cap_usd(self) -> float:
        return float(
            os.environ.get("USER_DAILY_CAP_USD", str(DEFAULT_USER_DAILY_CAP_USD))
        )

    def _global_cap_usd(self) -> float:
        return float(
            os.environ.get("GLOBAL_DAILY_CAP_USD", str(DEFAULT_GLOBAL_DAILY_CAP_USD))
        )

    def _shadow_metrics_dir(self) -> str:
        """Where to record shadow-cap hits. Defaults to the ledger's data dir."""
        return self.data_dir

    def _user_today_total(self, ledger: dict[str, Any], user_id: str) -> float:
        today = _today_str()
        users = ledger.get(today, {}).get("users", {})
        return float(users.get(user_id, {}).get("total_usd", 0.0))

    def get_user_today_spend(self, user_id: str) -> float:
        """Return total settled+pending spend for the user today."""

        def _read() -> float:
            ledger = self._read_ledger()
            return self._user_today_total(ledger, user_id)

        return self._with_lock(_read)

    def pre_charge(
        self,
        user_id: str,
        projected_cost_usd: float,
        description: str = "",
    ) -> str:
        """Reserve budget for a pending LLM call.

        Returns a charge_id. Raises BudgetExceededError if the projected
        cost would push the user over their daily cap. Caller must
        eventually call settle() or refund().
        """
        self._validate_cost(projected_cost_usd)
        if not user_id:
            raise ValueError("user_id is required for pre_charge")

        import uuid

        cap = self._user_cap_usd()
        shadow_data_dir = self._shadow_metrics_dir()
        shadow_ratio = float(
            os.environ.get("COST_SHADOW_CAP_RATIO", str(DEFAULT_SHADOW_CAP_RATIO))
        )
        charge_id = uuid.uuid4().hex

        def _reserve() -> str:
            ledger = self._read_ledger()
            today = _today_str()
            day_entry = ledger.setdefault(today, {"total_usd": 0.0, "charges": [], "users": {}})
            day_entry.setdefault("users", {})
            user_entry = day_entry["users"].setdefault(
                user_id, {"total_usd": 0.0, "pending": {}}
            )
            user_entry.setdefault("pending", {})
            global_cap = self._global_cap_usd()
            current_global = float(day_entry.get("total_usd", 0.0))
            if global_cap > 0 and (current_global + projected_cost_usd) > global_cap:
                raise BudgetExceededError(
                    f"Global cap ${global_cap:.4f} exceeded "
                    f"(current ${current_global:.4f} + ${projected_cost_usd:.4f})"
                )
            current = float(user_entry["total_usd"])
            new_total = current + projected_cost_usd
            if new_total > cap:
                raise BudgetExceededError(
                    f"User {user_id} cap ${cap:.4f} exceeded "
                    f"(current ${current:.4f} + ${projected_cost_usd:.4f})"
                )
            user_entry["total_usd"] = new_total
            user_entry["pending"][charge_id] = {
                "ts": _now_utc().isoformat(),
                "projected_usd": projected_cost_usd,
                "description": description,
            }
            if global_cap > 0:
                day_entry["total_usd"] = current_global + projected_cost_usd
            ledger[today] = day_entry
            self._write_ledger(ledger)
            # P.1 §22.1: shadow-cap & total-charges counters (best-effort).
            # The shadow counter increments only on the charge that *crosses*
            # the threshold (current < threshold AND new_total >= threshold).
            # Subsequent charges above threshold do not re-fire the counter.
            try:
                import analytics_metrics as _am

                _am.increment_gate_c(shadow_data_dir, "cost_charges_total")
                threshold = cap * shadow_ratio
                if current < threshold <= new_total:
                    _am.increment_gate_c(shadow_data_dir, "cost_shadow_cap_hits")
            except Exception:
                pass
            return charge_id

        return self._with_lock(_reserve)

    def settle(self, user_id: str, charge_id: str, actual_cost_usd: float) -> float:
        """Finalize a pending charge with the actual cost.

        If actual < projected, the difference is refunded. If actual > projected,
        the user's running total may exceed cap (allowed — pre-charge already
        committed; over-runs are rare and bounded).
        Returns the user's new today total. No-op if charge_id unknown.
        """
        self._validate_cost(actual_cost_usd)

        def _settle() -> float:
            ledger = self._read_ledger()
            today = _today_str()
            day_entry = ledger.get(today, {})
            users = day_entry.get("users", {})
            user_entry = users.get(user_id)
            if not user_entry:
                return 0.0
            pending = user_entry.get("pending", {})
            reservation = pending.pop(charge_id, None)
            if not reservation:
                return float(user_entry.get("total_usd", 0.0))
            projected: float = float(reservation["projected_usd"])
            delta = actual_cost_usd - projected
            new_total: float = float(user_entry.get("total_usd", 0.0)) + delta
            user_entry["total_usd"] = max(0.0, new_total)
            if self._global_cap_usd() > 0:
                day_entry["total_usd"] = max(
                    0.0,
                    float(day_entry.get("total_usd", 0.0)) + delta,
                )
            user_entry.setdefault("settled", []).append(
                {
                    "ts": _now_utc().isoformat(),
                    "charge_id": charge_id,
                    "actual_usd": actual_cost_usd,
                    "projected_usd": projected,
                }
            )
            users[user_id] = user_entry
            day_entry["users"] = users
            ledger[today] = day_entry
            self._write_ledger(ledger)
            return float(user_entry["total_usd"])

        return self._with_lock(_settle)

    def refund(self, user_id: str, charge_id: str) -> float:
        """Cancel a pending charge entirely (LLM call failed).

        Returns the user's new today total.
        """

        def _refund() -> float:
            ledger = self._read_ledger()
            today = _today_str()
            day_entry = ledger.get(today, {})
            users = day_entry.get("users", {})
            user_entry = users.get(user_id)
            if not user_entry:
                return 0.0
            pending = user_entry.get("pending", {})
            reservation = pending.pop(charge_id, None)
            if not reservation:
                return float(user_entry.get("total_usd", 0.0))
            projected: float = float(reservation["projected_usd"])
            new_total: float = float(user_entry.get("total_usd", 0.0)) - projected
            user_entry["total_usd"] = max(0.0, new_total)
            if self._global_cap_usd() > 0:
                day_entry["total_usd"] = max(
                    0.0,
                    float(day_entry.get("total_usd", 0.0)) - projected,
                )
            users[user_id] = user_entry
            day_entry["users"] = users
            ledger[today] = day_entry
            self._write_ledger(ledger)
            return float(user_entry["total_usd"])

        return self._with_lock(_refund)


class BudgetExceededError(Exception):
    """Raised when an LLM call would exceed the daily cost cap."""
