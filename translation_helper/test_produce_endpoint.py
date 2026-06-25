"""Integration tests for generate_produce_conjugation — verbecc redesign.

The LLM returns ONE tense-neutral frame per verb (mocked here); verbecc (real,
installed) computes every (tense, person) cell. No network.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import server


def _install_srs(monkeypatch, tmp_path, entries):
    srs_path = tmp_path / "srs_vocab.json"
    srs_path.write_text(json.dumps(entries), encoding="utf-8")
    monkeypatch.setattr(server, "SRS_VOCAB_FILE", str(srs_path))
    monkeypatch.setattr(server, "MISTAKES_FILE", str(tmp_path / "mistakes.jsonl"))


def _mock_frame(monkeypatch, *, frame_it="{SUBJ} {VERB} con il medico di famiglia", gov_prep=None):
    """ONE batched call -> {"frames":[...]}, a frame per requested verb. verbecc fills cells."""

    class FakeCompletions:
        def create(self, **kwargs):
            payload = json.loads(kwargs["messages"][1]["content"])
            frames = [
                {
                    "verb": v["verb"],
                    "frame_it": frame_it,
                    "frame_en": "to speak with the family doctor",
                    "en": {"base": "speak", "third": "speaks", "pastpart": "spoken",
                           "rest": "with the family doctor"},
                    "governed_prep": gov_prep,
                    "scenario": "health",
                }
                for v in payload.get("verbs", [])
            ]
            body = json.dumps({"frames": frames})
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=body))]
            )

    monkeypatch.setattr(
        server,
        "_get_groq_client",
        lambda: SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions())),
    )


def _verb_entry(key="parlare"):
    return {
        "canonical_key": key,
        "priority": "B1_CORE",
        "b1_category": "communication",
        "translation": f"to {key}",
        "verb_analysis": {"is_verb": True, "infinitive": key},
    }


def test_one_batched_llm_call_for_all_verbs(monkeypatch, tmp_path):
    # Batched design => exactly ONE LLM call for ALL verbs x ALL tenses.
    _install_srs(
        monkeypatch, tmp_path,
        {"parlare": _verb_entry(), "mangiare": _verb_entry("mangiare")},
    )
    calls = {"n": 0}

    class FC:
        def create(self, **kwargs):
            calls["n"] += 1
            payload = json.loads(kwargs["messages"][1]["content"])
            frames = [
                {"verb": v["verb"], "frame_it": "{SUBJ} {VERB} con il medico di famiglia",
                 "frame_en": "to speak with the family doctor", "governed_prep": None,
                 "scenario": "health"}
                for v in payload.get("verbs", [])
            ]
            body = json.dumps({"frames": frames})
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=body))])

    monkeypatch.setattr(
        server, "_get_groq_client",
        lambda: SimpleNamespace(chat=SimpleNamespace(completions=FC())),
    )
    body = server.generate_produce_conjugation(
        ["parlare", "mangiare"],
        ["presente", "passato prossimo", "imperfetto", "futuro semplice"],
        seed=1,
    )
    assert calls["n"] == 1  # ONE call for 2 verbs x 4 tenses
    assert body["llm_calls"] == 1
    assert len(body["verbs"]) == 2


def test_cards_hide_verb_and_use_verbecc(monkeypatch, tmp_path):
    _install_srs(monkeypatch, tmp_path, {"parlare": _verb_entry()})
    _mock_frame(monkeypatch)
    body = server.generate_produce_conjugation(["parlare"], ["presente", "imperfetto"], seed=2)
    cards = body["verbs"][0]["cards"]
    assert cards
    for c in cards:
        chips = [x.casefold() for x in c["scrambled"]]
        assert "parlare" not in chips  # no infinitive chip (verb hidden, typed from memory)
        assert c["expected"] and c["expected"].casefold() not in chips  # the form isn't a chip
        assert c["accepted_forms"]
        assert c["verb_form_hint"].startswith("(") and c["person"] in c["verb_form_hint"]
        assert c["produce_kind"] == "conjugation"
        assert c["infinitive"] == "parlare"


def test_compound_hides_auxiliary(monkeypatch, tmp_path):
    _install_srs(monkeypatch, tmp_path, {"parlare": _verb_entry()})
    _mock_frame(monkeypatch)
    body = server.generate_produce_conjugation(["parlare"], ["passato prossimo"], seed=3)
    c = body["verbs"][0]["cards"][0]
    assert c["auxiliary_hidden"] is True
    chips = [x.casefold() for x in c["scrambled"]]
    assert "ho" not in chips and "abbiamo" not in chips and "parlato" not in chips
    assert c["expected"].split()[0] in {"ho", "hai", "ha", "abbiamo", "avete", "hanno"}


def test_deictic_time_word_rejects_frame(monkeypatch, tmp_path):
    _install_srs(monkeypatch, tmp_path, {"alzarsi": _verb_entry("alzarsi")})
    # 'ieri' pins a tense -> not reusable -> bad_frame (frequency/time-of-day words
    # like 'mattina'/'presto' are NO LONGER banned; only deictic anchors are).
    _mock_frame(monkeypatch, frame_it="{SUBJ} {VERB} ieri con i colleghi")
    body = server.generate_produce_conjugation(["alzarsi"], ["presente"], seed=4)
    assert body["verbs"] == []
    assert any(s.get("reason_code") == "bad_frame" for s in body["skipped"])


def test_frequency_adverb_frame_is_allowed(monkeypatch, tmp_path):
    _install_srs(monkeypatch, tmp_path, {"parlare": _verb_entry()})
    _mock_frame(monkeypatch, frame_it="{SUBJ} {VERB} sempre con molta calma")  # 'sempre' OK
    body = server.generate_produce_conjugation(["parlare"], ["presente"], seed=4)
    assert body["verbs"] and body["verbs"][0]["cards"]


def test_congiuntivo_and_imperativo_unsupported(monkeypatch, tmp_path):
    _install_srs(monkeypatch, tmp_path, {"parlare": _verb_entry()})
    _mock_frame(monkeypatch)
    body = server.generate_produce_conjugation(
        ["parlare"], ["presente", "congiuntivo presente", "imperativo"], seed=4
    )
    reasons = {(s.get("tense"), s.get("reason_code")) for s in body["skipped"]}
    assert ("congiuntivo presente", "tense_unsupported_in_produce") in reasons
    assert ("imperativo", "tense_unsupported_in_produce") in reasons
    produced = {c["tense"] for c in body["verbs"][0]["cards"]}
    assert "presente" in produced
    assert "congiuntivo presente" not in produced and "imperativo" not in produced


def test_third_person_sing_rejects_wrong_gender(monkeypatch, tmp_path):
    # Server wiring: a 3rd-SINGULAR essere-compound cell renders masculine "lui", so
    # the feminine participle must NOT be accepted. 'loro' stays ambiguous (both ok).
    # Sweep seeds so a lui/lei compound cell is actually produced.
    _install_srs(monkeypatch, tmp_path, {"andare": _verb_entry("andare")})
    _mock_frame(monkeypatch, frame_it="{SUBJ} {VERB} con i nuovi colleghi")
    saw_lui = False
    for seed in range(30):
        body = server.generate_produce_conjugation(["andare"], ["passato prossimo"], seed=seed)
        for c in body["verbs"][0]["cards"]:
            exp = c["expected"]
            if c["person"] == "lui/lei" and exp.split()[0] in {"è", "sono"}:
                saw_lui = True
                assert "è andata" not in c["accepted_forms"]
            if c["person"] == "loro" and exp.split()[0] == "sono":
                assert "sono andate" in c["accepted_forms"]  # ambiguous -> both
    assert saw_lui, "no lui/lei essere-compound cell produced across the sweep"


def test_unsupported_only_request_spends_no_llm(monkeypatch, tmp_path):
    # A request with only produce-unsupported tenses must short-circuit (no LLM call).
    _install_srs(monkeypatch, tmp_path, {"parlare": _verb_entry()})
    calls = {"n": 0}

    class FC:
        def create(self, **kwargs):
            calls["n"] += 1
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content="{}"))]
            )

    monkeypatch.setattr(
        server, "_get_groq_client",
        lambda: SimpleNamespace(chat=SimpleNamespace(completions=FC())),
    )
    body = server.generate_produce_conjugation(
        ["parlare"], ["congiuntivo presente", "imperativo"], seed=1
    )
    assert calls["n"] == 0
    assert body["verbs"] == []
    assert all(s.get("reason_code") == "tense_unsupported_in_produce" for s in body["skipped"])


def test_reflexive_clean_frame_works(monkeypatch, tmp_path):
    _install_srs(monkeypatch, tmp_path, {"alzarsi": _verb_entry("alzarsi")})
    _mock_frame(monkeypatch, frame_it="{SUBJ} {VERB} con i nuovi colleghi")
    body = server.generate_produce_conjugation(
        ["alzarsi"], ["presente", "passato prossimo"], seed=5
    )
    cards = body["verbs"][0]["cards"]
    assert cards
    # the reflexive clitic is part of the (hidden) expected form, not a leftover chip
    for c in cards:
        chips = [x.casefold() for x in c["scrambled"]]
        assert "mi" not in chips and "ci" not in chips and "si" not in chips
        assert c["expected"]  # e.g. 'mi alzo' / 'ci siamo alzati'


def test_bad_frame_missing_placeholder_skips(monkeypatch, tmp_path):
    _install_srs(monkeypatch, tmp_path, {"parlare": _verb_entry()})
    _mock_frame(monkeypatch, frame_it="{SUBJ} parla con il medico")  # no {VERB}
    body = server.generate_produce_conjugation(["parlare"], ["presente"], seed=6)
    assert body["verbs"] == []
    assert any(s.get("reason_code") == "bad_frame" for s in body["skipped"])


def test_leaked_answer_never_survives_as_a_chip(monkeypatch, tmp_path):
    # Frame leaks 'parla'. Whenever the (presente, lui/lei) cell is sampled the leaked
    # surface == that cell's answer -> the frame is dropped (frame_leaks_verb). For any
    # OTHER produced card the expected form must NEVER appear as a leftover chip.
    _install_srs(monkeypatch, tmp_path, {"parlare": _verb_entry()})
    _mock_frame(monkeypatch, frame_it="{SUBJ} {VERB} mentre parla con calma")
    saw_skip = False
    for seed in range(20):
        body = server.generate_produce_conjugation(["parlare"], ["presente"], seed=seed)
        if any(s.get("reason_code") == "frame_leaks_verb" for s in body["skipped"]):
            saw_skip = True
        for v in body["verbs"]:
            for c in v["cards"]:
                chips = [x.casefold() for x in c["scrambled"]]
                assert c["expected"].split()[-1].casefold() not in chips
    assert saw_skip, "leak guard never triggered across the seed sweep"


def test_governed_prep_becomes_slot(monkeypatch, tmp_path):
    _install_srs(monkeypatch, tmp_path, {"pensare": _verb_entry("pensare")})
    _mock_frame(monkeypatch, frame_it="{SUBJ} {VERB} alla famiglia di Marco", gov_prep="alla")
    body = server.generate_produce_conjugation(["pensare"], ["presente"], seed=7)
    cards = body["verbs"][0]["cards"]
    assert cards
    assert any(c.get("preps") for c in cards)  # governed 'alla' (after {VERB}) -> ? slot


def test_mislabeled_governed_prep_never_blanks_genitive(monkeypatch, tmp_path):
    # gov_prep 'di' is NOT the token after {VERB} ('con' is) -> dropped. The verb-
    # adjacent 'con' may still be blanked by the ?-prep feature, but the genitive
    # 'di famiglia' must never be the blanked slot and 'di' stays a visible chip.
    _install_srs(monkeypatch, tmp_path, {"parlare": _verb_entry()})
    _mock_frame(monkeypatch, frame_it="{SUBJ} {VERB} con il medico di famiglia", gov_prep="di")
    body = server.generate_produce_conjugation(["parlare"], ["presente", "imperfetto"], seed=7)
    cards = body["verbs"][0]["cards"]
    assert cards
    for c in cards:
        slots = c.get("preps") or {}
        assert all(slot.get("correct") != "di" for slot in slots.values())
        assert "di" in [x.casefold() for x in c["scrambled"]]  # genitive stays visible


def test_multiword_time_phrase_rejects_frame(monkeypatch, tmp_path):
    _install_srs(monkeypatch, tmp_path, {"parlare": _verb_entry()})
    _mock_frame(monkeypatch, frame_it="{SUBJ} {VERB} tra poco con Marco")  # 'tra poco' pins future
    body = server.generate_produce_conjugation(["parlare"], ["presente"], seed=7)
    assert body["verbs"] == []
    assert any(s.get("reason_code") == "bad_frame" for s in body["skipped"])


def test_tense_coverage_or_explicit_skip(monkeypatch, tmp_path):
    _install_srs(monkeypatch, tmp_path, {"parlare": _verb_entry()})
    _mock_frame(monkeypatch)
    tenses = ["presente", "imperfetto", "futuro semplice", "condizionale presente"]
    body = server.generate_produce_conjugation(["parlare"], tenses, seed=8)
    produced = {c["tense"] for c in body["verbs"][0]["cards"]}
    skipped_t = {s.get("tense") for s in body["skipped"] if s.get("tense")}
    for t in tenses:
        assert t in produced or t in skipped_t


def test_skips_non_verb(monkeypatch, tmp_path):
    _install_srs(
        monkeypatch, tmp_path,
        {"casa": {"canonical_key": "casa", "priority": "B1_CORE", "b1_category": "home"}},
    )
    _mock_frame(monkeypatch)
    body = server.generate_produce_conjugation(["casa"], ["presente"], seed=9)
    assert body["verbs"] == []
    assert any(s.get("reason_code") == "not_a_clean_verb" for s in body["skipped"])


def test_excludes_defective_verb(monkeypatch, tmp_path):
    _install_srs(monkeypatch, tmp_path, {"parlare": _verb_entry()})
    _mock_frame(monkeypatch)
    body = server.generate_produce_conjugation(["piovere"], ["presente", "imperfetto"], seed=10)
    assert body["verbs"] == []
    assert any(s.get("reason_code") == "defective_or_impersonal" for s in body["skipped"])


def test_deterministic(monkeypatch, tmp_path):
    _install_srs(monkeypatch, tmp_path, {"parlare": _verb_entry()})
    _mock_frame(monkeypatch)
    a = server.generate_produce_conjugation(["parlare"], ["presente", "imperfetto"], seed=11)
    b = server.generate_produce_conjugation(["parlare"], ["presente", "imperfetto"], seed=11)
    a_persons = [c["person"] for c in a["verbs"][0]["cards"]]
    b_persons = [c["person"] for c in b["verbs"][0]["cards"]]
    assert a_persons == b_persons


def test_fast_impersonal_verb_uses_thing_subject(monkeypatch, tmp_path):
    _install_srs(monkeypatch, tmp_path, {"accadere": _verb_entry("accadere")})
    body = server.generate_fast_produce_conjugation(
        ["accadere"],
        ["condizionale presente"],
        seed=1,
        persons=["loro"],
    )

    cards = body["verbs"][0]["cards"] if body["verbs"] else []
    assert cards
    card = cards[0]
    assert card["person"] == "loro"
    assert card["answer"].startswith("alcuni eventi inaspettati ")
    assert not card["answer"].casefold().startswith("loro ")
    assert card["answer_translation"] == "Some unexpected events would happen during the meeting"


def test_fast_generic_frame_uses_verb_specific_english_cue(monkeypatch, tmp_path):
    _install_srs(
        monkeypatch,
        tmp_path,
        {"accorrere": {**_verb_entry("accorrere"), "translation": "to hurry, to rush"}},
    )
    body = server.generate_fast_produce_conjugation(
        ["accorrere"],
        ["passato prossimo"],
        seed=1,
        persons=["loro"],
    )

    cards = body["verbs"][0]["cards"] if body["verbs"] else []
    assert cards
    card = cards[0]
    assert card["infinitive"] == "accorrere"
    assert card["tense"] == "passato prossimo"
    assert card["person"] == "loro"
    assert card["answer_translation"] == "They have hurried well every week"
    assert "do it" not in card["answer_translation"]
    assert "accorrere ·" not in card["answer_translation"]


def test_card_english_cue_is_tensed_per_cell(monkeypatch, tmp_path):
    # answer_translation reflects the cell's tense+person (not the base gloss).
    _install_srs(monkeypatch, tmp_path, {"parlare": _verb_entry()})
    _mock_frame(monkeypatch)
    body = server.generate_produce_conjugation(
        ["parlare"], ["presente", "condizionale presente"], seed=2
    )
    cards = body["verbs"][0]["cards"]
    for c in cards:
        tr = c["answer_translation"]
        assert "to speak" not in tr  # not the subjectless base gloss
        if "condizionale" in c["verb_form_hint"]:
            assert "would speak" in tr
        if c["person"] == "lui/lei" and "presente" in c["verb_form_hint"]:
            assert tr.startswith("He speaks")


def test_card_english_falls_back_without_en(monkeypatch, tmp_path):
    # If the LLM omits `en`, the card uses the subjectless base gloss (no crash).
    _install_srs(monkeypatch, tmp_path, {"parlare": _verb_entry()})

    class FC:
        def create(self, **kwargs):
            payload = json.loads(kwargs["messages"][1]["content"])
            frames = [{"verb": v["verb"], "frame_it": "{SUBJ} {VERB} con il medico di famiglia",
                       "frame_en": "to speak with the family doctor", "governed_prep": None,
                       "scenario": "health"} for v in payload.get("verbs", [])]
            return SimpleNamespace(choices=[SimpleNamespace(
                message=SimpleNamespace(content=json.dumps({"frames": frames})))])

    monkeypatch.setattr(server, "_get_groq_client",
                        lambda: SimpleNamespace(chat=SimpleNamespace(completions=FC())))
    body = server.generate_produce_conjugation(["parlare"], ["presente", "imperfetto"], seed=2)
    cards = body["verbs"][0]["cards"]
    assert cards and all(c["answer_translation"] == "to speak with the family doctor" for c in cards)


def test_impersonal_verb_restricted_to_third_person(monkeypatch, tmp_path):
    # accadere ("to happen") must only be conjugated in 3rd person (no "noi accadiamo")
    # and must use a thing/event subject, not a personal-pronoun subject.
    _install_srs(monkeypatch, tmp_path, {"accadere": _verb_entry("accadere")})
    _mock_frame(monkeypatch, frame_it="{SUBJ} {VERB} qualcosa di inaspettato")
    body = server.generate_produce_conjugation(
        ["accadere"],
        ["presente", "passato prossimo", "futuro semplice", "condizionale presente"],
        seed=3,
    )
    cards = body["verbs"][0]["cards"] if body["verbs"] else []
    assert cards
    for c in cards:
        assert c["person"] in ("lui/lei", "loro")
        assert not c["answer"].casefold().startswith(("lui ", "loro "))
        assert "event" in c["answer"].casefold()
        assert "they would happen" not in c["answer_translation"].casefold()
        assert "he would happen" not in c["answer_translation"].casefold()
    assert any(
        c["tense"] == "condizionale presente"
        and "would happen" in c["answer_translation"].casefold()
        for c in cards
    )
