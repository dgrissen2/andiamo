"""Tests for production_due.py — GET /due + GET /card logic."""

import cost_ledger
import production_content_generator
import production_due
import srs
import vocab_store


def _srs_path(tmp_path):
    d = tmp_path / "data"
    d.mkdir(exist_ok=True)
    return str(d / "srs_vocab.json")


def _make_entry(key, **overrides):
    entry = srs.create_srs_entry(
        key, key, {"translation": f"meaning of {key}"}, "2026-04-01T00:00:00+00:00"
    )
    for k, v in overrides.items():
        if k == "production_srs" and isinstance(v, dict):
            entry["production_srs"].update(v)
        else:
            entry[k] = v
    return entry


NOW = "2026-04-27T10:00:00+00:00"


def _variations():
    return [
        {
            "type": "variation",
            "prompt_en": "Say that you speak Italian every day.",
            "target_it": "Parlo italiano ogni giorno.",
            "tense": "presente",
            "person": "1st_person_singular",
        },
        {
            "type": "variation",
            "prompt_en": "Say that she spoke Italian yesterday.",
            "target_it": "Ha parlato italiano ieri.",
            "tense": "passato prossimo",
            "person": "3rd_person_singular",
        },
        {
            "type": "variation",
            "prompt_en": "Say that you would speak Italian at work.",
            "target_it": "Parlerei italiano al lavoro.",
            "tense": "condizionale presente",
            "person": "1st_person_singular",
        },
    ]


# ─── get_due_words ───


def test_due_empty_store(tmp_path):
    path = _srs_path(tmp_path)
    vocab_store._write_srs_file(path, {})
    result = production_due.get_due_words(path, now_iso=NOW)
    assert result["due"] == []
    assert result["counts"] == {"new": 0, "review": 0, "again": 0}


def test_due_ineligible_word_excluded(tmp_path):
    path = _srs_path(tmp_path)
    entry = _make_entry("menubrio")
    vocab_store._write_srs_file(path, {"menubrio": entry})
    result = production_due.get_due_words(path, now_iso=NOW)
    assert result["due"] == []


def test_due_new_eligible_word(tmp_path):
    path = _srs_path(tmp_path)
    entry = _make_entry("parlare", priority="B1_CORE")
    vocab_store._write_srs_file(path, {"parlare": entry})
    result = production_due.get_due_words(path, now_iso=NOW)
    assert len(result["due"]) == 1
    assert result["due"][0]["key"] == "parlare"
    assert result["due"][0]["production_status"] == "new"
    assert result["counts"]["new"] == 1


def test_due_uses_b1_category_as_cluster_fallback(tmp_path):
    path = _srs_path(tmp_path)
    entry = _make_entry("abbastanza", priority="B1_CORE", b1_category="making_plans")
    vocab_store._write_srs_file(path, {"abbastanza": entry})
    result = production_due.get_due_words(path, now_iso=NOW)
    assert result["due"][0]["cluster_id"] == "making_plans"


def test_due_weak_word_included(tmp_path):
    path = _srs_path(tmp_path)
    entry = _make_entry(
        "parlare",
        priority="B1_CORE",
        production_srs={"status": "weak"},
    )
    vocab_store._write_srs_file(path, {"parlare": entry})
    result = production_due.get_due_words(path, now_iso=NOW)
    assert len(result["due"]) == 1
    assert result["counts"]["again"] == 1


def test_due_scheduled_review(tmp_path):
    path = _srs_path(tmp_path)
    entry = _make_entry(
        "parlare",
        priority="B1_CORE",
        production_srs={
            "status": "good",
            "next_due_at": "2026-04-26T10:00:00+00:00",
        },
    )
    vocab_store._write_srs_file(path, {"parlare": entry})
    result = production_due.get_due_words(path, now_iso=NOW)
    assert len(result["due"]) == 1
    assert result["counts"]["review"] == 1


