"""Analytics metrics for per-milestone rollout gates.

Each milestone wires its specific gate metric before DoD.

  * Milestone A — lazy_generation_success_rate (in-process counter).
  * Milestone C — gate-C derived metrics computed from production_attempts
        JSONL plus a file-backed counter for server-side rejections that
        don't write to the JSONL log:
            - local_eval_success_rate
            - recovered_false_positive_rate
"""

from __future__ import annotations

import fcntl
import json
import logging
import os
import threading
from typing import Any

import production_attempts

logger = logging.getLogger(__name__)

VALID_VOICE_GRADES = frozenset({"fast", "good", "slow", "again"})
VALID_TEXT_GRADES = frozenset({"correct", "needs_work", "again"})
VALID_GRADES = VALID_VOICE_GRADES | VALID_TEXT_GRADES | {"recovered"}

GATE_C_COUNTER_FILE = "analytics_counters.json"


class MetricsCollector:
    """Thread-safe in-memory metrics collector (Milestone A)."""

    def __init__(self) -> None:
        self._counters: dict[str, int] = {}
        self._lock = threading.Lock()

    def increment(self, name: str, amount: int = 1) -> None:
        with self._lock:
            self._counters[name] = self._counters.get(name, 0) + amount

    def get(self, name: str) -> int:
        with self._lock:
            return self._counters.get(name, 0)

    def get_all(self) -> dict[str, int]:
        with self._lock:
            return dict(self._counters)

    def rate(self, success_name: str, total_name: str) -> float | None:
        with self._lock:
            total = self._counters.get(total_name, 0)
            if total == 0:
                return None
            success = self._counters.get(success_name, 0)
            return success / total

    def reset(self) -> None:
        with self._lock:
            self._counters.clear()

    def snapshot(self) -> dict[str, Any]:
        counters = self.get_all()
        rates: dict[str, float | None] = {}
        gen_total = counters.get("lazy_generation_total", 0)
        if gen_total > 0:
            rates["lazy_generation_success_rate"] = (
                counters.get("lazy_generation_success", 0) / gen_total
            )
        return {"counters": counters, "rates": rates}


_global_collector = MetricsCollector()


def get_collector() -> MetricsCollector:
    return _global_collector


# ─── Gate-C: file-backed counters (cross-worker safe) ───


def _counter_path(data_dir: str) -> str:
    return os.path.join(data_dir, GATE_C_COUNTER_FILE)


def _read_gate_c_counters(path: str) -> dict[str, int]:
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return {}
        return {k: int(v) for k, v in data.items() if isinstance(v, (int, float))}
    except (json.JSONDecodeError, OSError, ValueError):
        logger.warning("Corrupted counter file %s — returning empty", path)
        return {}


def _write_gate_c_counters(path: str, counters: dict[str, int]) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(counters, f)
    os.replace(tmp, path)


def increment_gate_c(data_dir: str, counter_name: str, delta: int = 1) -> int:
    """Atomically increment a gate-C counter and return the new value."""
    path = _counter_path(data_dir)
    if delta == 0:
        return _read_gate_c_counters(path).get(counter_name, 0)

    lock_path = path + ".lock"
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(lock_path, "w") as fd:
        fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            counters = _read_gate_c_counters(path)
            counters[counter_name] = counters.get(counter_name, 0) + delta
            _write_gate_c_counters(path, counters)
            return counters[counter_name]
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)


def read_gate_c_counter(data_dir: str, counter_name: str) -> int:
    return _read_gate_c_counters(_counter_path(data_dir)).get(counter_name, 0)


def compute_local_eval_success_rate(
    attempts_dir: str,
    *,
    user_id: str | None = None,
) -> dict[str, Any]:
    """Compute local-eval success rate from production_attempts JSONL.

    Numerator: `evaluate` events with grade in VALID_GRADES.
    Denominator: `evaluate` events with evaluation_source == "local".

    NOTE: This metric is wired against the frozen JSONL schema (§1.5.3) but
    becomes meaningful only once Milestone D ships the `/review/production/evaluate`
    route that emits `evaluate` events. Until then this returns
    {"rate": 0.0, "denominator": 0}.
    """
    lines = production_attempts.read_lines(attempts_dir)
    total = 0
    success = 0
    for line in lines:
        if line.get("event") != "evaluate":
            continue
        if line.get("evaluation_source") != "local":
            continue
        if user_id is not None and line.get("user_id") != user_id:
            continue
        total += 1
        if line.get("grade") in VALID_GRADES:
            success += 1
    rate = (success / total) if total else 0.0
    return {
        "metric": "local_eval_success_rate",
        "rate": rate,
        "numerator": success,
        "denominator": total,
    }


def compute_recovered_detection_false_positive_rate(
    data_dir: str,
    attempts_dir: str,
) -> dict[str, Any]:
    """Compute Recovered detection false-positive rate (gate-C).

    Numerator: counter `recovered_invalid_count` (RECOVERED_INVALID rejections).
    Denominator: numerator + count of accepted `record` events with grade=="recovered".

    Note: per-user filtering is intentionally not supported — the rejection
    counter is global because rejected requests do not write a JSONL line
    that we could attribute to a user. Per-user breakdown would require a
    separate counters-per-user file.
    """
    invalid = read_gate_c_counter(data_dir, "recovered_invalid_count")
    lines = production_attempts.read_lines(attempts_dir)
    valid = 0
    for line in lines:
        if line.get("event") != "record":
            continue
        if line.get("grade") != "recovered":
            continue
        valid += 1

    denominator = valid + invalid
    rate = (invalid / denominator) if denominator else 0.0
    return {
        "metric": "recovered_detection_false_positive_rate",
        "rate": rate,
        "numerator": invalid,
        "denominator": denominator,
    }


