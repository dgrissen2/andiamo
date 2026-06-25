"""Tests for analytics_metrics.py — metrics collector skeleton."""

import analytics_metrics
import pytest


def test_increment_and_get():
    c = analytics_metrics.MetricsCollector()
    c.increment("test_counter")
    assert c.get("test_counter") == 1
    c.increment("test_counter", 5)
    assert c.get("test_counter") == 6


def test_get_unknown_returns_zero():
    c = analytics_metrics.MetricsCollector()
    assert c.get("nonexistent") == 0


def test_get_all():
    c = analytics_metrics.MetricsCollector()
    c.increment("a")
    c.increment("b", 3)
    assert c.get_all() == {"a": 1, "b": 3}


def test_rate_success():
    c = analytics_metrics.MetricsCollector()
    c.increment("success", 3)
    c.increment("total", 4)
    assert c.rate("success", "total") == 0.75


def test_rate_zero_total():
    c = analytics_metrics.MetricsCollector()
    assert c.rate("success", "total") is None


def test_reset():
    c = analytics_metrics.MetricsCollector()
    c.increment("x", 10)
    c.reset()
    assert c.get("x") == 0
    assert c.get_all() == {}


def test_snapshot_with_generation_metrics():
    c = analytics_metrics.MetricsCollector()
    c.increment("lazy_generation_total", 10)
    c.increment("lazy_generation_success", 8)
    snap = c.snapshot()
    assert snap["rates"]["lazy_generation_success_rate"] == 0.8


def test_snapshot_no_generation():
    c = analytics_metrics.MetricsCollector()
    snap = c.snapshot()
    assert "lazy_generation_success_rate" not in snap["rates"]


def test_global_collector():
    c = analytics_metrics.get_collector()
    assert isinstance(c, analytics_metrics.MetricsCollector)


# ─── Gate-C metrics (C.7) ───

import os

import production_attempts


def test_gate_c_increment_and_read(tmp_path):
    data_dir = str(tmp_path)
    v = analytics_metrics.increment_gate_c(data_dir, "test_counter")
    assert v == 1
    v = analytics_metrics.increment_gate_c(data_dir, "test_counter", delta=4)
    assert v == 5
    assert analytics_metrics.read_gate_c_counter(data_dir, "test_counter") == 5


def test_gate_c_unknown_counter_returns_zero(tmp_path):
    assert analytics_metrics.read_gate_c_counter(str(tmp_path), "missing") == 0


def test_gate_c_corrupted_file_returns_empty(tmp_path):
    data_dir = str(tmp_path)
    path = os.path.join(data_dir, analytics_metrics.GATE_C_COUNTER_FILE)
    with open(path, "w") as f:
        f.write("not-json{")
    assert analytics_metrics.read_gate_c_counter(data_dir, "x") == 0


def _eval_line(grade, source="local", user_id="u1"):
    return production_attempts.make_evaluate_line(
        user_id=user_id,
        attempt_id=f"a-{grade}-{source}",
        evaluation_id=f"e-{grade}-{source}",
        session_id="s",
        key="parlare",
        prompt_id="p",
        input_mode="text",
        grade=grade,
        latency_ms=1000,
        utterance_ms=None,
        had_scaffold=False,
        attempt_number=1,
        evaluation_source=source,
        had_recovered_promotion=False,
        ts="2026-05-01T10:00:00+00:00",
    )


def test_local_eval_success_rate_basic(tmp_path):
    attempts_dir = str(tmp_path / "attempts")
    os.makedirs(attempts_dir, exist_ok=True)

    for grade in ["correct", "needs_work", "again"]:
        production_attempts.append_line(attempts_dir, _eval_line(grade))
    # invalid grade
    bad = _eval_line("garbage")
    bad["event"] = "evaluate"
    # Skip schema validation by directly writing
    import json

    with open(os.path.join(attempts_dir, "2026-05.jsonl"), "a") as f:
        f.write(json.dumps(bad) + "\n")

    # remote source — excluded from local denominator
    production_attempts.append_line(attempts_dir, _eval_line("correct", source="server"))

    result = analytics_metrics.compute_local_eval_success_rate(attempts_dir)
    assert result["denominator"] == 4  # 3 valid local + 1 garbage local
    assert result["numerator"] == 3
    assert abs(result["rate"] - 0.75) < 1e-9


