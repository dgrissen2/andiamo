"""Adversarial tests for Milestone A trust boundaries.

Red-team tests targeting: grade coercion drift, uniqueness key injection,
corrupted JSON fail-safe behavior, cost ceiling boundary attacks,
ISO timestamp TTL comparison, recovered validation bypass, registry drift,
and graduation criteria with adversarial attempt data.
"""

from __future__ import annotations

import datetime
import json
import os
from typing import Any
from unittest.mock import patch

import production_record
import production_srs
import pytest
import srs
import vocab_store
from cost_ledger import BudgetExceededError, CostLedger
from idempotency import IdempotencyStore, _prune_expired

import production_attempts

# ---------------------------------------------------------------------------
# Shared fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def data_dir(tmp_path):
    d = tmp_path / "data"
    d.mkdir()
    return str(d)


@pytest.fixture
def srs_file(data_dir):
    path = os.path.join(data_dir, "srs_vocab.json")
    entry = srs.create_srs_entry(
        "parlare", "parlare", {"translation": "to speak"}, "2026-04-01T00:00:00+00:00"
    )
    vocab_store._write_srs_file(path, {"parlare": entry})
    return path


@pytest.fixture
def lock_path(data_dir):
    return os.path.join(data_dir, ".vocab.lock")


@pytest.fixture
def attempts_dir(data_dir):
    d = os.path.join(data_dir, "production_attempts")
    os.makedirs(d, exist_ok=True)
    return d


@pytest.fixture
def idempotency_store(data_dir):
    return IdempotencyStore(data_dir)


@pytest.fixture
def cost_ledger(data_dir):
    return CostLedger(data_dir)


def _make_base_request(**overrides: Any) -> dict[str, Any]:
    """Build a minimal valid /record request, applying overrides."""
    base: dict[str, Any] = {
        "attempt_id": "att-001",
        "session_id": "sess-001",
        "key": "parlare",
        "prompt_id": "prompt-001",
        "grade": "good",
        "input_mode": "voice",
        "attempt_number": 1,
    }
    base.update(overrides)
    return base


# ===========================================================================
# 1. Grade coercion drift: Q_GRADE_MAP vs ALL_VALID_GRADES
# ===========================================================================


class TestGradeRegistryDrift:
    """Verify that Q_GRADE_MAP and ALL_VALID_GRADES stay in sync.

    If they drift, a grade could pass validate_request but cause a
    ValueError in normalize_grade (or vice versa).
    """

    @pytest.mark.adversarial
    def test_all_valid_grades_subset_of_q_grade_map(self):
        """Every grade that passes validation must be normalizable."""
        for grade in production_record.ALL_VALID_GRADES:
            try:
                q = production_srs.normalize_grade(grade)
            except ValueError:
                pytest.fail(
                    f"Grade {grade!r} is in ALL_VALID_GRADES but not in Q_GRADE_MAP. "
                    "A request with this grade passes validate_request but crashes "
                    "normalize_grade, causing a 500."
                )
            assert isinstance(q, int), f"Q_GRADE_MAP[{grade!r}] is not int: {q!r}"

    @pytest.mark.adversarial
    def test_q_grade_map_keys_subset_of_all_valid_grades(self):
        """Every normalizable grade should also be accepted by validation."""
        for grade in production_srs.Q_GRADE_MAP:
            assert grade in production_record.ALL_VALID_GRADES, (
                f"Grade {grade!r} is in Q_GRADE_MAP but not in ALL_VALID_GRADES. "
                "normalize_grade would succeed but validate_request would reject it."
            )

    @pytest.mark.adversarial
    def test_voice_text_grade_sets_disjoint_except_again(self):
        """Voice and text grade sets should only share 'again'."""
        overlap = production_record.VALID_VOICE_GRADES & production_record.VALID_TEXT_GRADES
        assert overlap == {"again"}, (
            f"Unexpected overlap between voice and text grades: {overlap}. "
            "This could cause mode-mismatched grading to succeed silently."
        )

    @pytest.mark.adversarial
    def test_vocab_store_grade_enums_match_record(self):
        """vocab_store canonical grade enums must match production_record sets."""
        assert vocab_store.VOICE_GRADE_VALUES == production_record.VALID_VOICE_GRADES
        assert vocab_store.TEXT_GRADE_VALUES == production_record.VALID_TEXT_GRADES


# ===========================================================================
# 2. Uniqueness map key injection via pipe in user_id/key/session_id
# ===========================================================================


class TestUniquenessKeyInjection:
    """Keys are f"{user_id}|{key}|{session_id}".

    If user_id contains "|", the composite key becomes ambiguous:
    user_id="a|b", key="c", session="d" -> "a|b|c|d"
    user_id="a",   key="b|c", session="d" -> "a|b|c|d"
    These collide, causing cross-user/cross-word dedupe.
    """

    @pytest.mark.adversarial
    def test_pipe_in_user_id_no_collision(self, idempotency_store):
        """Unit separator delimiter prevents pipe-based key collisions."""
        with idempotency_store.hold_lock():
            idempotency_store.commit_record_raw(
                attempt_id="att-A",
                user_id="alice|bomb",
                key="parlare",
                session_id="s1",
                attempt_number=1,
            )

            verdict = idempotency_store.check_record_raw(
                attempt_id="att-B",
                user_id="alice",
                key="bomb|parlare",
                session_id="s1",
                attempt_number=1,
            )

        assert verdict["accepted"], (
            "Different (user, key, session) triples must not collide"
        )

    @pytest.mark.adversarial
    def test_pipe_in_session_id_no_collision(self, idempotency_store):
        """Unit separator delimiter prevents session_id pipe collisions."""
        with idempotency_store.hold_lock():
            idempotency_store.commit_record_raw(
                attempt_id="att-C",
                user_id="user1",
                key="mangiare",
                session_id="s|x",
                attempt_number=1,
            )

            verdict = idempotency_store.check_record_raw(
                attempt_id="att-D",
                user_id="user1",
                key="mangiare|s",
                session_id="x",
                attempt_number=1,
            )

        assert verdict["accepted"], (
            "Different (key, session) pairs must not collide via pipe"
        )