def test_due_not_yet_scheduled(tmp_path):
    path = _srs_path(tmp_path)
    entry = _make_entry(
        "parlare",
        priority="B1_CORE",
        production_srs={
            "status": "good",
            "next_due_at": "2026-04-30T10:00:00+00:00",
        },
    )
    vocab_store._write_srs_file(path, {"parlare": entry})
    result = production_due.get_due_words(path, now_iso=NOW)
    assert result["due"] == []


def test_due_mastered_excluded(tmp_path):
    path = _srs_path(tmp_path)
    entry = _make_entry(
        "parlare",
        priority="B1_CORE",
        production_srs={"status": "mastered"},
    )
    vocab_store._write_srs_file(path, {"parlare": entry})
    result = production_due.get_due_words(path, now_iso=NOW)
    assert result["due"] == []


def test_due_sort_order(tmp_path):
    path = _srs_path(tmp_path)
    store = {
        "parlare": _make_entry(
            "parlare",
            priority="B1_CORE",
            production_srs={"status": "new"},
        ),
        "mangiare": _make_entry(
            "mangiare",
            priority="B1_CORE",
            production_srs={"status": "weak"},
        ),
    }
    vocab_store._write_srs_file(path, store)
    result = production_due.get_due_words(path, now_iso=NOW)
    assert result["due"][0]["key"] == "mangiare"
    assert result["due"][1]["key"] == "parlare"


def test_due_filters_by_b1_priority(tmp_path):
    path = _srs_path(tmp_path)
    store = {
        "parlare": _make_entry("parlare", priority="B1_CORE", b1_category="daily_routine"),
        "assaggiare": _make_entry(
            "assaggiare",
            priority="B1_PLUS",
            b1_category="food_and_restaurants",
            lookup_count=2,
        ),
    }
    vocab_store._write_srs_file(path, store)

    core = production_due.get_due_words(path, now_iso=NOW, b1_priorities=["B1_CORE"])
    plus = production_due.get_due_words(path, now_iso=NOW, b1_priorities=["B1_PLUS"])

    assert [word["key"] for word in core["due"]] == ["parlare"]
    assert [word["key"] for word in plus["due"]] == ["assaggiare"]


def test_due_item_uses_b1_metadata_priority_fallback(tmp_path):
    path = _srs_path(tmp_path)
    entry = _make_entry(
        "parlare",
        b1_category="daily_routine",
        b1_metadata={"priority": "B1_CORE"},
    )
    entry["priority"] = None
    vocab_store._write_srs_file(path, {"parlare": entry})

    result = production_due.get_due_words(path, now_iso=NOW, b1_priorities=["B1_CORE"])

    assert result["due"][0]["priority"] == "B1_CORE"


# ─── get_card ───


def _make_ledger(tmp_path):
    d = tmp_path / "data"
    d.mkdir(exist_ok=True)
    return cost_ledger.CostLedger(str(d))


def test_card_not_found(tmp_path):
    path = _srs_path(tmp_path)
    vocab_store._write_srs_file(path, {})
    lock = str(tmp_path / "data" / ".lock")
    ledger = _make_ledger(tmp_path)
    result = production_due.get_card(path, "nope", lock, ledger)
    assert result["status_code"] == 404


def test_card_complete(tmp_path):
    path = _srs_path(tmp_path)
    entry = _make_entry("parlare", generation_status="complete")
    entry["production_assets"] = {
        "schema_version": production_content_generator.PRODUCTION_CONTENT_SCHEMA_VERSION,
        "anchor_sentence_it": "Parlo italiano",
        "anchor_sentence_en": "I speak Italian",
        "variations": _variations(),
    }
    vocab_store._write_srs_file(path, {"parlare": entry})
    lock = str(tmp_path / "data" / ".lock")
    ledger = _make_ledger(tmp_path)
    result = production_due.get_card(path, "parlare", lock, ledger)
    assert result["status_code"] == 200
    assert result["body"]["key"] == "parlare"
    assert result["body"]["generation_status"] == "complete"
    assert result["body"]["anchor_sentence"] == "Parlo italiano"
    assert result["body"]["anchor_sentence_en"] == "I speak Italian"
    assert len(result["body"]["production_prompts"]) == 3