def test_local_eval_success_rate_empty(tmp_path):
    attempts_dir = str(tmp_path / "attempts")
    os.makedirs(attempts_dir, exist_ok=True)
    result = analytics_metrics.compute_local_eval_success_rate(attempts_dir)
    assert result["rate"] == 0.0
    assert result["denominator"] == 0


def test_local_eval_filters_by_user(tmp_path):
    attempts_dir = str(tmp_path / "attempts")
    os.makedirs(attempts_dir, exist_ok=True)
    production_attempts.append_line(attempts_dir, _eval_line("correct", user_id="u1"))
    production_attempts.append_line(attempts_dir, _eval_line("again", user_id="u2"))

    r_u1 = analytics_metrics.compute_local_eval_success_rate(attempts_dir, user_id="u1")
    assert r_u1["denominator"] == 1
    assert r_u1["numerator"] == 1


def _record_recovered_line(user_id="u1", suffix=""):
    return production_attempts.make_record_line(
        user_id=user_id,
        attempt_id=f"a-r{suffix}",
        session_id="s",
        key="parlare",
        prompt_id=f"p{suffix}",
        input_mode="voice",
        grade="recovered",
        latency_ms=1000,
        utterance_ms=800,
        had_scaffold=False,
        attempt_number=2,
        evaluation_source="local",
        had_recovered_promotion=True,
        ts="2026-05-01T10:00:00+00:00",
    )


def test_recovered_false_positive_rate(tmp_path):
    data_dir = str(tmp_path)
    attempts_dir = str(tmp_path / "attempts")
    os.makedirs(attempts_dir, exist_ok=True)

    # 8 accepted recovered records
    for i in range(8):
        production_attempts.append_line(
            attempts_dir, _record_recovered_line(suffix=str(i))
        )
    # 2 rejected by server
    analytics_metrics.increment_gate_c(data_dir, "recovered_invalid_count", delta=2)

    result = analytics_metrics.compute_recovered_detection_false_positive_rate(
        data_dir, attempts_dir
    )
    assert result["numerator"] == 2
    assert result["denominator"] == 10
    assert abs(result["rate"] - 0.2) < 1e-9


def test_recovered_false_positive_rate_empty(tmp_path):
    data_dir = str(tmp_path)
    attempts_dir = str(tmp_path / "attempts")
    os.makedirs(attempts_dir, exist_ok=True)
    result = analytics_metrics.compute_recovered_detection_false_positive_rate(
        data_dir, attempts_dir
    )
    assert result["rate"] == 0.0
    assert result["denominator"] == 0


def test_increment_zero_is_noop_returns_current(tmp_path):
    data_dir = str(tmp_path)
    analytics_metrics.increment_gate_c(data_dir, "c")
    assert analytics_metrics.increment_gate_c(data_dir, "c", delta=0) == 1


# ─── Gate-F metrics (F.5) ───


def test_reading_boost_completion_rate_basic(tmp_path):
    data_dir = str(tmp_path)
    analytics_metrics.increment_gate_c(data_dir, "reading_boost_started", delta=10)
    analytics_metrics.increment_gate_c(data_dir, "reading_boost_completed", delta=6)
    r = analytics_metrics.compute_reading_boost_completion_rate(data_dir)
    assert r["numerator"] == 6
    assert r["denominator"] == 10
    assert abs(r["rate"] - 0.6) < 1e-9


def test_reading_boost_completion_rate_zero_started(tmp_path):
    r = analytics_metrics.compute_reading_boost_completion_rate(str(tmp_path))
    assert r["rate"] == 0.0
    assert r["denominator"] == 0


