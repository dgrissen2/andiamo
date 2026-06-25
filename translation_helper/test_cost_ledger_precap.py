"""Tests for cost_ledger.py — pre-D global cost cap (§1.5.7)."""

import cost_ledger
import pytest


@pytest.fixture
def data_dir(tmp_path):
    d = tmp_path / "data"
    d.mkdir()
    return str(d)


@pytest.fixture
def ledger(data_dir):
    return cost_ledger.CostLedger(data_dir)


def test_initial_spend_is_zero(ledger):
    assert ledger.get_today_spend() == 0.0


def test_check_budget_within_cap(ledger):
    assert ledger.check_budget(0.01) is True


def test_check_budget_exceeds_cap(ledger):
    ledger.daily_cap_usd = 0.01
    assert ledger.check_budget(0.02) is False


def test_record_charge_increments(ledger):
    total = ledger.record_charge(0.002, description="test gen")
    assert total == 0.002
    assert ledger.get_today_spend() == 0.002


def test_record_charge_exceeds_cap_raises(ledger):
    ledger.daily_cap_usd = 0.003
    ledger.record_charge(0.002)

    with pytest.raises(cost_ledger.BudgetExceededError):
        ledger.record_charge(0.002)


def test_multiple_charges_accumulate(ledger):
    ledger.record_charge(0.01)
    ledger.record_charge(0.01)
    assert ledger.get_today_spend() == pytest.approx(0.02)


def test_cap_from_env_var(data_dir, monkeypatch):
    monkeypatch.setenv("COST_PRE_LEDGER_DAILY_CAP_USD", "0.10")
    led = cost_ledger.CostLedger(data_dir)
    assert led.daily_cap_usd == 0.10


def test_default_cap(data_dir, monkeypatch):
    monkeypatch.delenv("COST_PRE_LEDGER_DAILY_CAP_USD", raising=False)
    led = cost_ledger.CostLedger(data_dir)
    assert led.daily_cap_usd == 0.05
