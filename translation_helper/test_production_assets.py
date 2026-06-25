"""Tests for production_assets.py — lazy asset generation."""

import cost_ledger
import production_assets
import production_content_generator
import pytest
import vocab_store


@pytest.fixture
def data_dir(tmp_path):
    d = tmp_path / "data"
    d.mkdir()
    return str(d)


@pytest.fixture
def srs_path(tmp_path):
    return str(tmp_path / "srs_vocab.json")


@pytest.fixture
def ledger(data_dir):
    return cost_ledger.CostLedger(data_dir)


def _variations():
    return [
        {
            "type": "variation",
            "prompt_en": "Say that you are speaking with the doctor tomorrow.",
            "target_it": "Parlo con il medico domani.",
            "tense": "presente",
            "person": "1st_person_singular",
        },
        {
            "type": "variation",
            "prompt_en": "Say that she spoke with the doctor yesterday.",
            "target_it": "Ha parlato con il medico ieri.",
            "tense": "passato prossimo",
            "person": "3rd_person_singular",
        },
        {
            "type": "variation",
            "prompt_en": "Say that you would speak politely with the doctor.",
            "target_it": "Parlerei con il medico.",
            "tense": "condizionale presente",
            "person": "1st_person_singular",
        },
    ]


@pytest.fixture(autouse=True)
def fake_content_generator(monkeypatch):
    def _fake_assets(_entry, _settings=None):
        return {
            "anchor_sentence_it": "Parlo con il medico domani.",
            "anchor_sentence_en": "I am speaking with the doctor tomorrow.",
            "variations": _variations(),
            "b1_category": "health",
            "scenario_tags": ["appointment"],
            "difficulty": "medium",
            "priority_score": 0.5,
        }

    monkeypatch.setattr(
        production_content_generator,
        "generate_production_assets",
        _fake_assets,
    )


def _seed(srs_path, key="parlare"):
    return vocab_store.upsert_word(srs_path, key, {"translation": "to speak"})


def test_generate_creates_assets(srs_path, ledger):
    _seed(srs_path)
    result = production_assets.generate_if_missing(srs_path, "parlare", ledger)
    assert result["status"] == "complete"
    assert result["assets"]["anchor_sentence_it"]
    assert result["entry"]["generation_status"] == "complete"


def test_generate_sets_priority_score(srs_path, ledger):
    _seed(srs_path)
    result = production_assets.generate_if_missing(srs_path, "parlare", ledger)
    assert result["entry"]["priority_score"] == 0.5


def test_generate_already_complete_is_noop(srs_path, ledger):
    _seed(srs_path)
    production_assets.generate_if_missing(srs_path, "parlare", ledger)
    result = production_assets.generate_if_missing(srs_path, "parlare", ledger)
    assert result["status"] == "already_complete"


def test_generate_repairs_complete_but_incomplete_assets(srs_path, ledger, monkeypatch):
    calls = {"count": 0}

    def _fresh_assets(_entry, _settings=None):
        calls["count"] += 1
        return {
            "anchor_sentence_it": "Ho abbastanza tempo per studiare.",
            "anchor_sentence_en": "I have enough time to study.",
            "variations": _variations(),
        }

    monkeypatch.setattr(
        production_content_generator,
        "generate_production_assets",
        _fresh_assets,
    )
    _seed(srs_path, "abbastanza")
    store = vocab_store._read_srs_file(srs_path)
    store["abbastanza"]["generation_status"] = "complete"
    store["abbastanza"]["production_assets"] = {"variations": []}
    vocab_store._write_srs_file(srs_path, store)

    result = production_assets.generate_if_missing(srs_path, "abbastanza", ledger)

    assert result["status"] == "complete"
    assert calls["count"] == 1
    assert production_assets.assets_are_ready(result["assets"])


def test_generate_repairs_stale_schema_assets(srs_path, ledger, monkeypatch):
    calls = {"count": 0}

    def _fresh_assets(_entry, _settings=None):
        calls["count"] += 1
        return {
            "anchor_sentence_it": "Parlo con il medico domani.",
            "anchor_sentence_en": "I am speaking with the doctor tomorrow.",
            "variations": _variations(),
        }

    monkeypatch.setattr(
        production_content_generator,
        "generate_production_assets",
        _fresh_assets,
    )
    _seed(srs_path, "parlare")
    store = vocab_store._read_srs_file(srs_path)
    store["parlare"]["generation_status"] = "complete"
    store["parlare"]["production_assets"] = {
        "schema_version": "old",
        "anchor_sentence_it": "Parlo con il medico domani.",
        "anchor_sentence_en": "I am speaking with the doctor tomorrow.",
        "variations": _variations(),
    }
    vocab_store._write_srs_file(srs_path, store)

    result = production_assets.generate_if_missing(srs_path, "parlare", ledger)

    assert result["status"] == "complete"
    assert calls["count"] == 1
    assert result["assets"]["schema_version"] == (
        production_content_generator.PRODUCTION_CONTENT_SCHEMA_VERSION
    )


def test_generate_not_found(srs_path, ledger):
    result = production_assets.generate_if_missing(srs_path, "nonexistent", ledger)
    assert result["status"] == "not_found"


def test_generate_budget_exceeded(srs_path, ledger):
    _seed(srs_path)
    ledger.daily_cap_usd = 0.0
    result = production_assets.generate_if_missing(srs_path, "parlare", ledger)
    assert result["status"] == "budget_exceeded"


def test_production_priority_renamed_to_priority_score(srs_path, ledger):
    _seed(srs_path)
    result = production_assets.generate_if_missing(srs_path, "parlare", ledger)
    assets = result["assets"]
    assert "production_priority" not in assets
    assert result["entry"]["priority_score"] is not None


# ─── analytics_metrics gate-A wiring (A.14) ───


def test_metrics_incremented_on_success(srs_path, ledger):
    import analytics_metrics

    collector = analytics_metrics.get_collector()
    collector.reset()
    _seed(srs_path)
    production_assets.generate_if_missing(srs_path, "parlare", ledger)
    assert collector.get("lazy_generation_total") == 1
    assert collector.get("lazy_generation_success") == 1


def test_metrics_total_without_success_on_failure(srs_path, ledger, monkeypatch):
    import analytics_metrics

    collector = analytics_metrics.get_collector()
    collector.reset()
    _seed(srs_path)
    monkeypatch.setattr(
        production_content_generator,
        "generate_production_assets",
        lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("boom")),
    )
    result = production_assets.generate_if_missing(srs_path, "parlare", ledger)
    assert result["status"] == "failed"
    assert collector.get("lazy_generation_total") == 1
    assert collector.get("lazy_generation_success") == 0


def test_metrics_not_incremented_on_already_complete(srs_path, ledger):
    import analytics_metrics

    collector = analytics_metrics.get_collector()
    _seed(srs_path)
    production_assets.generate_if_missing(srs_path, "parlare", ledger)
    collector.reset()
    production_assets.generate_if_missing(srs_path, "parlare", ledger)
    assert collector.get("lazy_generation_total") == 0


def test_metrics_snapshot_has_rate(srs_path, ledger):
    import analytics_metrics

    collector = analytics_metrics.get_collector()
    collector.reset()
    _seed(srs_path)
    production_assets.generate_if_missing(srs_path, "parlare", ledger)
    snap = collector.snapshot()
    assert snap["rates"]["lazy_generation_success_rate"] == 1.0