# ===========================================================================
# 3. attempt_number coercion in uniqueness map
# ===========================================================================


class TestAttemptNumberCoercion:
    """max(int(an) for an in existing.keys()) crashes on non-int keys."""

    @pytest.mark.adversarial
    def test_corrupted_attempt_number_key_crashes_check(self, data_dir):
        """If uniqueness JSON has a non-integer key, check_record crashes."""
        store = IdempotencyStore(data_dir)
        upath = store.uniqueness_path

        # Write corrupted uniqueness map with non-integer key
        corrupted = {
            "user1\x1fparlare\x1fs1": {
                "1": {"attempt_id": "att-1", "ts": "2026-04-01T00:00:00+00:00"},
                "not_a_number": {"attempt_id": "att-corrupt", "ts": "2026-04-01T00:00:00+00:00"},
            }
        }
        os.makedirs(os.path.dirname(upath), exist_ok=True)
        with open(upath, "w") as f:
            json.dump(corrupted, f)

        # This should crash with ValueError on int("not_a_number")
        with pytest.raises(ValueError, match="invalid literal"):
            store.check_record(
                attempt_id="att-2",
                user_id="user1",
                key="parlare",
                session_id="s1",
                attempt_number=2,
            )

    @pytest.mark.adversarial
    def test_empty_existing_keys_dict(self, data_dir):
        """If uniqueness entry exists but is empty dict, max() on empty raises."""
        store = IdempotencyStore(data_dir)
        upath = store.uniqueness_path

        # This shouldn't happen in production but could via manual edit
        corrupted = {"user1\x1fparlare\x1fs1": {}}
        os.makedirs(os.path.dirname(upath), exist_ok=True)
        with open(upath, "w") as f:
            json.dump(corrupted, f)

        # Empty dict is falsy, so `if existing:` guard protects this
        # Verify the guard works
        verdict = store.check_record(
            attempt_id="att-1",
            user_id="user1",
            key="parlare",
            session_id="s1",
            attempt_number=1,
        )
        assert verdict["accepted"], "Empty existing dict should allow new attempt"


# ===========================================================================
# 4. Corrupted JSON files: fail-safe vs fail-open
# ===========================================================================


class TestCorruptedJsonFailMode:
    """_read_json returns {} on corruption. Is that fail-safe or fail-open?"""

    @pytest.mark.adversarial
    def test_corrupted_dedupe_record_uniqueness_still_blocks(self, data_dir):
        """Corrupted dedupe_record loses TTL replay protection, but the
        uniqueness map still blocks different-attempt_id collisions."""
        store = IdempotencyStore(data_dir)

        store.commit_record(
            attempt_id="att-replay",
            user_id="user1",
            key="parlare",
            session_id="s1",
            attempt_number=1,
            result={"ok": True},
        )

        # Corrupt the dedupe_record
        with open(store.record_path, "w") as f:
            f.write("{{{invalid json")

        # Same attempt_id replay: Rule 3 (attempt_id match) is lost,
        # but Rule 2 sees same (user,key,session,attempt_number) with same
        # attempt_id — which is NOT a different attempt_id, so Rule 2 passes.
        # This is a known limitation: TTL-based same-attempt_id replay
        # detection requires dedupe_record integrity.
        # But a DIFFERENT attempt_id at the same attempt_number IS still blocked:
        verdict = store.check_record(
            attempt_id="att-different",
            user_id="user1",
            key="parlare",
            session_id="s1",
            attempt_number=1,
        )
        assert not verdict["accepted"], (
            "Uniqueness map survives dedupe_record corruption: "
            "different attempt_id at same attempt_number is still blocked"
        )

    @pytest.mark.adversarial
    def test_corrupted_uniqueness_auto_rebuilds(self, data_dir, attempts_dir):
        """Corrupted uniqueness map triggers auto-rebuild from JSONL."""
        store = IdempotencyStore(data_dir)
        store.attempts_dir = attempts_dir

        # Write a JSONL entry that represents a prior commit
        log_line = production_attempts.make_record_line(
            user_id="user1",
            attempt_id="att-orig",
            session_id="s1",
            key="parlare",
            prompt_id="p1",
            input_mode="voice",
            grade="good",
            latency_ms=None,
            utterance_ms=None,
            had_scaffold=False,
            attempt_number=1,
            evaluation_source="local",
            had_recovered_promotion=False,
            ts=datetime.datetime.now(datetime.timezone.utc).isoformat(),
        )
        production_attempts.append_line(attempts_dir, log_line)

        # Also commit to the store so dedupe_record has the entry
        store.commit_record(
            attempt_id="att-orig",
            user_id="user1",
            key="parlare",
            session_id="s1",
            attempt_number=1,
        )

        # Corrupt the uniqueness file
        with open(store.uniqueness_path, "w") as f:
            f.write("not json at all")

        # Auto-rebuild triggers: uniqueness restored from JSONL
        verdict = store.check_record(
            attempt_id="att-different",
            user_id="user1",
            key="parlare",
            session_id="s1",
            attempt_number=1,
        )
        assert not verdict["accepted"], (
            "Auto-rebuild from JSONL should restore uniqueness map and block "
            "duplicate attempt_number with different attempt_id"
        )

    @pytest.mark.adversarial
    def test_corrupted_both_files_total_fail_open(self, data_dir):
        """If both dedupe and uniqueness are corrupted, full replay accepted."""
        store = IdempotencyStore(data_dir)

        store.commit_record(
            attempt_id="att-total",
            user_id="user1",
            key="parlare",
            session_id="s1",
            attempt_number=1,
            result={"ok": True},
        )

        # Corrupt both files
        for path in [store.record_path, store.uniqueness_path]:
            with open(path, "w") as f:
                f.write("CORRUPTED")

        verdict = store.check_record(
            attempt_id="att-total",
            user_id="user1",
            key="parlare",
            session_id="s1",
            attempt_number=1,
        )
        assert verdict["accepted"], (
            "Both files corrupted -> _read_json returns {} -> "
            "all dedupe checks pass -> TOTAL FAIL-OPEN. "
            "This is a known risk of file-backed dedupe with silent corruption recovery."
        )

    @pytest.mark.adversarial
    def test_corrupted_cost_ledger_resets_spend(self, data_dir):
        """Corrupted cost_ledger.json resets daily spend to zero (fail-open for budget)."""
        ledger = CostLedger(data_dir)

        # Spend up to just under the cap
        ledger.record_charge(0.04, "test charge")
        assert ledger.get_today_spend() == pytest.approx(0.04)

        # Corrupt the ledger
        with open(ledger.ledger_path, "w") as f:
            f.write("not valid json!")

        # Spend is now reset to 0 (fail-open)
        assert ledger.get_today_spend() == 0.0, (
            "Corrupted ledger should return 0.0 spend (fail-open). "
            "An attacker who can corrupt the file gets unlimited budget."
        )


