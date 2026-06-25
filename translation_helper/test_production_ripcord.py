"""Tests for production_ripcord.py (§15.6)."""

from __future__ import annotations

import datetime
import os

import production_ripcord
import pytest
import vocab_store


@pytest.fixture()
def data_dir(tmp_path):
    return str(tmp_path / "data")


def _srs_path(data_dir):
    os.makedirs(data_dir, exist_ok=True)
    return os.path.join(data_dir, "srs_vocab.json")


def _make_entry(key, status="good"):
    ps = dict(vocab_store._DEFAULT_PRODUCTION_SRS)
    ps["status"] = status
    ps["consecutive_correct"] = 2
    ps["interval_days"] = 6.0
    return {
        "translation": f"to {key}",
        "production_srs": ps,
    }


NOW = "2026-04-28T12:00:00+00:00"


class TestValidateRequest:
    def test_missing_key(self):
        errors = production_ripcord.validate_request({"action": "skip"})
        assert any("key" in e for e in errors)

    def test_missing_action(self):
        errors = production_ripcord.validate_request({"key": "parlare"})
        assert any("action" in e for e in errors)

    def test_invalid_action(self):
        errors = production_ripcord.validate_request(
            {"key": "parlare", "action": "delete"}
        )
        assert any("invalid action" in e for e in errors)

    def test_valid_request(self):
        for action in ("skip", "practice_tomorrow", "downgrade"):
            errors = production_ripcord.validate_request(
                {"key": "parlare", "action": action}
            )
            assert not errors


class TestProcessRipcord:
    def test_skip(self, data_dir):
        path = _srs_path(data_dir)
        vocab_store._write_srs_file(path, {"parlare": _make_entry("parlare")})
        lock = os.path.join(data_dir, ".lock")

        result = production_ripcord.process_ripcord(
            {"key": "parlare", "action": "skip"},
            srs_path=path,
            lock_path=lock,
            now_iso=NOW,
        )
        assert result["status_code"] == 200
        assert result["body"]["production_status"] == "good"
        expected_due = (
            datetime.datetime.fromisoformat(NOW)
            + datetime.timedelta(days=7)
        ).isoformat()
        assert result["body"]["next_due_at"] == expected_due

    def test_practice_tomorrow(self, data_dir):
        path = _srs_path(data_dir)
        vocab_store._write_srs_file(path, {"parlare": _make_entry("parlare")})
        lock = os.path.join(data_dir, ".lock")

        result = production_ripcord.process_ripcord(
            {"key": "parlare", "action": "practice_tomorrow"},
            srs_path=path,
            lock_path=lock,
            now_iso=NOW,
        )
        assert result["status_code"] == 200
        assert result["body"]["production_status"] == "good"
        expected_due = (
            datetime.datetime.fromisoformat(NOW)
            + datetime.timedelta(days=1)
        ).isoformat()
        assert result["body"]["next_due_at"] == expected_due

    def test_downgrade(self, data_dir):
        path = _srs_path(data_dir)
        vocab_store._write_srs_file(path, {"parlare": _make_entry("parlare")})
        lock = os.path.join(data_dir, ".lock")

        result = production_ripcord.process_ripcord(
            {"key": "parlare", "action": "downgrade"},
            srs_path=path,
            lock_path=lock,
            now_iso=NOW,
        )
        assert result["status_code"] == 200
        assert result["body"]["production_status"] == "weak"

    def test_not_found(self, data_dir):
        path = _srs_path(data_dir)
        vocab_store._write_srs_file(path, {})
        lock = os.path.join(data_dir, ".lock")

        result = production_ripcord.process_ripcord(
            {"key": "nonexistent", "action": "skip"},
            srs_path=path,
            lock_path=lock,
        )
        assert result["status_code"] == 404

    def test_downgrade_resets_streak(self, data_dir):
        path = _srs_path(data_dir)
        vocab_store._write_srs_file(path, {"parlare": _make_entry("parlare")})
        lock = os.path.join(data_dir, ".lock")

        production_ripcord.process_ripcord(
            {"key": "parlare", "action": "downgrade"},
            srs_path=path,
            lock_path=lock,
            now_iso=NOW,
        )

        store = vocab_store._read_srs_file(path)
        ps = store["parlare"]["production_srs"]
        assert ps["consecutive_correct"] == 0
        assert ps["graduation_eligible"] is False