def test_downstream_scenario_lift_basic(tmp_path):
    attempts_dir = str(tmp_path / "attempts")
    os.makedirs(attempts_dir, exist_ok=True)

    rb_marker = production_attempts.make_evaluate_line(
        user_id="u1",
        attempt_id="rb-a",
        evaluation_id="rb-e",
        session_id="sess-A",
        key="x",
        prompt_id="reading_boost_intro",
        input_mode="text",
        grade="correct",
        latency_ms=1000,
        utterance_ms=None,
        had_scaffold=False,
        attempt_number=1,
        evaluation_source="local",
        had_recovered_promotion=False,
        ts="2026-05-01T10:00:00+00:00",
    )
    production_attempts.append_line(attempts_dir, rb_marker)
    for i in range(3):
        line = production_attempts.make_record_line(
            user_id="u1",
            attempt_id=f"sc-a-{i}",
            session_id="sess-A",
            key="x",
            prompt_id=f"variation_{i}",
            input_mode="text",
            grade="correct",
            latency_ms=1500,
            utterance_ms=None,
            had_scaffold=False,
            attempt_number=1,
            evaluation_source="llm",
            had_recovered_promotion=False,
            ts="2026-05-01T10:05:00+00:00",
        )
        production_attempts.append_line(attempts_dir, line)

    for i, grade in enumerate(["again", "again", "good"]):
        line = production_attempts.make_record_line(
            user_id="u1",
            attempt_id=f"sc-b-{i}",
            session_id="sess-B",
            key="x",
            prompt_id=f"variation_{i}",
            input_mode="text",
            grade=grade,
            latency_ms=1500,
            utterance_ms=None,
            had_scaffold=False,
            attempt_number=1,
            evaluation_source="llm",
            had_recovered_promotion=False,
            ts="2026-05-01T11:00:00+00:00",
        )
        production_attempts.append_line(attempts_dir, line)

    r = analytics_metrics.compute_downstream_scenario_success_lift_pp(attempts_dir)
    assert r["post_rb_n"] == 3
    assert r["baseline_n"] == 3
    assert r["post_rb_rate"] == pytest.approx(1.0)
    assert r["baseline_rate"] == pytest.approx(1 / 3)
    assert r["lift_pp"] > 60


def test_downstream_lift_empty_returns_zero(tmp_path):
    attempts_dir = str(tmp_path / "attempts")
    os.makedirs(attempts_dir, exist_ok=True)
    r = analytics_metrics.compute_downstream_scenario_success_lift_pp(attempts_dir)
    assert r["baseline_n"] == 0
    assert r["post_rb_n"] == 0
    assert r["lift_pp"] == 0.0


# ─── Gate-G metrics (G.5) ───


def test_session_start_rate_basic(tmp_path):
    data_dir = str(tmp_path)
    analytics_metrics.increment_gate_c(data_dir, "session_offered", delta=20)
    analytics_metrics.increment_gate_c(data_dir, "session_started", delta=15)
    r = analytics_metrics.compute_session_start_rate(data_dir)
    assert r["numerator"] == 15
    assert r["denominator"] == 20
    assert abs(r["rate"] - 0.75) < 1e-9


def test_session_start_rate_zero_offered(tmp_path):
    r = analytics_metrics.compute_session_start_rate(str(tmp_path))
    assert r["rate"] == 0.0
    assert r["denominator"] == 0


def test_complaint_count_placeholder(tmp_path):
    data_dir = str(tmp_path)
    assert analytics_metrics.get_gate_g_complaint_count(data_dir) == 0
    analytics_metrics.increment_gate_c(data_dir, "user_complaint_count", delta=2)
    assert analytics_metrics.get_gate_g_complaint_count(data_dir) == 2


def test_badge_confusion_placeholder(tmp_path):
    data_dir = str(tmp_path)
    assert analytics_metrics.get_gate_g_badge_confusion(data_dir) == 0
    analytics_metrics.increment_gate_c(data_dir, "badge_confusion_incidents", delta=1)
    assert analytics_metrics.get_gate_g_badge_confusion(data_dir) == 1