# ===========================================================================
# 5. Cost ceiling boundary attacks
# ===========================================================================


class TestCostCeilingBoundary:
    """Attack the cost ledger with edge-case values."""

    @pytest.mark.adversarial
    def test_negative_cost_rejected(self, data_dir):
        """Negative cost_usd is rejected by validation."""
        ledger = CostLedger(data_dir)
        with pytest.raises(ValueError, match="non-negative"):
            ledger.record_charge(-0.03, "refund exploit")

    @pytest.mark.adversarial
    def test_zero_cost_always_passes(self, data_dir):
        """Zero cost charges always pass, even at cap."""
        ledger = CostLedger(data_dir)
        ledger.record_charge(0.05, "fill cap")

        # Zero cost at exactly the cap
        assert ledger.check_budget(0.0), "Zero cost should pass even at cap"

    @pytest.mark.adversarial
    def test_exact_cap_boundary(self, data_dir):
        """Cost that brings total exactly to cap should succeed;
        cost that goes one epsilon over should fail."""
        ledger = CostLedger(data_dir)
        # record_charge checks new_total > cap (strict >), so exact cap passes
        new_total = ledger.record_charge(0.05, "exact cap")
        assert new_total == pytest.approx(0.05)

        # Any additional charge should fail
        with pytest.raises(BudgetExceededError):
            ledger.record_charge(0.0001, "over cap")

    @pytest.mark.adversarial
    def test_nan_cost_rejected(self, data_dir):
        """NaN cost is rejected by validation."""
        ledger = CostLedger(data_dir)
        with pytest.raises(ValueError, match="finite non-negative"):
            ledger.check_budget(float("nan"))

    @pytest.mark.adversarial
    def test_inf_cost_rejected(self, data_dir):
        """Infinity cost is rejected by validation."""
        ledger = CostLedger(data_dir)
        with pytest.raises(ValueError, match="finite non-negative"):
            ledger.check_budget(float("inf"))

    @pytest.mark.adversarial
    def test_negative_inf_cost_rejected(self, data_dir):
        """Negative infinity cost is rejected by validation."""
        ledger = CostLedger(data_dir)
        with pytest.raises(ValueError, match="finite non-negative"):
            ledger.check_budget(float("-inf"))

    @pytest.mark.adversarial
    def test_nan_cost_record_charge_rejected(self, data_dir):
        """NaN cost is rejected before it can corrupt the daily total."""
        ledger = CostLedger(data_dir)
        ledger.record_charge(0.01, "seed")
        with pytest.raises(ValueError, match="finite non-negative"):
            ledger.record_charge(float("nan"), "nan exploit")

    @pytest.mark.adversarial
    def test_env_var_cap_override_negative(self, data_dir):
        """Setting COST_PRE_LEDGER_DAILY_CAP_USD to negative makes all charges fail."""
        with patch.dict(os.environ, {"COST_PRE_LEDGER_DAILY_CAP_USD": "-1.0"}):
            ledger = CostLedger(data_dir)
            assert ledger.daily_cap_usd == -1.0
            with pytest.raises(BudgetExceededError):
                ledger.record_charge(0.001, "tiny charge")

    @pytest.mark.adversarial
    def test_env_var_cap_override_non_numeric(self, data_dir):
        """Non-numeric cap env var raises ValueError at construction time."""
        with patch.dict(os.environ, {"COST_PRE_LEDGER_DAILY_CAP_USD": "not_a_number"}):
            with pytest.raises(ValueError):
                CostLedger(data_dir)


# ===========================================================================
# 6. production_srs missing/extra keys
# ===========================================================================


