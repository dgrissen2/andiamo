"""Tests for production_attempts.py — frozen JSONL attempt log."""

import json
import os

import production_attempts
import pytest


@pytest.fixture
def attempts_dir(tmp_path):
    d = tmp_path / "production_attempts"
    d.mkdir()
    return str(d)


def _make_record(**overrides):
    defaults = {
        "user_id": "user1",
        "attempt_id": "aaaa-1111",
        "session_id": "sess-1111",
        "key": "parlare",
        "prompt_id": "prompt-1",
        "input_mode": "voice",
        "grade": "good",
        "latency_ms": 1200,
        "utterance_ms": 800,
        "had_scaffold": False,
        "attempt_number": 1,
        "evaluation_source": "local",
        "had_recovered_promotion": False,
        "ts": "2026-04-27T10:00:00Z",
    }
    defaults.update(overrides)
    return production_attempts.make_record_line(**defaults)


def _make_evaluate(**overrides):
    defaults = {
        "user_id": "user1",
        "attempt_id": "aaaa-1111",
        "evaluation_id": "eval-1111",
        "session_id": "sess-1111",
        "key": "parlare",
        "prompt_id": "prompt-1",
        "input_mode": "text",
        "grade": "correct",
        "latency_ms": 900,
        "utterance_ms": None,
        "had_scaffold": False,
        "attempt_number": 1,
        "evaluation_source": "llm",
        "had_recovered_promotion": False,
        "ts": "2026-04-27T10:05:00Z",
    }
    defaults.update(overrides)
    return production_attempts.make_evaluate_line(**defaults)


# ─── validate_line ───


def test_valid_record_line():
    line = _make_record()
    assert production_attempts.validate_line(line) == []


def test_valid_evaluate_line():
    line = _make_evaluate()
    assert production_attempts.validate_line(line) == []


def test_invalid_event():
    line = _make_record()
    line["event"] = "bogus"
    errors = production_attempts.validate_line(line)
    assert any("invalid event" in e for e in errors)


def test_missing_fields():
    line = {"event": "record", "user_id": "u1"}
    errors = production_attempts.validate_line(line)
    assert any("missing fields" in e for e in errors)


def test_evaluate_requires_evaluation_id():
    line = _make_evaluate()
    del line["evaluation_id"]
    errors = production_attempts.validate_line(line)
    assert any("evaluation_id" in e for e in errors)


def test_invalid_input_mode():
    line = _make_record()
    line["input_mode"] = "gesture"
    errors = production_attempts.validate_line(line)
    assert any("input_mode" in e for e in errors)


def test_null_grade_is_valid():
    line = _make_record(grade=None)
    assert production_attempts.validate_line(line) == []


# ─── append_line + read_lines ───


def test_append_and_read(attempts_dir):
    line = _make_record()
    path = production_attempts.append_line(attempts_dir, line)
    assert os.path.exists(path)
    assert "2026-04" in path

    lines = production_attempts.read_lines(attempts_dir, months=["2026-04"])
    assert len(lines) == 1
    assert lines[0]["key"] == "parlare"
    assert lines[0]["event"] == "record"


def test_append_invalid_raises(attempts_dir):
    bad_line = {"event": "bogus"}
    with pytest.raises(ValueError, match="Invalid attempt line"):
        production_attempts.append_line(attempts_dir, bad_line)


def test_multiple_events_same_month(attempts_dir):
    production_attempts.append_line(attempts_dir, _make_record(key="parlare"))
    production_attempts.append_line(attempts_dir, _make_record(key="mangiare"))
    production_attempts.append_line(attempts_dir, _make_evaluate(key="parlare"))

    lines = production_attempts.read_lines(attempts_dir, months=["2026-04"])
    assert len(lines) == 3


def test_read_lines_skips_malformed(attempts_dir):
    path = os.path.join(attempts_dir, "2026-04.jsonl")
    with open(path, "w") as f:
        f.write(json.dumps(_make_record()) + "\n")
        f.write("not valid json\n")
        f.write(json.dumps(_make_record(key="correre")) + "\n")

    lines = production_attempts.read_lines(attempts_dir, months=["2026-04"])
    assert len(lines) == 2


def test_read_lines_missing_month(attempts_dir):
    lines = production_attempts.read_lines(attempts_dir, months=["2099-01"])
    assert lines == []


# ─── read_lines_for_key ───


def test_read_lines_for_key_filters(attempts_dir):
    production_attempts.append_line(attempts_dir, _make_record(key="parlare"))
    production_attempts.append_line(attempts_dir, _make_record(key="mangiare"))
    production_attempts.append_line(attempts_dir, _make_evaluate(key="parlare"))

    lines = production_attempts.read_lines_for_key(attempts_dir, "parlare", months=["2026-04"])
    assert len(lines) == 2
    assert all(line["key"] == "parlare" for line in lines)


# ─── evaluation_source lifecycle (§1.5.3) ───


def test_record_with_local_evaluation_source():
    line = _make_record(evaluation_source="local")
    assert line["evaluation_source"] == "local"
    assert production_attempts.validate_line(line) == []


def test_evaluate_with_llm_source():
    line = _make_evaluate(evaluation_source="llm")
    assert line["evaluation_source"] == "llm"
    assert production_attempts.validate_line(line) == []


def test_record_with_evaluation_id_cross_reference():
    line = _make_record(evaluation_id="eval-cross-ref")
    assert line["evaluation_id"] == "eval-cross-ref"
    assert production_attempts.validate_line(line) == []


# ─── both attempt_id and evaluation_id on evaluate (§28.13) ───


def test_evaluate_has_both_ids():
    line = _make_evaluate()
    assert "attempt_id" in line
    assert "evaluation_id" in line
    assert line["attempt_id"] != line["evaluation_id"]
