"""Tests for Polish §22.1 dashboard counters (P.1)."""

import analytics_metrics
import cost_ledger
import pytest


@pytest.fixture
def data_dir(tmp_path):
    return str(tmp_path)


@pytest.fixture(autouse=True)
def reset_env(monkeypatch):
    monkeypatch.setenv("USER_DAILY_CAP_USD", "1.00")
    monkeypatch.setenv("COST_SHADOW_CAP_RATIO", "0.8")


# ─── session_fatigue_trigger_rate ───


def test_session_fatigue_rate_zero_when_no_sessions(data_dir):
    r = analytics_metrics.compute_session_fatigue_trigger_rate(data_dir)
    assert r["rate"] == 0.0
    assert r["denominator"] == 0


def test_session_fatigue_rate_basic(data_dir):
    analytics_metrics.increment_gate_c(data_dir, "session_started", delta=10)
    analytics_metrics.increment_gate_c(data_dir, "session_fatigue_trigger_count", delta=4)
    r = analytics_metrics.compute_session_fatigue_trigger_rate(data_dir)
    assert r["numerator"] == 4
    assert r["denominator"] == 10
    assert r["rate"] == pytest.approx(0.4)


# ─── shadow_cap_hit_rate ───


def test_shadow_cap_hit_rate_zero_when_no_charges(data_dir):
    r = analytics_metrics.compute_shadow_cap_hit_rate(data_dir)
    assert r["rate"] == 0.0


def test_shadow_cap_increments_on_crossing(data_dir):
    """User cap=$1.00, shadow=80%. A charge that crosses to $0.85 must hit."""
    ledger = cost_ledger.CostLedger(data_dir)
    cid = ledger.pre_charge("u1", 0.85)
    assert cid is not None

    r = analytics_metrics.compute_shadow_cap_hit_rate(data_dir)
    assert r["numerator"] == 1
    assert r["denominator"] == 1
    assert r["rate"] == pytest.approx(1.0)


def test_shadow_cap_does_not_re_fire_after_crossing(data_dir):
    """Once user is above shadow, subsequent charges should NOT re-fire counter."""
    ledger = cost_ledger.CostLedger(data_dir)
    ledger.pre_charge("u1", 0.85)  # crosses
    ledger.pre_charge("u1", 0.05)  # already above — must not re-fire
    ledger.pre_charge("u1", 0.05)  # ditto
    r = analytics_metrics.compute_shadow_cap_hit_rate(data_dir)
    assert r["numerator"] == 1  # exactly one crossing event
    assert r["denominator"] == 3  # three total charges


def test_shadow_cap_does_not_fire_below_threshold(data_dir):
    """A small charge ($0.10) shouldn't increment the shadow counter."""
    ledger = cost_ledger.CostLedger(data_dir)
    ledger.pre_charge("u1", 0.10)
    r = analytics_metrics.compute_shadow_cap_hit_rate(data_dir)
    assert r["numerator"] == 0
    assert r["denominator"] == 1
    assert r["rate"] == 0.0


def test_total_charges_counter_increments_on_every_pre_charge(data_dir):
    ledger = cost_ledger.CostLedger(data_dir)
    ledger.pre_charge("u1", 0.05)
    ledger.pre_charge("u1", 0.05)
    ledger.pre_charge("u1", 0.05)
    total = analytics_metrics.read_gate_c_counter(data_dir, "cost_charges_total")
    assert total == 3


def test_shadow_cap_with_explicit_ratio_env(data_dir, monkeypatch):
    """Custom ratio via env: 50% threshold."""
    monkeypatch.setenv("COST_SHADOW_CAP_RATIO", "0.5")
    ledger = cost_ledger.CostLedger(data_dir)
    # User cap $1.00, threshold $0.50. Charge $0.51 → should hit.
    ledger.pre_charge("u1", 0.51)
    r = analytics_metrics.compute_shadow_cap_hit_rate(data_dir)
    assert r["numerator"] == 1


def test_failed_pre_charge_does_not_increment(data_dir, monkeypatch):
    """BudgetExceededError should not increment counters (charge never committed)."""
    monkeypatch.setenv("USER_DAILY_CAP_USD", "0.05")
    ledger = cost_ledger.CostLedger(data_dir)
    with pytest.raises(cost_ledger.BudgetExceededError):
        ledger.pre_charge("u1", 0.10)
    assert analytics_metrics.read_gate_c_counter(data_dir, "cost_charges_total") == 0
    assert analytics_metrics.read_gate_c_counter(data_dir, "cost_shadow_cap_hits") == 0


# ─── dropped_events_count ───


def test_dropped_events_count_default_zero(data_dir):
    assert analytics_metrics.get_dropped_events_count(data_dir) == 0


def test_dropped_events_count_reads_counter(data_dir):
    analytics_metrics.increment_gate_c(data_dir, "dropped_events_count", delta=5)
    assert analytics_metrics.get_dropped_events_count(data_dir) == 5