class TestProductionSrsMissingKeys:
    """Legacy entries may lack production_srs or have partial sub-keys."""

    @pytest.mark.adversarial
    def test_update_with_empty_production_srs(self):
        """update_on_production_review with completely empty dict should use defaults."""
        ps: dict[str, Any] = {}
        result = production_srs.update_on_production_review(ps, "good")
        # Should not crash; should use .get() defaults
        assert result["review_count"] == 1
        assert result["consecutive_correct"] == 1
        assert result["ease_factor"] >= production_srs.MIN_EASE

    @pytest.mark.adversarial
    def test_update_with_none_ease_factor(self):
        """If ease_factor is None instead of a float, arithmetic fails."""
        ps: dict[str, Any] = {
            "ease_factor": None,
            "interval_days": 1.0,
            "consecutive_correct": 0,
        }
        # This triggers: ease = ps.get("ease_factor", DEFAULT_EASE)
        # ease = None (key exists, value is None, default not used)
        # Then: ease + ease_delta -> TypeError: None + float
        with pytest.raises(TypeError):
            production_srs.update_on_production_review(ps, "good")

    @pytest.mark.adversarial
    def test_update_with_string_interval(self):
        """If interval_days is a string (e.g., from manual edit), multiplication fails."""
        ps: dict[str, Any] = {
            "ease_factor": 2.5,
            "interval_days": "1.0",  # String instead of float
            "consecutive_correct": 3,  # Forces interval * ease branch
        }
        # interval * ease -> "1.0" * 2.5 -> TypeError (can't multiply str by float)
        # Actually "1.0" * 2.5 won't work. But consecutive >= 3 path does interval * ease
        with pytest.raises(TypeError):
            production_srs.update_on_production_review(ps, "good")

    @pytest.mark.adversarial
    def test_regression_with_no_production_srs_keys(self):
        """apply_regression on an empty dict should set all required fields."""
        ps: dict[str, Any] = {}
        result = production_srs.apply_regression(ps)
        assert result["status"] == "weak"
        assert result["interval_days"] == 1.0
        assert result["consecutive_correct"] == 0

    @pytest.mark.adversarial
    def test_process_record_entry_without_production_srs_key(
        self, srs_file, lock_path, attempts_dir, idempotency_store
    ):
        """Entry exists but has no production_srs key at all."""
        # Remove production_srs from the entry
        store = vocab_store._read_srs_file(srs_file)
        if "production_srs" in store["parlare"]:
            del store["parlare"]["production_srs"]
        vocab_store._write_srs_file(srs_file, store)

        data = _make_base_request()
        result = production_record.process_record(
            data,
            srs_path=srs_file,
            lock_path=lock_path,
            attempts_dir=attempts_dir,
            idempotency_store=idempotency_store,
            user_id="user1",
            now_iso="2026-04-15T12:00:00+00:00",
        )
        # Should succeed using _DEFAULT_PRODUCTION_SRS fallback
        assert result["status_code"] == 200
        assert result["body"]["ok"]


# ===========================================================================
# 7. ISO timestamp comparison for TTL pruning
# ===========================================================================


class TestTtlTimestampComparison:
    """_prune_expired does string comparison: v.get("ts", "") > cutoff.

    ISO 8601 string comparison works for same-format timestamps but breaks
    when timezone representations differ.
    """

    @pytest.mark.adversarial
    def test_z_suffix_vs_plus_offset(self):
        """'Z' sorts before '+' in ASCII, so '...Z' < '...+00:00'.
        This means a Z-suffixed timestamp appears OLDER than the same
        instant with +00:00 suffix."""
        now = datetime.datetime(2026, 4, 15, 12, 0, 0, tzinfo=datetime.timezone.utc)

        # Entry with Z-format timestamp (same instant as now)
        dedupe = {
            "recent-Z": {"ts": "2026-04-15T12:00:00Z", "result": {}},
            "recent-offset": {"ts": "2026-04-15T12:00:00+00:00", "result": {}},
        }

        # Prune with cutoff 1 hour before now
        one_hour_before = now - datetime.timedelta(hours=1)
        result = _prune_expired(dedupe, one_hour_before)

        # The cutoff ISO string from (now - 1h) uses +00:00 format
        cutoff_str = one_hour_before.isoformat()
        assert "+00:00" in cutoff_str or cutoff_str.endswith("Z")

        # Both entries should survive (they're both from "now"),
        # but Z sorts before + in ASCII, so Z entry might be pruned
        if "recent-Z" not in result:
            pytest.xfail(
                "KNOWN ISSUE: 'Z' suffix sorts before '+00:00' in ASCII string comparison. "
                "Entries with 'Z' timestamps are pruned too eagerly."
            )

    @pytest.mark.adversarial
    def test_no_timezone_timestamp_sorts_wrong(self):
        """A naive timestamp (no tz offset) sorts lexicographically against
        timezone-aware ones, potentially causing incorrect pruning."""
        now = datetime.datetime(2026, 4, 15, 12, 0, 0, tzinfo=datetime.timezone.utc)
        dedupe = {
            "naive": {"ts": "2026-04-15T12:00:00", "result": {}},
            "aware": {"ts": "2026-04-15T12:00:00+00:00", "result": {}},
        }

        # Prune: naive timestamp "2026-04-15T12:00:00" vs cutoff "2026-04-14T12:00:00+00:00"
        # Naive string is shorter and sorts before the +00:00 variant
        result = _prune_expired(dedupe, now - datetime.timedelta(hours=1))

        if "naive" not in result:
            pytest.xfail(
                "Naive timestamps (no timezone) are pruned incorrectly by string comparison"
            )

    @pytest.mark.adversarial
    def test_negative_offset_sorts_before_utc(self):
        """Negative timezone offset like -05:00 has '-' which sorts before '+'.
        This means the same instant at -05:00 appears older than at +00:00."""
        now = datetime.datetime(2026, 4, 15, 12, 0, 0, tzinfo=datetime.timezone.utc)

        # Same instant, different tz representations
        dedupe = {
            "minus-tz": {
                "ts": "2026-04-15T07:00:00-05:00",  # Same instant as 12:00 UTC
                "result": {},
            },
            "plus-tz": {
                "ts": "2026-04-15T12:00:00+00:00",
                "result": {},
            },
        }

        result = _prune_expired(dedupe, now - datetime.timedelta(hours=1))

        if "minus-tz" not in result:
            pytest.xfail(
                "KNOWN ISSUE: Negative timezone offset sorts before '+' in string comparison. "
                "Entries with negative timezone offsets are pruned too eagerly."
            )


# ===========================================================================
# 8. Recovered validation bypass
# ===========================================================================


