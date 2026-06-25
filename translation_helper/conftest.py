"""Pytest configuration for translation_helper tests.

Module-level setup runs before pytest collects test modules that import
`server`. Without this, `from server import ...` at module top fails because
`server.py` constructs a Groq client at import time and Groq raises if
GROQ_API_KEY is unset.
"""

import os
import sys
from pathlib import Path

os.environ.setdefault("GROQ_API_KEY", "test-only-not-real")

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import pytest


@pytest.fixture
def tmp_srs_store(tmp_path):
    """Path to a temp SRS JSON file so tests don't pollute the real store."""
    return tmp_path / "srs.json"
