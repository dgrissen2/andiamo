"""Tests for cluster_endpoint.py (E.3)."""

import cluster_cache
import cluster_endpoint
import cluster_precompute
import production_content_generator
import pytest


@pytest.fixture
def data_dir(tmp_path):
    return str(tmp_path)


def _request(**overrides):
    base = {
        "user_id": "u1",
        "target_words": ["andare", "venire"],
        "cluster_type": "production",
    }
    base.update(overrides)
    return base


def test_validate_request_valid():
    assert cluster_endpoint.validate_request(_request()) == []


def test_validate_request_missing_user_id():
    body = _request()
    del body["user_id"]
    errors = cluster_endpoint.validate_request(body)
    assert any("user_id" in e for e in errors)


def test_validate_request_empty_target_words():
    errors = cluster_endpoint.validate_request(_request(target_words=[]))
    assert any("target_words" in e for e in errors)


def test_validate_request_non_string_target_words():
    errors = cluster_endpoint.validate_request(_request(target_words=["x", 5]))
    assert any("target_words" in e for e in errors)


def test_validate_request_bounds_target_words():
    errors = cluster_endpoint.validate_request(
        _request(target_words=[f"word{i}" for i in range(4)])
    )
    assert any("at most" in e for e in errors)

    errors = cluster_endpoint.validate_request(_request(target_words=["a" * 81]))
    assert any("chars" in e for e in errors)


def test_validate_request_invalid_cluster_type():
    errors = cluster_endpoint.validate_request(_request(cluster_type="bogus"))
    assert any("cluster_type" in e for e in errors)


def test_validate_request_rejects_non_dict_extra():
    errors = cluster_endpoint.validate_request(_request(extra=["not", "a", "dict"]))
    assert any("extra" in e for e in errors)
    errors = cluster_endpoint.validate_request(_request(extra="string"))
    assert any("extra" in e for e in errors)


def test_validate_request_accepts_none_extra():
    assert cluster_endpoint.validate_request(_request(extra=None)) == []
    body = _request()
    assert "extra" not in body
    assert cluster_endpoint.validate_request(body) == []


def test_cache_miss_enqueues_job_and_returns_202(data_dir):
    r = cluster_endpoint.process_cluster(_request(), data_dir=data_dir)
    assert r["status_code"] == 202
    assert r["body"]["status"] == "pending"
    assert r["body"]["cluster"] is None
    assert cluster_precompute.queue_depth(data_dir) == 1


def test_cache_hit_returns_200_without_enqueue(data_dir):
    r1 = cluster_endpoint.process_cluster(_request(), data_dir=data_dir)
    cache_key = r1["body"]["cache_key"]

    cluster_cache.write(
        data_dir,
        cache_key,
        {
            "schema_version": production_content_generator.PRODUCTION_CONTENT_SCHEMA_VERSION,
            "cluster_type": "production",
            "target_words": ["andare", "venire"],
            "prompts": [
                {
                    "prompt_en": "Say that you are going downtown.",
                    "target_it": "Vado in centro.",
                }
            ]
        },
    )

    initial_depth = cluster_precompute.queue_depth(data_dir)
    r2 = cluster_endpoint.process_cluster(_request(), data_dir=data_dir)
    assert r2["status_code"] == 200
    assert r2["body"]["status"] == "ready"
    assert r2["body"]["cluster"]["prompts"][0]["target_it"] == "Vado in centro."
    assert cluster_precompute.queue_depth(data_dir) == initial_depth


def test_invalid_cache_is_deleted_and_requeued(data_dir):
    r1 = cluster_endpoint.process_cluster(_request(), data_dir=data_dir)
    cache_key = r1["body"]["cache_key"]
    cluster_cache.write(data_dir, cache_key, {"prompts": [{"prompt_en": "hi"}]})

    initial_depth = cluster_precompute.queue_depth(data_dir)
    r2 = cluster_endpoint.process_cluster(_request(), data_dir=data_dir)

    assert r2["status_code"] == 202
    assert r2["body"]["status"] == "pending"
    assert cluster_cache.read(data_dir, cache_key) is None
    assert cluster_precompute.queue_depth(data_dir) == initial_depth


def test_cache_key_consistent_across_word_order(data_dir):
    r1 = cluster_endpoint.process_cluster(
        _request(target_words=["a", "b"]), data_dir=data_dir
    )
    r2 = cluster_endpoint.process_cluster(
        _request(target_words=["b", "a"]), data_dir=data_dir
    )
    assert r1["body"]["cache_key"] == r2["body"]["cache_key"]


def test_async_consume_after_miss(data_dir):
    """Miss → enqueue → consume_one writes to cache → second call hits."""
    r1 = cluster_endpoint.process_cluster(_request(), data_dir=data_dir)
    assert r1["status_code"] == 202

    def _gen(payload):
        return {
            "schema_version": production_content_generator.PRODUCTION_CONTENT_SCHEMA_VERSION,
            "cluster_type": payload["cluster_type"],
            "target_words": payload["target_words"],
            "prompts": [
                {
                    "prompt_en": "Say that you are going downtown.",
                    "target_it": "Vado in centro.",
                }
            ]
        }

    consume_result = cluster_precompute.consume_one(data_dir, _gen)
    assert consume_result["status"] == "ok"

    r2 = cluster_endpoint.process_cluster(_request(), data_dir=data_dir)
    assert r2["status_code"] == 200
    assert r2["body"]["cluster"]["prompts"][0]["prompt_en"].startswith("Say")


def test_sync_generator_returns_ready_without_enqueue(data_dir):
    def _gen(payload):
        return {
            "schema_version": production_content_generator.PRODUCTION_CONTENT_SCHEMA_VERSION,
            "cluster_type": payload["cluster_type"],
            "target_words": payload["target_words"],
            "prompts": [
                {
                    "type": "scenario_production",
                    "scenario": "At the comune office",
                    "prompt_en": "Say that you need to renew your document.",
                    "target_it": "Devo rinnovare il documento.",
                }
            ],
        }

    result = cluster_endpoint.process_cluster(
        _request(cluster_type="scenario"),
        data_dir=data_dir,
        generator=_gen,
    )

    assert result["status_code"] == 200
    assert result["body"]["status"] == "ready"
    assert result["body"]["cluster"]["prompts"][0]["target_it"]
    assert cluster_precompute.queue_depth(data_dir) == 0


def test_sync_generator_invalid_payload_requeues(data_dir):
    result = cluster_endpoint.process_cluster(
        _request(cluster_type="scenario"),
        data_dir=data_dir,
        generator=lambda payload: {
            "prompts": [{"prompt_en": "Missing answer and scenario"}]
        },
    )

    assert result["status_code"] == 202
    assert result["body"]["status"] == "pending"
    assert cluster_precompute.queue_depth(data_dir) == 1


def test_sync_generator_budget_exceeded_returns_402(data_dir):
    result = cluster_endpoint.process_cluster(
        _request(cluster_type="scenario"),
        data_dir=data_dir,
        generator=lambda payload: {"prompts": []},
        cost_check=lambda: False,
    )

    assert result["status_code"] == 402
    assert result["body"]["status"] == "budget_exceeded"
    assert cluster_precompute.queue_depth(data_dir) == 0
