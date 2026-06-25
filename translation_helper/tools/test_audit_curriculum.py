"""Tests for tools/audit_curriculum.py (P.3 + P.5)."""

import json
import os
import subprocess
import sys

import pytest

SCRIPT = os.path.join(os.path.dirname(__file__), "audit_curriculum.py")


def _make_curriculum(tmp_path, categories):
    path = tmp_path / "b1.json"
    path.write_text(json.dumps({"version": "test", "categories": categories}))
    return str(path)


def _make_vocab(tmp_path, entries):
    path = tmp_path / "vocab.json"
    path.write_text(json.dumps(entries))
    return str(path)


def _run(args, expected_exit):
    result = subprocess.run(
        [sys.executable, SCRIPT, *args, "--json"],
        capture_output=True,
        text=True,
    )
    assert result.returncode == expected_exit, (
        f"got {result.returncode}, stderr={result.stderr}, stdout={result.stdout}"
    )
    return json.loads(result.stdout) if result.stdout.strip() else None


def test_clean_curriculum_exits_zero(tmp_path):
    cur = _make_curriculum(
        tmp_path,
        [
            {
                "category_id": "travel",
                "label": "Travel",
                "subcategories": ["a"],
                "common_scenarios": ["s"],
                "example_seed_words": ["w1", "w2", "w3", "w4"],
            }
        ],
    )
    vocab = _make_vocab(tmp_path, {"k": {"b1_category": "travel"}})
    out = _run(
        ["--curriculum", cur, "--vocab", vocab, "--report", str(tmp_path / "r.md")],
        expected_exit=0,
    )
    assert out["references"]["orphans"] == []
    assert out["references"]["unused"] == []


def test_orphan_category_exits_one(tmp_path):
    cur = _make_curriculum(
        tmp_path,
        [
            {
                "category_id": "travel",
                "subcategories": ["a"],
                "common_scenarios": ["s"],
                "example_seed_words": ["w1", "w2", "w3", "w4"],
            }
        ],
    )
    vocab = _make_vocab(tmp_path, {"k": {"b1_category": "ghost_category"}})
    out = _run(
        ["--curriculum", cur, "--vocab", vocab, "--report", str(tmp_path / "r.md")],
        expected_exit=1,
    )
    assert out["references"]["orphans"] == ["ghost_category"]


def test_unused_categories_reported(tmp_path):
    cur = _make_curriculum(
        tmp_path,
        [
            {
                "category_id": "a",
                "subcategories": ["s"],
                "common_scenarios": ["sc"],
                "example_seed_words": ["w1", "w2", "w3", "w4"],
            },
            {
                "category_id": "b",
                "subcategories": ["s"],
                "common_scenarios": ["sc"],
                "example_seed_words": ["w1", "w2", "w3", "w4"],
            },
        ],
    )
    vocab = _make_vocab(tmp_path, {"k": {"b1_category": "a"}})
    out = _run(
        ["--curriculum", cur, "--vocab", vocab, "--report", str(tmp_path / "r.md")],
        expected_exit=0,
    )
    assert out["references"]["unused"] == ["b"]


def test_low_seed_words_flagged(tmp_path):
    cur = _make_curriculum(
        tmp_path,
        [
            {
                "category_id": "sparse",
                "subcategories": ["s"],
                "common_scenarios": ["sc"],
                "example_seed_words": ["only_one"],
            }
        ],
    )
    vocab = _make_vocab(tmp_path, {})
    out = _run(
        ["--curriculum", cur, "--vocab", vocab, "--report", str(tmp_path / "r.md")],
        expected_exit=0,
    )
    assert out["findings"]["low_seed_words"][0]["id"] == "sparse"
    assert out["findings"]["low_seed_words"][0]["count"] == 1


