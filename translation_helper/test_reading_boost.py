"""Tests for reading_boost.py (F.2)."""

import cluster_cache
import cluster_precompute
import production_content_generator
import pytest
import reading_boost


@pytest.fixture
def data_dir(tmp_path):
    return str(tmp_path)


def _request(**overrides):
    base = {
        "user_id": "u1",
        "target_words": ["andare", "venire"],
        "level": "B1",
        "category": "travel",
        "active_tenses": ["presente"],
    }
    base.update(overrides)
    return base


def test_validate_valid():
    assert reading_boost.validate_request(_request()) == []


def test_validate_missing_user_id():
    body = _request()
    del body["user_id"]
    errors = reading_boost.validate_request(body)
    assert any("user_id" in e for e in errors)


def test_validate_invalid_level():
    errors = reading_boost.validate_request(_request(level="Z9"))
    assert any("level" in e for e in errors)


def test_validate_missing_category():
    errors = reading_boost.validate_request(_request(category=""))
    assert any("category" in e for e in errors)
    errors = reading_boost.validate_request(_request(category="a" * 81))
    assert any("category" in e for e in errors)


def test_validate_invalid_target_words():
    errors = reading_boost.validate_request(_request(target_words=[]))
    assert any("target_words" in e for e in errors)
    errors = reading_boost.validate_request(_request(target_words=["x", 5]))
    assert any("target_words" in e for e in errors)
    errors = reading_boost.validate_request(
        _request(target_words=[f"word{i}" for i in range(9)])
    )
    assert any("at most" in e for e in errors)
    errors = reading_boost.validate_request(_request(target_words=["a" * 81]))
    assert any("chars" in e for e in errors)


def test_validate_invalid_active_tenses():
    errors = reading_boost.validate_request(_request(active_tenses="presente"))
    assert any("active_tenses" in e for e in errors)
    errors = reading_boost.validate_request(_request(active_tenses=["presente", 1]))
    assert any("active_tenses" in e for e in errors)


def test_cluster_id_is_deterministic():
    a = reading_boost.compute_scenario_cluster_id(["x", "y"], "B1", "travel", ["p"])
    b = reading_boost.compute_scenario_cluster_id(["y", "x"], "B1", "travel", ["p"])
    assert a == b


def test_cluster_id_varies_by_category():
    a = reading_boost.compute_scenario_cluster_id(["x"], "B1", "travel", [])
    b = reading_boost.compute_scenario_cluster_id(["x"], "B1", "food", [])
    assert a != b


def test_cluster_id_varies_by_level():
    a = reading_boost.compute_scenario_cluster_id(["x"], "B1", "travel", [])
    b = reading_boost.compute_scenario_cluster_id(["x"], "A2", "travel", [])
    assert a != b


def test_cluster_id_varies_by_tenses():
    a = reading_boost.compute_scenario_cluster_id(["x"], "B1", "t", ["presente"])
    b = reading_boost.compute_scenario_cluster_id(["x"], "B1", "t", ["passato"])
    assert a != b


def test_cluster_id_tenses_order_independent():
    a = reading_boost.compute_scenario_cluster_id(
        ["x"], "B1", "t", ["presente", "passato"]
    )
    b = reading_boost.compute_scenario_cluster_id(
        ["x"], "B1", "t", ["passato", "presente"]
    )
    assert a == b


def test_cache_miss_enqueues_and_returns_202(data_dir):
    r = reading_boost.process_reading_boost(_request(), data_dir=data_dir)
    assert r["status_code"] == 202
    assert r["body"]["status"] == "pending"
    assert r["body"]["reading_boost"] is None
    assert cluster_precompute.queue_depth(data_dir) == 1


def test_cache_hit_returns_200(data_dir):
    r1 = reading_boost.process_reading_boost(_request(), data_dir=data_dir)
    cluster_id = r1["body"]["scenario_cluster_id"]
    cluster_cache.write(
        data_dir,
        cluster_id,
        {
            "schema_version": production_content_generator.PRODUCTION_CONTENT_SCHEMA_VERSION,
            "cluster_type": "reading_boost",
            "target_words": ["andare", "venire"],
            "reading": "Una storia di viaggio.",
            "gloss": [{"it": "andare", "en": "to go"}],
            "comprehension": [
                {"q": "Dove va?", "choices": ["Stazione", "Casa"], "answer_index": 0}
            ],
            "production_followup": {
                "prompt_en": "Say that you are going to the station.",
                "target_it": "Vado alla stazione.",
            },
        },
    )
    r2 = reading_boost.process_reading_boost(_request(), data_dir=data_dir)
    assert r2["status_code"] == 200
    assert r2["body"]["status"] == "ready"
    assert "Una storia" in r2["body"]["reading_boost"]["reading"]


def test_invalid_cache_is_deleted_and_requeued(data_dir):
    r1 = reading_boost.process_reading_boost(_request(), data_dir=data_dir)
    cluster_id = r1["body"]["scenario_cluster_id"]
    cluster_cache.write(data_dir, cluster_id, {"reading": "Manca tutto il resto."})

    initial_depth = cluster_precompute.queue_depth(data_dir)
    r2 = reading_boost.process_reading_boost(_request(), data_dir=data_dir)

    assert r2["status_code"] == 202
    assert cluster_cache.read(data_dir, cluster_id) is None
    assert cluster_precompute.queue_depth(data_dir) == initial_depth


def test_sync_generator_returns_ready(data_dir):
    def _gen(payload):
        return {
            "schema_version": production_content_generator.PRODUCTION_CONTENT_SCHEMA_VERSION,
            "cluster_type": "reading_boost",
            "target_words": payload["target_words"],
            "reading": "Domani vado in stazione e compro un biglietto.",
            "gloss": [{"it": "andare", "en": "to go"}],
            "comprehension": [
                {"q": "Dove va?", "choices": ["Stazione", "Farmacia"], "answer_index": 0}
            ],
            "production_followup": {
                "prompt_en": "Say that you are going to the station tomorrow.",
                "target_it": "Domani vado in stazione.",
            },
        }

    result = reading_boost.process_reading_boost(
        _request(),
        data_dir=data_dir,
        generator=_gen,
    )

    assert result["status_code"] == 200
    assert result["body"]["status"] == "ready"
    assert result["body"]["reading_boost"]["production_followup"]["target_it"]


def test_sync_generator_invalid_payload_requeues(data_dir):
    result = reading_boost.process_reading_boost(
        _request(),
        data_dir=data_dir,
        generator=lambda payload: {"reading": "Solo una storia."},
    )

    assert result["status_code"] == 202
    assert result["body"]["status"] == "pending"
    assert cluster_precompute.queue_depth(data_dir) == 1


def test_sync_generator_budget_exceeded_returns_402(data_dir):
    result = reading_boost.process_reading_boost(
        _request(),
        data_dir=data_dir,
        generator=lambda payload: {},
        cost_check=lambda: False,
    )

    assert result["status_code"] == 402
    assert result["body"]["status"] == "budget_exceeded"