class TestRecoveredValidationBypass:
    """Recovered grade requires a prior 'again' at attempt_number=1.

    Attack vector: inject a malformed JSONL line that looks like a prior fail.
    """

    @pytest.mark.adversarial
    def test_recovered_without_prior_again_rejected(
        self, srs_file, lock_path, attempts_dir, idempotency_store
    ):
        """Recovered at attempt_number=2 without any prior attempt should be rejected."""
        data = _make_base_request(grade="recovered", attempt_number=2)
        result = production_record.process_record(
            data,
            srs_path=srs_file,
            lock_path=lock_path,
            attempts_dir=attempts_dir,
            idempotency_store=idempotency_store,
            user_id="user1",
            now_iso="2026-04-15T12:00:00+00:00",
        )
        assert result["status_code"] == 400
        assert result["body"]["error"] == "RECOVERED_INVALID"

    @pytest.mark.adversarial
    def test_recovered_with_wrong_session_prior(
        self, srs_file, lock_path, attempts_dir, idempotency_store
    ):
        """A prior 'again' in a DIFFERENT session should not validate recovered."""
        # Write a prior "again" with a different session_id
        prior_line = production_attempts.make_record_line(
            user_id="user1",
            attempt_id="att-prior",
            session_id="DIFFERENT-SESSION",
            key="parlare",
            prompt_id="prompt-001",
            input_mode="voice",
            grade="again",
            latency_ms=None,
            utterance_ms=None,
            had_scaffold=False,
            attempt_number=1,
            evaluation_source="local",
            had_recovered_promotion=False,
            ts="2026-04-15T11:00:00+00:00",
        )
        production_attempts.append_line(attempts_dir, prior_line)

        data = _make_base_request(
            attempt_id="att-recovered",
            grade="recovered",
            attempt_number=2,
        )
        result = production_record.process_record(
            data,
            srs_path=srs_file,
            lock_path=lock_path,
            attempts_dir=attempts_dir,
            idempotency_store=idempotency_store,
            user_id="user1",
            now_iso="2026-04-15T12:00:00+00:00",
        )
        assert result["status_code"] == 400, (
            "Recovered should require prior 'again' in the SAME session"
        )

    @pytest.mark.adversarial
    def test_recovered_with_wrong_prompt_prior(
        self, srs_file, lock_path, attempts_dir, idempotency_store
    ):
        """A prior 'again' with a different prompt_id should not validate recovered."""
        prior_line = production_attempts.make_record_line(
            user_id="user1",
            attempt_id="att-prior-prompt",
            session_id="sess-001",
            key="parlare",
            prompt_id="DIFFERENT-PROMPT",
            input_mode="voice",
            grade="again",
            latency_ms=None,
            utterance_ms=None,
            had_scaffold=False,
            attempt_number=1,
            evaluation_source="local",
            had_recovered_promotion=False,
            ts="2026-04-15T11:00:00+00:00",
        )
        production_attempts.append_line(attempts_dir, prior_line)

        data = _make_base_request(
            attempt_id="att-recovered-prompt",
            grade="recovered",
            attempt_number=2,
        )
        result = production_record.process_record(
            data,
            srs_path=srs_file,
            lock_path=lock_path,
            attempts_dir=attempts_dir,
            idempotency_store=idempotency_store,
            user_id="user1",
            now_iso="2026-04-15T12:00:00+00:00",
        )
        assert result["status_code"] == 400, (
            "Recovered should require prior 'again' with matching prompt_id"
        )

    @pytest.mark.adversarial
    def test_recovered_at_attempt_number_1_rejected(
        self, srs_file, lock_path, attempts_dir, idempotency_store
    ):
        """Recovered at attempt_number=1 should always be rejected."""
        data = _make_base_request(grade="recovered", attempt_number=1)
        result = production_record.process_record(
            data,
            srs_path=srs_file,
            lock_path=lock_path,
            attempts_dir=attempts_dir,
            idempotency_store=idempotency_store,
            user_id="user1",
            now_iso="2026-04-15T12:00:00+00:00",
        )
        assert result["status_code"] == 400
        assert result["body"]["reason"] == "wrong_attempt_number"

    @pytest.mark.adversarial
    def test_malformed_jsonl_line_does_not_count_as_prior(
        self, srs_file, lock_path, attempts_dir, idempotency_store
    ):
        """Malformed JSONL lines are skipped by read_lines, so they cannot
        serve as a fake 'prior again' for recovered validation."""
        # Write a malformed line directly to the JSONL file
        month = "2026-04"
        jsonl_path = os.path.join(attempts_dir, f"{month}.jsonl")
        with open(jsonl_path, "w") as f:
            # Write a valid-looking but malformed JSON line
            f.write('{"event": "record", "user_id": "user1", "key": "parlare"')  # no closing brace
            f.write("\n")

        data = _make_base_request(
            attempt_id="att-after-malformed",
            grade="recovered",
            attempt_number=2,
        )
        result = production_record.process_record(
            data,
            srs_path=srs_file,
            lock_path=lock_path,
            attempts_dir=attempts_dir,
            idempotency_store=idempotency_store,
            user_id="user1",
            now_iso="2026-04-15T12:00:00+00:00",
        )
        # Should still be rejected since the malformed line can't parse
        assert result["status_code"] == 400


# ===========================================================================
# 9. Registry drift: _DEFAULT_PRODUCTION_SRS in vocab_store vs srs engine
# ===========================================================================


class TestDefaultProductionSrsDrift:
    """vocab_store._DEFAULT_PRODUCTION_SRS is the canonical default.
    production_srs.update_on_production_review assumes certain keys exist.
    If the defaults drift, the SRS engine may crash or produce wrong results.
    """

    @pytest.mark.adversarial
    def test_default_has_all_keys_srs_engine_needs(self):
        """The default dict must have all keys that update_on_production_review reads."""
        required_keys = {
            "review_count",
            "ease_factor",
            "interval_days",
            "consecutive_correct",
            "first_fluent_success_at",
            "status",
            "last_again_at",
            "graduation_eligible",
        }
        defaults = vocab_store._DEFAULT_PRODUCTION_SRS
        missing = required_keys - set(defaults.keys())
        # The code uses .get() with defaults for most keys, but let's verify
        # that the canonical defaults exist
        assert not missing, (
            f"_DEFAULT_PRODUCTION_SRS is missing keys needed by SRS engine: {missing}"
        )

    @pytest.mark.adversarial
    def test_default_values_are_correct_types(self):
        """Default values must be the types the SRS engine expects."""
        defaults = vocab_store._DEFAULT_PRODUCTION_SRS
        assert isinstance(defaults["ease_factor"], (int, float))
        assert isinstance(defaults["interval_days"], (int, float))
        assert isinstance(defaults["consecutive_correct"], int)
        assert isinstance(defaults["review_count"], int)
        assert isinstance(defaults["graduation_eligible"], bool)
        assert defaults["status"] in vocab_store.PRODUCTION_STATUS_VALUES

    @pytest.mark.adversarial
    def test_ensure_production_fields_fills_missing_subkeys(self):
        """_ensure_production_fields must backfill keys missing from a
        legacy production_srs dict (partial migration scenario)."""
        entry: dict[str, Any] = {
            "production_srs": {
                "status": "good",
                # All other keys missing (legacy entry)
            }
        }
        result = vocab_store._ensure_production_fields(entry)
        ps = result["production_srs"]
        # status should be preserved (not overwritten)
        assert ps["status"] == "good"
        # Missing keys should be backfilled from defaults
        assert ps["ease_factor"] == 2.5
        assert ps["interval_days"] == 1.0
        assert ps["consecutive_correct"] == 0