# ─── Gate-F metrics (F.5) ───


def compute_reading_boost_completion_rate(data_dir: str) -> dict[str, Any]:
    """Reading-boost completion rate (gate-F).

    Numerator: counter `reading_boost_completed`.
    Denominator: counter `reading_boost_started`.
    """
    started = read_gate_c_counter(data_dir, "reading_boost_started")
    completed = read_gate_c_counter(data_dir, "reading_boost_completed")
    rate = (completed / started) if started else 0.0
    return {
        "metric": "reading_boost_completion_rate",
        "rate": rate,
        "numerator": completed,
        "denominator": started,
    }


def compute_downstream_scenario_success_lift_pp(
    attempts_dir: str,
) -> dict[str, Any]:
    """Compare scenario success rate post-RB vs baseline (gate-F).

    Approximation pending real RB→scenario session linkage:
      - Baseline: success rate of `record` events with prompt_id starting with 'variation_' or 'paraphrase_'
        AND no nearby preceding RB event.
      - Post-RB: same kind of records that follow an RB completion within the same session_id.

    Until full linkage tracking lands, returns a coarse-grained delta.
    """
    lines = production_attempts.read_lines(attempts_dir)
    base_total = 0
    base_success = 0
    rb_total = 0
    rb_success = 0
    sessions_with_rb: set[str] = set()
    for line in lines:
        prompt_id = str(line.get("prompt_id") or "")
        if prompt_id.startswith("reading_boost"):
            sid = line.get("session_id")
            if sid:
                sessions_with_rb.add(sid)

    for line in lines:
        if line.get("event") != "record":
            continue
        prompt_id = str(line.get("prompt_id") or "")
        if not (prompt_id.startswith("variation_") or prompt_id.startswith("paraphrase_")):
            continue
        is_success = line.get("grade") in ("correct", "good", "fast")
        if line.get("session_id") in sessions_with_rb:
            rb_total += 1
            if is_success:
                rb_success += 1
        else:
            base_total += 1
            if is_success:
                base_success += 1

    baseline_rate = (base_success / base_total) if base_total else 0.0
    rb_rate = (rb_success / rb_total) if rb_total else 0.0
    lift_pp = (rb_rate - baseline_rate) * 100
    return {
        "metric": "downstream_scenario_success_lift_pp",
        "lift_pp": lift_pp,
        "baseline_rate": baseline_rate,
        "post_rb_rate": rb_rate,
        "baseline_n": base_total,
        "post_rb_n": rb_total,
    }


# ─── Gate-G metrics (G.5) ───


def compute_session_start_rate(data_dir: str) -> dict[str, Any]:
    """Session start rate (gate-G).

    Numerator: counter `session_started` (incremented when client opens
    Daily Review and clicks "Start").
    Denominator: counter `session_offered` (incremented when Daily Review
    intro is shown with a non-zero card count).
    """
    started = read_gate_c_counter(data_dir, "session_started")
    offered = read_gate_c_counter(data_dir, "session_offered")
    rate = (started / offered) if offered else 0.0
    return {
        "metric": "session_start_rate",
        "rate": rate,
        "numerator": started,
        "denominator": offered,
    }


def get_gate_g_complaint_count(data_dir: str) -> int:
    """Placeholder for §22.1 user_complaint_rate (G.5).

    Until Polish wires real telemetry, this just returns the value of the
    `user_complaint_count` counter (incremented manually via Settings →
    Diagnostics in the app).
    """
    return read_gate_c_counter(data_dir, "user_complaint_count")


def get_gate_g_badge_confusion(data_dir: str) -> int:
    """Placeholder for §22.1 badge_confusion_incidents (G.5)."""
    return read_gate_c_counter(data_dir, "badge_confusion_incidents")


# ─── Polish §22.1 dashboard counters (P.1) ───


def compute_session_fatigue_trigger_rate(data_dir: str) -> dict[str, Any]:
    """Rate at which session fatigue boosts fired during a session.

    Numerator: counter `session_fatigue_trigger_count` (incremented client-side
    when getFatigueLevel returns a boost — see app/utils/sessionFatigue.js).
    Denominator: counter `session_started`.
    """
    triggers = read_gate_c_counter(data_dir, "session_fatigue_trigger_count")
    sessions = read_gate_c_counter(data_dir, "session_started")
    rate = (triggers / sessions) if sessions else 0.0
    return {
        "metric": "session_fatigue_trigger_rate",
        "rate": rate,
        "numerator": triggers,
        "denominator": sessions,
    }


def compute_shadow_cap_hit_rate(data_dir: str) -> dict[str, Any]:
    """Rate at which charges crossed the shadow cap (default 80% of real cap).

    Numerator: `cost_shadow_cap_hits` (incremented in cost_ledger.pre_charge
    when projected_cost would push user_today_total above shadow_cap_ratio * cap).
    Denominator: `cost_charges_total`.
    """
    hits = read_gate_c_counter(data_dir, "cost_shadow_cap_hits")
    charges = read_gate_c_counter(data_dir, "cost_charges_total")
    rate = (hits / charges) if charges else 0.0
    return {
        "metric": "shadow_cap_hit_rate",
        "rate": rate,
        "numerator": hits,
        "denominator": charges,
    }


def get_dropped_events_count(data_dir: str) -> int:
    """Total offline-queue events dropped to date (P.2 client increments via
    /internal/diagnostics/dropped-events; here we just read the counter)."""
    return read_gate_c_counter(data_dir, "dropped_events_count")
