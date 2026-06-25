"""Tests for baseline_calculator.py — production latency baseline."""

import datetime

import baseline_calculator
import pytest

import production_attempts


@pytest.fixture
def attempts_dir(tmp_path):
    d = tmp_path / "production_attempts"
    d.mkdir()
    return str(d)


def _append_record(
    attempts_dir,
    *,
    user_id="user1",
    input_mode="voice",
    latency_ms=2500,
    ts="2026-05-01T10:00:00+00:00",
    attempt_id="aaaa",
):
    line = production_attempts.make_record_line(
        user_id=user_id,
        attempt_id=attempt_id,
        session_id="sess-1",
        key="parlare",
        prompt_id="p-1",
        input_mode=input_mode,
        grade="good",
        latency_ms=latency_ms,
        utterance_ms=800,
        had_scaffold=False,
        attempt_number=1,
        evaluation_source="local",
        had_recovered_promotion=False,
        ts=ts,
    )
    production_attempts.append_line(attempts_dir, line)


def test_invalid_input_mode_raises(attempts_dir):
    with pytest.raises(ValueError):
        baseline_calculator.compute_baseline(attempts_dir, "user1", "image")


def test_below_min_returns_default_voice(attempts_dir):
    now = datetime.datetime(2026, 5, 4, tzinfo=datetime.timezone.utc)
    for i in range(5):
        _append_record(attempts_dir, latency_ms=2000, attempt_id=f"a{i}")
    result = baseline_calculator.compute_baseline(
        attempts_dir, "user1", "voice", now=now
    )
    assert result["is_default"] is True
    assert result["baseline_ms"] == baseline_calculator.DEFAULT_BASELINE_VOICE_MS
    assert result["sample_size"] == 5


def test_below_min_returns_default_text(attempts_dir):
    now = datetime.datetime(2026, 5, 4, tzinfo=datetime.timezone.utc)
    result = baseline_calculator.compute_baseline(
        attempts_dir, "user1", "text", now=now
    )
    assert result["is_default"] is True
    assert result["baseline_ms"] == baseline_calculator.DEFAULT_BASELINE_TEXT_MS
    assert result["sample_size"] == 0


def test_at_min_threshold_computes_mean(attempts_dir):
    now = datetime.datetime(2026, 5, 4, tzinfo=datetime.timezone.utc)
    for i in range(20):
        _append_record(
            attempts_dir,
            latency_ms=2000,
            attempt_id=f"a{i}",
            ts="2026-05-01T10:00:00+00:00",
        )
    result = baseline_calculator.compute_baseline(
        attempts_dir, "user1", "voice", now=now
    )
    assert result["is_default"] is False
    assert result["baseline_ms"] == 2000
    assert result["sample_size"] == 20


def test_filters_null_zero_negative_and_bool_latency(attempts_dir):
    now = datetime.datetime(2026, 5, 4, tzinfo=datetime.timezone.utc)
    for i in range(20):
        _append_record(
            attempts_dir,
            latency_ms=3000,
            attempt_id=f"a{i}",
            ts="2026-05-01T10:00:00+00:00",
        )
    # Add bad lines that should be filtered
    for i, bad in enumerate([None, 0, -100]):
        _append_record(
            attempts_dir,
            latency_ms=bad,
            attempt_id=f"bad{i}",
            ts="2026-05-01T11:00:00+00:00",
        )
    # Bool would be valid as int subclass; the calculator must reject it
    line = production_attempts.make_record_line(
        user_id="user1",
        attempt_id="bool-1",
        session_id="sess-1",
        key="parlare",
        prompt_id="p-1",
        input_mode="voice",
        grade="good",
        latency_ms=True,  # type: ignore[arg-type]
        utterance_ms=800,
        had_scaffold=False,
        attempt_number=1,
        evaluation_source="local",
        had_recovered_promotion=False,
        ts="2026-05-01T12:00:00+00:00",
    )
    production_attempts.append_line(attempts_dir, line)

    result = baseline_calculator.compute_baseline(
        attempts_dir, "user1", "voice", now=now
    )
    assert result["sample_size"] == 20
    assert result["baseline_ms"] == 3000


