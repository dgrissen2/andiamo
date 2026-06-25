"""Tests for cost_ledger.py per-user-day operations (D.2)."""

import multiprocessing
import os

import cost_ledger
import pytest


@pytest.fixture(autouse=True)
def reset_env(monkeypatch):
    monkeypatch.setenv("USER_DAILY_CAP_USD", "0.10")


@pytest.fixture
def ledger(tmp_path):
    return cost_ledger.CostLedger(str(tmp_path))


def test_pre_charge_returns_charge_id(ledger):
    cid = ledger.pre_charge("u1", 0.01, "paraphrase")
    assert isinstance(cid, str)
    assert len(cid) >= 16


def test_pre_charge_increments_user_total(ledger):
    ledger.pre_charge("u1", 0.01)
    assert ledger.get_user_today_spend("u1") == pytest.approx(0.01)
    ledger.pre_charge("u1", 0.02)
    assert ledger.get_user_today_spend("u1") == pytest.approx(0.03)


def test_pre_charge_isolates_users(ledger):
    ledger.pre_charge("u1", 0.05)
    ledger.pre_charge("u2", 0.04)
    assert ledger.get_user_today_spend("u1") == pytest.approx(0.05)
    assert ledger.get_user_today_spend("u2") == pytest.approx(0.04)


def test_pre_charge_rejects_at_cap(ledger):
    ledger.pre_charge("u1", 0.09)
    with pytest.raises(cost_ledger.BudgetExceededError):
        ledger.pre_charge("u1", 0.02)


def test_pre_charge_rejects_negative(ledger):
    with pytest.raises(ValueError):
        ledger.pre_charge("u1", -0.01)


def test_pre_charge_rejects_nan(ledger):
    with pytest.raises(ValueError):
        ledger.pre_charge("u1", float("nan"))


def test_pre_charge_requires_user_id(ledger):
    with pytest.raises(ValueError):
        ledger.pre_charge("", 0.01)


def test_settle_with_lower_actual_refunds_difference(ledger):
    cid = ledger.pre_charge("u1", 0.05)
    new_total = ledger.settle("u1", cid, 0.02)
    assert new_total == pytest.approx(0.02)
    assert ledger.get_user_today_spend("u1") == pytest.approx(0.02)


def test_settle_with_equal_actual_no_change(ledger):
    cid = ledger.pre_charge("u1", 0.03)
    new_total = ledger.settle("u1", cid, 0.03)
    assert new_total == pytest.approx(0.03)


def test_settle_with_higher_actual_allows_overrun(ledger):
    cid = ledger.pre_charge("u1", 0.03)
    new_total = ledger.settle("u1", cid, 0.05)
    assert new_total == pytest.approx(0.05)


def test_refund_clears_reservation(ledger):
    cid = ledger.pre_charge("u1", 0.04)
    new_total = ledger.refund("u1", cid)
    assert new_total == pytest.approx(0.0)
    assert ledger.get_user_today_spend("u1") == pytest.approx(0.0)


def test_settle_unknown_charge_id_is_noop(ledger):
    ledger.pre_charge("u1", 0.02)
    new_total = ledger.settle("u1", "does-not-exist", 0.99)
    assert new_total == pytest.approx(0.02)


def test_refund_unknown_charge_id_is_noop(ledger):
    ledger.pre_charge("u1", 0.02)
    new_total = ledger.refund("u1", "does-not-exist")
    assert new_total == pytest.approx(0.02)


def test_pre_charge_then_refund_then_pre_charge_again(ledger):
    """Cap should free up after refund."""
    cid = ledger.pre_charge("u1", 0.09)
    ledger.refund("u1", cid)
    cid2 = ledger.pre_charge("u1", 0.08)
    assert isinstance(cid2, str)


def _worker(data_dir, user_id, projected, results, idx):
    os.environ["USER_DAILY_CAP_USD"] = "0.10"
    ledger = cost_ledger.CostLedger(data_dir)
    try:
        cid = ledger.pre_charge(user_id, projected)
        results[idx] = ("ok", cid)
    except cost_ledger.BudgetExceededError as e:
        results[idx] = ("rejected", str(e))


def test_cross_worker_race_one_charges(tmp_path):
    """Two workers both pass cap pre-check — only one should commit.

    Each worker tries to charge 0.07 against a 0.10 cap. Both attempts cannot
    succeed (0.07 + 0.07 = 0.14 > 0.10). Exactly one must be rejected.
    """
    data_dir = str(tmp_path)
    manager = multiprocessing.Manager()
    results = manager.dict()
    procs = []
    for i in range(2):
        p = multiprocessing.Process(
            target=_worker, args=(data_dir, "u1", 0.07, results, i)
        )
        procs.append(p)
        p.start()
    for p in procs:
        p.join(timeout=10)

    statuses = [results[i][0] for i in range(2)]
    assert statuses.count("ok") == 1
    assert statuses.count("rejected") == 1


def test_get_today_spend_unaffected_by_user_pre_charge(ledger):
    """Per-user pre_charge increments user-scoped total only."""
    ledger.pre_charge("u1", 0.03)
    assert ledger.get_today_spend() == 0.0
    assert ledger.get_user_today_spend("u1") == pytest.approx(0.03)


def test_optional_global_cap_limits_rotating_user_ids(monkeypatch, tmp_path):
    monkeypatch.setenv("GLOBAL_DAILY_CAP_USD", "0.12")
    ledger = cost_ledger.CostLedger(str(tmp_path))

    ledger.pre_charge("u1", 0.07)
    ledger.pre_charge("u2", 0.04)

    with pytest.raises(cost_ledger.BudgetExceededError):
        ledger.pre_charge("u3", 0.02)
    assert ledger.get_today_spend() == pytest.approx(0.11)


def test_optional_global_cap_refund_frees_budget(monkeypatch, tmp_path):
    monkeypatch.setenv("GLOBAL_DAILY_CAP_USD", "0.10")
    ledger = cost_ledger.CostLedger(str(tmp_path))

    charge_id = ledger.pre_charge("u1", 0.08)
    ledger.refund("u1", charge_id)
    ledger.pre_charge("u2", 0.08)

    assert ledger.get_today_spend() == pytest.approx(0.08)


def test_default_user_cap_is_used_when_env_unset(monkeypatch, tmp_path):
    monkeypatch.delenv("USER_DAILY_CAP_USD", raising=False)
    ledger = cost_ledger.CostLedger(str(tmp_path))
    # default production feedback cap = 1.00; expect 1.01 to exceed
    with pytest.raises(cost_ledger.BudgetExceededError):
        ledger.pre_charge("u1", 1.01)


def test_settle_clamps_at_zero(ledger):
    """Settle of 0 actual after 0.04 reservation → total back to 0."""
    cid = ledger.pre_charge("u1", 0.04)
    new_total = ledger.settle("u1", cid, 0.0)
    assert new_total == pytest.approx(0.0)
