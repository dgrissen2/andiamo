"""Tests for mistake log helpers in server.py (_load_mistake_stats)."""

import json

import pytest


@pytest.fixture(autouse=True)
def _patch_env(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "dummy")


@pytest.fixture()
def import_server():
    """Import server with dummy API key set.

    Restores the original cached module on teardown so later tests that
    monkeypatch the shared ``server`` module (and routes that do ``import server``)
    see the same object — otherwise this reload leaks a fresh module instance.
    """
    import sys

    original = sys.modules.get("server")
    # Remove cached module so monkeypatched env takes effect
    sys.modules.pop("server", None)
    import server  # noqa: PLC0415

    yield server

    if original is not None:
        sys.modules["server"] = original
    else:
        sys.modules.pop("server", None)


@pytest.fixture()
def mistakes_file(tmp_path, import_server):
    """Point server.MISTAKES_FILE at a temp file and return its path."""
    path = str(tmp_path / "mistakes.jsonl")
    import_server.MISTAKES_FILE = path
    return path


def _write_mistakes(path, records):
    with open(path, "w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r) + "\n")


# ─── _load_mistake_stats ───


def test_missing_file_returns_empty(import_server, tmp_path):
    import_server.MISTAKES_FILE = str(tmp_path / "nonexistent.jsonl")
    result = import_server._load_mistake_stats(["sentire"])
    assert result == {"error_counts": {}, "top_errors": [], "top_tenses": []}


def test_empty_file_returns_empty(import_server, mistakes_file):
    open(mistakes_file, "w").close()
    result = import_server._load_mistake_stats(["sentire"])
    assert result == {"error_counts": {}, "top_errors": [], "top_tenses": []}


def test_malformed_lines_are_skipped(import_server, mistakes_file):
    with open(mistakes_file, "w") as f:
        f.write("not json\n")
        f.write(json.dumps({"word": "sentire", "error_type": "conjugation"}) + "\n")
    result = import_server._load_mistake_stats(["sentire"])
    assert result["error_counts"]["conjugation"] == 1


def test_filters_to_requested_words(import_server, mistakes_file):
    _write_mistakes(
        mistakes_file,
        [
            {"word": "sentire", "error_type": "conjugation"},
            {"word": "andare", "error_type": "word_order"},
        ],
    )
    result = import_server._load_mistake_stats(["sentire"])
    assert "conjugation" in result["error_counts"]
    assert "word_order" not in result["error_counts"]


def test_threshold_at_exactly_30_pct(import_server, mistakes_file):
    # 3 conjugation + 7 of other = 3/max(10,10) = 0.30 — exactly at threshold, should fire
    records = [{"word": "sentire", "error_type": "conjugation"}] * 3
    records += [{"word": "sentire", "error_type": "word_order"}] * 7
    _write_mistakes(mistakes_file, records)
    result = import_server._load_mistake_stats(["sentire"])
    assert any(et == "conjugation" for et, _ in result["top_errors"])


def test_below_threshold_excluded(import_server, mistakes_file):
    # 2 conjugation / max(10,10) = 0.20 — below 30%, should NOT fire
    records = [{"word": "sentire", "error_type": "conjugation"}] * 2
    records += [{"word": "sentire", "error_type": "word_order"}] * 8
    _write_mistakes(mistakes_file, records)
    result = import_server._load_mistake_stats(["sentire"])
    assert not any(et == "conjugation" for et, _ in result["top_errors"])


def test_top_tenses_from_conjugation_errors(import_server, mistakes_file):
    records = [
        {"word": "sentire", "error_type": "conjugation", "tense": "condizionale presente"},
        {"word": "sentire", "error_type": "conjugation", "tense": "condizionale presente"},
        {"word": "sentire", "error_type": "conjugation", "tense": "passato prossimo"},
    ]
    _write_mistakes(mistakes_file, records)
    result = import_server._load_mistake_stats(["sentire"])
    assert result["top_tenses"][0] == "condizionale presente"


def test_window_truncates_to_50(import_server, mistakes_file):
    # Write 60 records for 'sentire', first 10 are word_order, last 50 are conjugation
    records = [{"word": "sentire", "error_type": "word_order"}] * 10
    records += [{"word": "sentire", "error_type": "conjugation"}] * 50
    _write_mistakes(mistakes_file, records)
    result = import_server._load_mistake_stats(["sentire"])
    # Only the last 50 lines read; all 50 are conjugation errors
    assert result["error_counts"].get("word_order", 0) == 0
    assert result["error_counts"]["conjugation"] == 50


def test_no_matches_returns_empty(import_server, mistakes_file):
    _write_mistakes(
        mistakes_file,
        [
            {"word": "andare", "error_type": "conjugation"},
        ],
    )
    result = import_server._load_mistake_stats(["sentire"])
    assert result == {"error_counts": {}, "top_errors": [], "top_tenses": []}
