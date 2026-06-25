"""Tests for users_store.py (F.1)."""

import multiprocessing
import os

import pytest
import users_store

CID_A = "a" * 64
CID_B = "b" * 64
CID_C = "c" * 64


@pytest.fixture
def data_dir(tmp_path):
    return str(tmp_path)


def test_read_clusters_seen_empty_when_no_file(data_dir):
    assert users_store.read_clusters_seen(data_dir, "u1") == []


def test_add_cluster_seen_creates_file(data_dir):
    result = users_store.add_cluster_seen(data_dir, "u1", CID_A)
    assert result == [CID_A]
    assert users_store.read_clusters_seen(data_dir, "u1") == [CID_A]


def test_add_cluster_seen_is_idempotent(data_dir):
    users_store.add_cluster_seen(data_dir, "u1", CID_A)
    users_store.add_cluster_seen(data_dir, "u1", CID_A)
    assert users_store.read_clusters_seen(data_dir, "u1") == [CID_A]


def test_add_multiple_clusters(data_dir):
    users_store.add_cluster_seen(data_dir, "u1", CID_A)
    users_store.add_cluster_seen(data_dir, "u1", CID_B)
    users_store.add_cluster_seen(data_dir, "u1", CID_C)
    assert users_store.read_clusters_seen(data_dir, "u1") == [CID_A, CID_B, CID_C]


def test_user_isolation(data_dir):
    users_store.add_cluster_seen(data_dir, "u1", CID_A)
    users_store.add_cluster_seen(data_dir, "u2", CID_B)
    assert users_store.read_clusters_seen(data_dir, "u1") == [CID_A]
    assert users_store.read_clusters_seen(data_dir, "u2") == [CID_B]


def test_invalid_user_id_rejected(data_dir):
    for bad in ["", "user with spaces", "../../etc/passwd", "x/y", "x\x00y"]:
        with pytest.raises(ValueError):
            users_store.add_cluster_seen(data_dir, bad, CID_C)
        with pytest.raises(ValueError):
            users_store.read_clusters_seen(data_dir, bad)


def test_invalid_cluster_id_rejected(data_dir):
    for bad in ["", "abc", "g" * 64, "A" * 64, "a" * 65, None]:
        with pytest.raises(ValueError):
            users_store.add_cluster_seen(data_dir, "u1", bad)  # type: ignore[arg-type]


def test_corrupted_user_file_treated_as_empty(data_dir):
    users_store.add_cluster_seen(data_dir, "u1", CID_A)
    path = os.path.join(data_dir, "users", "u1.json")
    with open(path, "w") as f:
        f.write("not valid json{")
    # Now adds should still work — corrupted file is ignored.
    result = users_store.add_cluster_seen(data_dir, "u1", CID_B)
    assert CID_B in result


def _worker(data_dir, user_id, cluster_id, idx, results):
    users_store.add_cluster_seen(data_dir, user_id, cluster_id)
    results[idx] = users_store.read_clusters_seen(data_dir, user_id)


def test_concurrent_append_no_loss(data_dir):
    """8 workers each append a distinct cluster_id — all 8 must persist."""
    manager = multiprocessing.Manager()
    results = manager.dict()
    procs = []
    cluster_ids = [f"{i:064x}" for i in range(8)]
    for i, cid in enumerate(cluster_ids):
        p = multiprocessing.Process(
            target=_worker, args=(data_dir, "shared_user", cid, i, results)
        )
        procs.append(p)
        p.start()
    for p in procs:
        p.join(timeout=10)

    final = users_store.read_clusters_seen(data_dir, "shared_user")
    assert sorted(final) == sorted(cluster_ids)


def test_read_user_returns_full_dict(data_dir):
    users_store.add_cluster_seen(data_dir, "u1", CID_A)
    user = users_store.read_user(data_dir, "u1")
    assert user["clusters_seen"] == [CID_A]


def test_clusters_seen_limit_rejected(data_dir, monkeypatch):
    monkeypatch.setattr(users_store, "MAX_CLUSTERS_SEEN", 1)
    users_store.add_cluster_seen(data_dir, "u1", CID_A)
    with pytest.raises(ValueError, match="limit"):
        users_store.add_cluster_seen(data_dir, "u1", CID_B)