# ===========================================================================
# 10. Graduation criteria with adversarial attempt data
# ===========================================================================


class TestGraduationAdversarial:
    """Attack check_graduation with edge-case attempt lists."""

    @pytest.mark.adversarial
    def test_empty_attempts_list(self):
        """Graduation check with zero attempts should not crash."""
        ps: dict[str, Any] = {
            "first_fluent_success_at": "2026-04-01T00:00:00+00:00",
            "consecutive_correct": 5,
        }
        result = production_srs.check_graduation(
            ps, [], now_iso="2026-04-20T00:00:00+00:00"
        )
        assert not result["eligible"]
        # Criteria 5 (no_recent_again) checks last 3 of empty list -> should pass
        assert result["criteria"]["no_recent_again"]["met"]
        # But criteria 2, 3, 4 need qualifying attempts -> should fail
        assert not result["criteria"]["different_day_successes"]["met"]

    @pytest.mark.adversarial
    def test_all_self_grade_attempts_excluded(self):
        """Attempts with evaluation_source='self_grade' should be excluded
        from criteria 2, 3, 4 (but NOT from criteria 5)."""
        ps: dict[str, Any] = {
            "first_fluent_success_at": "2026-04-01T00:00:00+00:00",
        }
        # All attempts are self-graded
        attempts = [
            {
                "grade": "good",
                "ts": f"2026-04-{d:02d}T12:00:00+00:00",
                "evaluation_source": "self_grade",
                "attempt_number": 1,
                "prompt_type": "paraphrase",
                "had_scaffold": False,
            }
            for d in range(1, 10)
        ]
        result = production_srs.check_graduation(
            ps, attempts, now_iso="2026-04-20T00:00:00+00:00"
        )
        # All qualifying_attempts filtered out
        assert not result["criteria"]["different_day_successes"]["met"]
        assert not result["criteria"]["variation_first_attempt"]["met"]
        assert not result["criteria"]["scenario_no_scaffold"]["met"]
        # But criteria 5 uses ALL attempts (not filtered)
        assert result["criteria"]["no_recent_again"]["met"]

    @pytest.mark.adversarial
    def test_recent_3_uses_all_attempts_not_just_qualifying(self):
        """Criteria 5 checks last 3 of ALL attempts (including self_grade).
        An adversarial self_grade 'again' in recent history should block graduation."""
        ps: dict[str, Any] = {
            "first_fluent_success_at": "2026-04-01T00:00:00+00:00",
        }
        attempts = [
            {
                "grade": "good",
                "ts": "2026-04-10T12:00:00+00:00",
                "evaluation_source": "local",
                "attempt_number": 1,
            },
            {
                "grade": "again",  # Self-graded "again" - should it block?
                "ts": "2026-04-11T12:00:00+00:00",
                "evaluation_source": "self_grade",
                "attempt_number": 1,
            },
            {
                "grade": "good",
                "ts": "2026-04-12T12:00:00+00:00",
                "evaluation_source": "local",
                "attempt_number": 1,
            },
        ]
        result = production_srs.check_graduation(
            ps, attempts, now_iso="2026-04-20T00:00:00+00:00"
        )
        # The self-graded "again" is in the last 3, so no_recent_again is False
        assert not result["criteria"]["no_recent_again"]["met"], (
            "Self-graded 'again' in recent 3 should block graduation (criteria 5 "
            "uses ALL attempts, not just qualifying ones)."
        )

    @pytest.mark.adversarial
    def test_string_attempt_number_coerced_in_graduation(self):
        """String attempt_number from JSONL is coerced to int in graduation check."""
        ps: dict[str, Any] = {
            "first_fluent_success_at": "2026-04-01T00:00:00+00:00",
        }
        attempts = [
            {
                "grade": "good",
                "ts": "2026-04-10T12:00:00+00:00",
                "evaluation_source": "local",
                "attempt_number": "1",  # String instead of int
                "prompt_type": "paraphrase",
                "had_scaffold": False,
            },
        ]
        result = production_srs.check_graduation(
            ps, attempts, now_iso="2026-04-20T00:00:00+00:00"
        )
        assert result["criteria"]["variation_first_attempt"]["met"], (
            "String attempt_number '1' should be coerced to int for comparison"
        )

    @pytest.mark.adversarial
    def test_attempts_with_no_ts_sort_to_front(self):
        """Attempts missing 'ts' get empty string, sorting to beginning.
        This could push real 'again' attempts out of the 'last 3' window."""
        ps: dict[str, Any] = {
            "first_fluent_success_at": "2026-04-01T00:00:00+00:00",
        }
        attempts = [
            # Two no-ts attempts sort first
            {"grade": "again", "evaluation_source": "local", "attempt_number": 1},
            {"grade": "again", "evaluation_source": "local", "attempt_number": 1},
            # Three good attempts sort after (have ts)
            {
                "grade": "good",
                "ts": "2026-04-10T12:00:00+00:00",
                "evaluation_source": "local",
                "attempt_number": 1,
            },
            {
                "grade": "good",
                "ts": "2026-04-11T12:00:00+00:00",
                "evaluation_source": "local",
                "attempt_number": 1,
            },
            {
                "grade": "good",
                "ts": "2026-04-12T12:00:00+00:00",
                "evaluation_source": "local",
                "attempt_number": 1,
            },
        ]
        result = production_srs.check_graduation(
            ps, attempts, now_iso="2026-04-20T00:00:00+00:00"
        )
        # The 'again' attempts have no ts, so they sort to front.
        # Last 3 are the "good" ones. no_recent_again is True.
        # This is potentially a bypass: real failures get pushed out of the window.
        assert result["criteria"]["no_recent_again"]["met"], (
            "Attempts without 'ts' sort to beginning, allowing 'again' failures "
            "to be pushed out of the recent-3 window."
        )

    @pytest.mark.adversarial
    def test_graduation_with_only_recovered_attempts(self):
        """All attempts are 'recovered' -> all filtered from qualifying_attempts.
        No criteria met, graduation blocked."""
        ps: dict[str, Any] = {
            "first_fluent_success_at": "2026-04-01T00:00:00+00:00",
        }
        attempts = [
            {
                "grade": "recovered",
                "ts": f"2026-04-{d:02d}T12:00:00+00:00",
                "evaluation_source": "local",
                "attempt_number": 2,
                "prompt_type": "paraphrase",
                "had_scaffold": False,
            }
            for d in range(1, 10)
        ]
        result = production_srs.check_graduation(
            ps, attempts, now_iso="2026-04-20T00:00:00+00:00"
        )
        assert not result["criteria"]["different_day_successes"]["met"]
        # But criteria 5 uses ALL attempts, and "recovered" != "again"
        assert result["criteria"]["no_recent_again"]["met"]
        assert not result["eligible"]


