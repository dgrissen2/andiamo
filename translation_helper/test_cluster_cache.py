"""Tests for cluster_cache.py (E.1)."""

import os

import cluster_cache
import pytest


@pytest.fixture
def data_dir(tmp_path):
    return str(tmp_path)


def test_compute_key_is_deterministic():
    k1 = cluster_cache.compute_key(["andare", "venire"])
    k2 = cluster_cache.compute_key(["venire", "andare"])
    assert k1 == k2  # word order independent


def test_compute_key_varies_by_cluster_type():
    k1 = cluster_cache.compute_key(["x"], cluster_type="production")
    k2 = cluster_cache.compute_key(["x"], cluster_type="scenario")
    assert k1 != k2


def test_compute_key_varies_by_extra():
    k1 = cluster_cache.compute_key(["x"], extra={"theme": "travel"})
    k2 = cluster_cache.compute_key(["x"], extra={"theme": "food"})
    assert k1 != k2


def test_compute_key_is_hex_64():
    k = cluster_cache.compute_key(["x"])
    assert len(k) == 64
    int(k, 16)  # should not raise


def test_read_miss_returns_none(data_dir):
    assert cluster_cache.read(data_dir, "nonexistent") is None


def test_write_and_read_roundtrip(data_dir):
    payload = {"cluster_id": "abc", "prompts": [{"prompt_en": "Hi"}]}
    cluster_cache.write(data_dir, "key1", payload)
    read_back = cluster_cache.read(data_dir, "key1")
    assert read_back == payload


def test_write_overwrites(data_dir):
    cluster_cache.write(data_dir, "k", {"v": 1})
    cluster_cache.write(data_dir, "k", {"v": 2})
    assert cluster_cache.read(data_dir, "k") == {"v": 2}


def test_delete(data_dir):
    cluster_cache.write(data_dir, "k", {"v": 1})
    assert cluster_cache.delete(data_dir, "k") is True
    assert cluster_cache.read(data_dir, "k") is None
    assert cluster_cache.delete(data_dir, "k") is False


def test_corrupted_file_treated_as_miss(data_dir):
    cluster_cache.write(data_dir, "k", {"v": 1})
    path = os.path.join(data_dir, "cluster_cache", "k.json")
    with open(path, "w") as f:
        f.write("not valid json{")
    assert cluster_cache.read(data_dir, "k") is None


def test_atomic_no_partial_file(data_dir):
    """Atomic write means no .tmp leftovers visible to readers."""
    cluster_cache.write(data_dir, "k", {"v": 1})
    files = os.listdir(os.path.join(data_dir, "cluster_cache"))
    assert "k.json" in files
    assert not any(f.endswith(".tmp") for f in files)


def test_unicode_payload_roundtrip(data_dir):
    payload = {"prompt_it": "Andiamo al ristorante. È fantastico!"}
    cluster_cache.write(data_dir, "u", payload)
    read_back = cluster_cache.read(data_dir, "u")
    assert read_back["prompt_it"] == "Andiamo al ristorante. È fantastico!"
