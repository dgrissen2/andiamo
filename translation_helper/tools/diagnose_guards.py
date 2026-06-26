"""Deterministic guard diagnostic for /review/exercises (no LLM needed).

Feeds real candidate sentences (the ones the live Groq model actually produced
in the user's failing sessions) through the exact server validation chain
(`_candidate_validation_errors` + `_postprocess_sentence`) and reports which
guard accepts or rejects each. This reproduces the "valid Italian rejected →
word dropped" failures without needing Groq network access.
"""

from __future__ import annotations

import os
import sys
import tempfile

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="diag_"))
_TH = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _TH not in sys.path:
    sys.path.insert(0, _TH)

import random  # noqa: E402

import server  # noqa: E402

ADV_TENSES = [
    "condizionale presente",
    "trapassato prossimo",
    "imperativo",
    "congiuntivo presente",
    "congiuntivo imperfetto",
]


def make_spec(key, shape, kind, vis, *, required_tense=None, tense_enforced=False,
              entry=None, min_w=5, max_w=8):
    return server.ExerciseSpec(
        canonical_key=key,
        target_text=key,
        target_shape=shape,
        exercise_kind=kind,
        visibility_rule=vis,
        required_tense=required_tense,
        tense_enforced=tense_enforced,
        target_entry=entry or {},
        b1_priority="B1_CORE",
        b1_category="daily_routine",
        scenario_id="daily_routine",
        min_words=min_w,
        max_words=max_w,
    )


def row(word, sentence, tense, *, conj=None, inf=None, subj="io", policy=None,
        selected=None, fallback=None):
    return {
        "word": word,
        "sentence": sentence,
        "translation": "(en)",
        "tense": tense,
        "conjugated_verb": conj,
        "infinitive": inf,
        "subject": subj,
        "scenario_id": "daily_routine",
        "scenario_label": "everyday life",
        "communicative_function": "describing",
        "prepositions": [],
        "tense_policy": policy,
        "selected_tense": selected,
        "fallback_reason": fallback,
    }


CASES = [
    # (label, spec, candidate row) — real sentences from the user's sessions.
    (
        "attesa (elided article hides target)",
        make_spec("attesa", server.TARGET_SHAPE_SINGLE_TOKEN,
                  server.EXERCISE_KIND_WORD_ORDER, server.VISIBILITY_EXACT_TOKEN),
        row("attesa", "L'attesa alla stazione è stata lunga.", "passato prossimo"),
    ),
    (
        "capitare (clitic + imperfetto)",
        make_spec("capitare", server.TARGET_SHAPE_CLEAN_VERB,
                  server.EXERCISE_KIND_CONJUGATION, server.VISIBILITY_CONJUGATED_TARGET,
                  required_tense="imperfetto", tense_enforced=True,
                  entry={"verb_analysis": {"is_verb": True, "infinitive": "capitare"}}),
        row("capitare", "Mi capitava spesso di perdere il treno.", "imperfetto",
            conj="capitava", inf="capitare", subj="esso"),
    ),
    (
        "mensa (conditional, long-ish)",
        make_spec("mensa", server.TARGET_SHAPE_SINGLE_TOKEN,
                  server.EXERCISE_KIND_WORD_ORDER, server.VISIBILITY_EXACT_TOKEN),
        row("mensa", "La mensa universitaria offrirebbe pasti a prezzi ragionevoli.",
            "condizionale presente"),
    ),
    (
        "oddio (interjection)",
        make_spec("oddio", server.TARGET_SHAPE_SINGLE_TOKEN,
                  server.EXERCISE_KIND_WORD_ORDER, server.VISIBILITY_EXACT_TOKEN),
        row("oddio", "Oddio, ho dimenticato il documento a casa.", "passato prossimo"),
    ),
    (
        "lavastovglie (misspelled SRS key)",
        make_spec("lavastovglie", server.TARGET_SHAPE_SINGLE_TOKEN,
                  server.EXERCISE_KIND_WORD_ORDER, server.VISIBILITY_EXACT_TOKEN),
        row("lavastovglie", "Ho usato la lavastoviglie ieri sera.", "passato prossimo"),
    ),
    (
        "avere sede (inflectable phrase -> ha sede)",
        make_spec("avere sede", server.TARGET_SHAPE_FIXED_PHRASE,
                  server.EXERCISE_KIND_WORD_ORDER, server.VISIBILITY_EXACT_PHRASE,
                  min_w=5, max_w=9),
        row("avere sede", "La nostra azienda ha sede in una citta locale.", "presente"),
    ),
    (
        "tovaglia (clean noun, should pass)",
        make_spec("tovaglia", server.TARGET_SHAPE_SINGLE_TOKEN,
                  server.EXERCISE_KIND_WORD_ORDER, server.VISIBILITY_EXACT_TOKEN),
        row("tovaglia", "Ho comprato una tovaglia bianca ieri.", "passato prossimo"),
    ),
]


def main() -> int:
    for label, spec, cand in CASES:
        errs = server._candidate_validation_errors(
            spec, dict(cand), enabled_tenses=ADV_TENSES
        )
        status = "ACCEPT" if not errs else "REJECT"
        codes = ", ".join(
            f"{e.get('reason_code')}({e.get('field')})"
            + (f"={e.get('detail')}" if e.get("detail") else "")
            for e in errs
        )
        print(f"[{status}] {label}")
        print(f"         sent: {cand['sentence']}")
        if errs:
            print(f"         guards: {codes}")
        else:
            ex = server._postprocess_sentence(
                dict(cand), spec.canonical_key, spec.target_entry,
                spec.exercise_kind == server.EXERCISE_KIND_CONJUGATION,
                requested_keys={spec.canonical_key}, rng=random.Random(1),
                word_bounds=(spec.min_words, spec.max_words),
            )
            print(f"         postprocess: {'ok' if ex else 'DROPPED (postprocess_rejected)'}")
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