def test_empty_subcategories_and_scenarios_flagged(tmp_path):
    cur = _make_curriculum(
        tmp_path,
        [
            {
                "category_id": "incomplete",
                "subcategories": [],
                "common_scenarios": [],
                "example_seed_words": ["w1", "w2", "w3", "w4"],
            }
        ],
    )
    vocab = _make_vocab(tmp_path, {})
    out = _run(
        ["--curriculum", cur, "--vocab", vocab, "--report", str(tmp_path / "r.md")],
        expected_exit=0,
    )
    assert "incomplete" in out["findings"]["empty_subcategories"]
    assert "incomplete" in out["findings"]["empty_scenarios"]


def test_missing_curriculum_exits_two(tmp_path):
    out = subprocess.run(
        [
            sys.executable,
            SCRIPT,
            "--curriculum",
            str(tmp_path / "nonexistent.json"),
            "--vocab",
            str(tmp_path / "v.json"),
            "--json",
        ],
        capture_output=True,
        text=True,
    )
    assert out.returncode == 2


def test_invalid_json_curriculum_exits_two(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("not valid {")
    out = subprocess.run(
        [
            sys.executable,
            SCRIPT,
            "--curriculum",
            str(bad),
            "--vocab",
            str(tmp_path / "v.json"),
            "--json",
        ],
        capture_output=True,
        text=True,
    )
    assert out.returncode == 2


def test_walks_nested_b1_category_references(tmp_path):
    """Categories nested deep in saved_vocab are still found."""
    cur = _make_curriculum(
        tmp_path,
        [
            {
                "category_id": "deep",
                "subcategories": ["s"],
                "common_scenarios": ["sc"],
                "example_seed_words": ["w1", "w2", "w3", "w4"],
            }
        ],
    )
    vocab = _make_vocab(
        tmp_path,
        {
            "outer": {
                "production_assets": {
                    "metadata": {"b1_category": "deep"},
                }
            }
        },
    )
    out = _run(
        ["--curriculum", cur, "--vocab", vocab, "--report", str(tmp_path / "r.md")],
        expected_exit=0,
    )
    assert out["references"]["orphans"] == []
    assert out["references"]["unused"] == []


def test_markdown_report_counts_orphan_references(tmp_path):
    """P.5 codex finding: markdown report must count orphans as references."""
    cur = _make_curriculum(
        tmp_path,
        [
            {
                "category_id": "exists",
                "subcategories": ["s"],
                "common_scenarios": ["sc"],
                "example_seed_words": ["w1", "w2", "w3", "w4"],
            }
        ],
    )
    # Vocab references one orphan only — none of the defined categories.
    vocab = _make_vocab(tmp_path, {"k": {"b1_category": "ghost"}})
    report_path = tmp_path / "report.md"
    result = subprocess.run(
        [
            sys.executable,
            SCRIPT,
            "--curriculum",
            cur,
            "--vocab",
            vocab,
            "--report",
            str(report_path),
        ],
        capture_output=True,
        text=True,
    )
    # Exit 1 because there's an orphan, but the report file is still written.
    assert result.returncode == 1
    text = report_path.read_text()
    # Should report 1 referenced category (the orphan), not 0.
    assert "Categories referenced by saved_vocab.json: 1" in text


def test_real_curriculum_passes_audit():
    """The shipped b1_curriculum.json has no orphans against current saved_vocab."""
    repo_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    curriculum_path = os.path.join(repo_root, "translation_helper", "b1_curriculum.json")
    vocab_path = os.path.join(repo_root, "translation_helper", "saved_vocab.json")
    if not os.path.exists(curriculum_path):
        pytest.skip("b1_curriculum.json not found")

    args = [sys.executable, SCRIPT, "--curriculum", curriculum_path, "--json"]
    if os.path.exists(vocab_path):
        args += ["--vocab", vocab_path]
    result = subprocess.run(args, capture_output=True, text=True)
    # Real data should not have orphans (exit 0). If this fails, the audit
    # has caught real drift between saved_vocab and the curriculum.
    assert result.returncode == 0, (
        f"audit found orphans on real data: stderr={result.stderr}, stdout={result.stdout}"
    )