# ===========================================================================
# 11. validate_request edge cases
# ===========================================================================


class TestValidateRequestEdgeCases:
    """Edge cases in production_record.validate_request."""

    @pytest.mark.adversarial
    def test_empty_string_grade_passes_grade_check(self):
        """Empty string is falsy, so `if grade and grade not in ALL_VALID_GRADES`
        short-circuits. But it's also not a valid grade."""
        data = _make_base_request(grade="")
        errors = production_record.validate_request(data)
        # "grade" field is "", which is falsy
        # `if not data.get(field)` catches it as missing
        assert any("grade" in e for e in errors)

    @pytest.mark.adversarial
    def test_attempt_number_zero_rejected(self):
        """attempt_number=0 should be rejected (must be positive)."""
        data = _make_base_request(attempt_number=0)
        errors = production_record.validate_request(data)
        assert any("attempt_number" in e for e in errors)

    @pytest.mark.adversarial
    def test_attempt_number_negative_rejected(self):
        """Negative attempt_number should be rejected."""
        data = _make_base_request(attempt_number=-1)
        errors = production_record.validate_request(data)
        assert any("attempt_number" in e for e in errors)

    @pytest.mark.adversarial
    def test_attempt_number_float_passes_isinstance_check(self):
        """Float attempt_number passes isinstance(x, int) check in Python
        only if it's a bool (bool is subclass of int). Regular floats fail."""
        data = _make_base_request(attempt_number=1.5)
        errors = production_record.validate_request(data)
        assert any("attempt_number" in e for e in errors)

    @pytest.mark.adversarial
    def test_attempt_number_bool_true_rejected(self):
        """bool is a subclass of int in Python but should be explicitly rejected."""
        data = _make_base_request(attempt_number=True)
        errors = production_record.validate_request(data)
        assert any("attempt_number" in e for e in errors), (
            "attempt_number=True (bool) must be rejected"
        )

    @pytest.mark.adversarial
    def test_input_mode_grade_cross_validation(self):
        """Cross-family grades are accepted for server-side normalization."""
        data = _make_base_request(grade="fast", input_mode="text")
        errors = production_record.validate_request(data)
        assert errors == []
        assert production_record.normalize_grade_for_input_mode("fast", "text") == "correct"

        data2 = _make_base_request(grade="correct", input_mode="voice")
        errors2 = production_record.validate_request(data2)
        assert errors2 == []
        assert production_record.normalize_grade_for_input_mode("correct", "voice") == "good"

        data3 = _make_base_request(grade="again", input_mode="text")
        assert not production_record.validate_request(data3)

        data4 = _make_base_request(grade="again", input_mode="voice")
        assert not production_record.validate_request(data4)


# ===========================================================================
# 12. Rebuild uniqueness from corrupted JSONL
# ===========================================================================


class TestRebuildFromCorruptedJSONL:
    """rebuild_from_attempts reads JSONL that may have been tampered with."""

    @pytest.mark.adversarial
    def test_rebuild_skips_malformed_lines(self, data_dir):
        """Malformed JSONL lines should be skipped during rebuild."""
        attempts_dir = os.path.join(data_dir, "production_attempts")
        os.makedirs(attempts_dir, exist_ok=True)

        now = datetime.datetime.now(datetime.timezone.utc)
        month = now.strftime("%Y-%m")
        path = os.path.join(attempts_dir, f"{month}.jsonl")

        with open(path, "w") as f:
            # Valid line
            valid = {
                "event": "record",
                "user_id": "u1",
                "key": "parlare",
                "session_id": "s1",
                "attempt_number": 1,
                "attempt_id": "att-1",
                "ts": now.isoformat(),
            }
            f.write(json.dumps(valid) + "\n")
            # Malformed line
            f.write("this is not json\n")
            # Another valid line
            valid2 = dict(valid, attempt_id="att-2", attempt_number=2, key="mangiare")
            f.write(json.dumps(valid2) + "\n")

        store = IdempotencyStore(data_dir)
        count = store.rebuild_from_attempts(attempts_dir)
        # Should have rebuilt 2 entries (from 2 different ukeys)
        assert count == 2

    @pytest.mark.adversarial
    def test_rebuild_with_missing_fields_skips_line(self, data_dir):
        """Lines missing required fields (user_id, key, etc.) are skipped."""
        attempts_dir = os.path.join(data_dir, "production_attempts")
        os.makedirs(attempts_dir, exist_ok=True)

        now = datetime.datetime.now(datetime.timezone.utc)
        month = now.strftime("%Y-%m")
        path = os.path.join(attempts_dir, f"{month}.jsonl")

        with open(path, "w") as f:
            # Line with missing user_id
            incomplete = {
                "event": "record",
                "key": "parlare",
                "session_id": "s1",
                "attempt_number": 1,
                "attempt_id": "att-1",
                "ts": now.isoformat(),
            }
            f.write(json.dumps(incomplete) + "\n")

        store = IdempotencyStore(data_dir)
        count = store.rebuild_from_attempts(attempts_dir)
        # user_id is empty string which is falsy, so `not all([uid, ...])` -> skip
        assert count == 0