def test_card_triggers_lazy_gen(tmp_path, monkeypatch):
    captured = {}

    def _fake_assets(_entry, settings=None):
        captured["settings"] = settings
        return {
            "anchor_sentence_it": "Parlo italiano ogni giorno.",
            "anchor_sentence_en": "I speak Italian every day.",
            "variations": _variations(),
        }

    monkeypatch.setattr(
        production_content_generator,
        "generate_production_assets",
        _fake_assets,
    )
    path = _srs_path(tmp_path)
    entry = _make_entry("parlare", generation_status="missing", priority="B1_CORE")
    vocab_store._write_srs_file(path, {"parlare": entry})
    lock = str(tmp_path / "data" / ".lock")
    ledger = _make_ledger(tmp_path)
    result = production_due.get_card(
        path,
        "parlare",
        lock,
        ledger,
        settings={"active_tenses": ["passato prossimo"]},
    )
    assert result["status_code"] in (200, 202)
    assert captured["settings"] == {"active_tenses": ["passato prossimo"]}


def test_card_regenerates_complete_but_incomplete_assets(tmp_path, monkeypatch):
    monkeypatch.setattr(
        production_content_generator,
        "generate_production_assets",
        lambda _entry, _settings=None: {
            "anchor_sentence_it": "Ho abbastanza tempo per studiare.",
            "anchor_sentence_en": "I have enough time to study.",
            "variations": _variations(),
        },
    )
    path = _srs_path(tmp_path)
    entry = _make_entry("abbastanza", generation_status="complete", priority="B1_CORE")
    entry["production_assets"] = {"variations": []}
    vocab_store._write_srs_file(path, {"abbastanza": entry})
    lock = str(tmp_path / "data" / ".lock")
    ledger = _make_ledger(tmp_path)

    result = production_due.get_card(path, "abbastanza", lock, ledger)

    assert result["status_code"] == 200
    assert result["body"]["ready"] is True
    assert result["body"]["anchor_sentence"] == "Ho abbastanza tempo per studiare."


def test_pending_card_without_ready_assets_returns_202(tmp_path):
    path = _srs_path(tmp_path)
    entry = _make_entry("abbastanza", generation_status="pending", priority="B1_CORE")
    entry["production_assets"] = {}
    vocab_store._write_srs_file(path, {"abbastanza": entry})
    lock = str(tmp_path / "data" / ".lock")
    ledger = _make_ledger(tmp_path)

    result = production_due.get_card(path, "abbastanza", lock, ledger)

    assert result["status_code"] == 202
    assert result["body"]["ready"] is False
    assert result["body"]["anchor_sentence"] is None


def test_stale_pending_card_regenerates(tmp_path, monkeypatch):
    monkeypatch.setattr(
        production_content_generator,
        "generate_production_assets",
        lambda _entry, _settings=None: {
            "anchor_sentence_it": "Ho abbastanza tempo per studiare.",
            "anchor_sentence_en": "I have enough time to study.",
            "variations": _variations(),
        },
    )
    path = _srs_path(tmp_path)
    entry = _make_entry(
        "abbastanza",
        generation_status="pending",
        generation_requested_at="2026-04-01T00:00:00+00:00",
        priority="B1_CORE",
    )
    entry["production_assets"] = {}
    vocab_store._write_srs_file(path, {"abbastanza": entry})
    lock = str(tmp_path / "data" / ".lock")
    ledger = _make_ledger(tmp_path)

    result = production_due.get_card(path, "abbastanza", lock, ledger)

    assert result["status_code"] == 200
    assert result["body"]["ready"] is True