def test_filters_other_users(attempts_dir):
    now = datetime.datetime(2026, 5, 4, tzinfo=datetime.timezone.utc)
    for i in range(20):
        _append_record(
            attempts_dir,
            user_id="user1",
            latency_ms=2000,
            attempt_id=f"u1-{i}",
        )
    for i in range(5):
        _append_record(
            attempts_dir,
            user_id="user2",
            latency_ms=99999,
            attempt_id=f"u2-{i}",
        )
    result = baseline_calculator.compute_baseline(
        attempts_dir, "user1", "voice", now=now
    )
    assert result["sample_size"] == 20
    assert result["baseline_ms"] == 2000


def test_filters_other_input_modes(attempts_dir):
    now = datetime.datetime(2026, 5, 4, tzinfo=datetime.timezone.utc)
    for i in range(20):
        _append_record(
            attempts_dir,
            input_mode="voice",
            latency_ms=2000,
            attempt_id=f"v-{i}",
        )
    for i in range(20):
        _append_record(
            attempts_dir,
            input_mode="text",
            latency_ms=8000,
            attempt_id=f"t-{i}",
        )
    voice = baseline_calculator.compute_baseline(
        attempts_dir, "user1", "voice", now=now
    )
    text = baseline_calculator.compute_baseline(
        attempts_dir, "user1", "text", now=now
    )
    assert voice["baseline_ms"] == 2000
    assert text["baseline_ms"] == 8000


def test_excludes_attempts_outside_window(attempts_dir):
    now = datetime.datetime(2026, 5, 4, tzinfo=datetime.timezone.utc)
    # Old: 60 days back — outside 30-day window
    for i in range(20):
        _append_record(
            attempts_dir,
            latency_ms=99999,
            attempt_id=f"old-{i}",
            ts="2026-03-01T10:00:00+00:00",
        )
    # Recent: within window
    for i in range(20):
        _append_record(
            attempts_dir,
            latency_ms=2000,
            attempt_id=f"new-{i}",
            ts="2026-04-25T10:00:00+00:00",
        )
    result = baseline_calculator.compute_baseline(
        attempts_dir, "user1", "voice", now=now
    )
    assert result["sample_size"] == 20
    assert result["baseline_ms"] == 2000


def test_handles_missing_directory_gracefully(tmp_path):
    nonexistent = str(tmp_path / "does_not_exist")
    now = datetime.datetime(2026, 5, 4, tzinfo=datetime.timezone.utc)
    result = baseline_calculator.compute_baseline(
        nonexistent, "user1", "voice", now=now
    )
    assert result["is_default"] is True
    assert result["sample_size"] == 0


def test_months_for_window_spans_year_boundary():
    now = datetime.datetime(2026, 1, 15, tzinfo=datetime.timezone.utc)
    months = baseline_calculator._months_for_window(now, 30)
    assert "2025-12" in months
    assert "2026-01" in months


def test_parse_ts_accepts_z_and_offset():
    assert baseline_calculator._parse_ts("2026-05-01T10:00:00Z") is not None
    assert baseline_calculator._parse_ts("2026-05-01T10:00:00+00:00") is not None
    assert baseline_calculator._parse_ts("not-a-date") is None
    assert baseline_calculator._parse_ts(None) is None


def test_rounds_mean_to_int(attempts_dir):
    now = datetime.datetime(2026, 5, 4, tzinfo=datetime.timezone.utc)
    # Mean of 1500 and 2501 over 20 entries = (10*1500 + 10*2501) / 20 = 2000.5 → 2000 (banker's? round-half-even)
    # Use explicit values to avoid ambiguity
    for i in range(10):
        _append_record(attempts_dir, latency_ms=1000, attempt_id=f"lo-{i}")
    for i in range(10):
        _append_record(attempts_dir, latency_ms=3000, attempt_id=f"hi-{i}")
    result = baseline_calculator.compute_baseline(
        attempts_dir, "user1", "voice", now=now
    )
    assert result["baseline_ms"] == 2000
    assert isinstance(result["baseline_ms"], int)