# ===========================================================================
# 13. production_store edge cases
# ===========================================================================


class TestProductionStoreEdgeCases:
    """Edge cases in production_store read/write operations."""

    @pytest.mark.adversarial
    def test_update_production_field_on_entry_without_production_srs(self, data_dir):
        """update_production_field assumes entry has production_srs dict.
        If it doesn't (despite _ensure_production_fields), it KeyErrors."""
        import production_store

        path = os.path.join(data_dir, "srs_vocab.json")
        # Write entry WITHOUT production_srs and bypass _ensure_production_fields
        raw = {"parlare": {"translation": "to speak"}}
        with open(path, "w") as f:
            json.dump(raw, f)

        # _read_srs_file will call _ensure_production_fields, adding the key
        # But if we write directly and then call update_production_field,
        # _read_srs_file backfills it. So this should not crash.
        lock_path = os.path.join(data_dir, ".lock")
        result = production_store.update_production_field(
            path, "parlare", "status", "good", lock_path=lock_path
        )
        assert result is not None
        assert result["production_srs"]["status"] == "good"

    @pytest.mark.adversarial
    def test_write_production_state_nonexistent_key(self, data_dir):
        """Writing production state for a key that doesn't exist returns None."""
        import production_store

        path = os.path.join(data_dir, "srs_vocab.json")
        vocab_store._write_srs_file(path, {})

        lock_path = os.path.join(data_dir, ".lock")
        result = production_store.write_production_state(
            path, "nonexistent", {"status": "good"}, lock_path=lock_path
        )
        assert result is None


# ===========================================================================
# 14. Lock file separation (Codex Finding #1)
# ===========================================================================


class TestLockFileSeparation:
    """Idempotency store and vocab store must use different lock files."""

    @pytest.mark.adversarial
    def test_idempotency_lock_differs_from_vocab_lock(self, data_dir):
        """Idempotency store must NOT share VOCAB_LOCK_FILE to avoid deadlock."""
        vocab_lock = os.path.join(data_dir, ".vocab.lock")
        idemp_lock = os.path.join(data_dir, ".idempotency.lock")
        store = IdempotencyStore(data_dir, lock_path=idemp_lock)
        assert store.lock_path != vocab_lock

    @pytest.mark.adversarial
    def test_process_record_no_deadlock(self, data_dir):
        """process_record must not deadlock when hold_lock and write_production_state
        use different lock files."""
        import production_store

        srs_path = os.path.join(data_dir, "srs_vocab.json")
        vocab_lock = os.path.join(data_dir, ".vocab.lock")
        idemp_lock = os.path.join(data_dir, ".idempotency.lock")

        ps = dict(vocab_store._DEFAULT_PRODUCTION_SRS)
        vocab_store._write_srs_file(
            srs_path,
            {"parlare": {"translation": "to speak", "production_srs": ps}},
        )

        store = IdempotencyStore(data_dir, lock_path=idemp_lock)
        with store.hold_lock():
            result = production_store.write_production_state(
                srs_path, "parlare", {"status": "good"}, lock_path=vocab_lock,
            )
        assert result is not None


# ===========================================================================
# 15. Card endpoint reads production_assets (Codex Finding #2)
# ===========================================================================


class TestCardReadsProductionAssets:
    """get_card must read anchor_sentence from production_assets, not top-level."""

    @pytest.mark.adversarial
    def test_card_returns_generated_assets(self, data_dir):
        """After lazy generation, card must return the generated anchor sentence."""
        import production_content_generator
        import production_due

        srs_path = os.path.join(data_dir, "srs_vocab.json")
        lock_path = os.path.join(data_dir, ".lock")
        vocab_store._write_srs_file(
            srs_path,
            {
                "parlare": {
                    "translation": "to speak",
                    "production_srs": dict(vocab_store._DEFAULT_PRODUCTION_SRS),
                    "generation_status": "complete",
                    "production_assets": {
                        "schema_version": (
                            production_content_generator.PRODUCTION_CONTENT_SCHEMA_VERSION
                        ),
                        "anchor_sentence_it": "Io parlo italiano.",
                        "anchor_sentence_en": "I speak Italian.",
                        "variations": [
                            {
                                "prompt_en": "Say that you speak Italian.",
                                "target_it": "Parlo italiano.",
                                "tense": "presente",
                                "person": "1st_person_singular",
                            },
                            {
                                "prompt_en": "Say that she spoke Italian.",
                                "target_it": "Ha parlato italiano.",
                                "tense": "passato prossimo",
                                "person": "3rd_person_singular",
                            },
                            {
                                "prompt_en": "Say that you would speak Italian.",
                                "target_it": "Parlerei italiano.",
                                "tense": "condizionale presente",
                                "person": "1st_person_singular",
                            },
                        ],
                    },
                }
            },
        )

        import cost_ledger as cost_mod

        ledger = cost_mod.CostLedger(data_dir)
        result = production_due.get_card(srs_path, "parlare", lock_path, ledger)
        assert result["status_code"] == 200
        assert result["body"]["anchor_sentence"] == "Io parlo italiano."
        assert len(result["body"]["production_prompts"]) == 3
