"""Real-model replay harness for /review/exercises.

Seeds a throwaway DATA_DIR with SRS entries for every canonical_key in a
request fixture, then runs the live generation pipeline (real Groq model)
through the Flask test client with ``debug: true`` and prints a per-key
breakdown: generated sentence + tense policy, or skip reason + the failing
guard and the rejected candidate.

This is the rebaseline / naturalness-replay tool from
``planning/review_exercise_contract_fix_milestones.md`` (Milestones 1 & 5).

Usage:
    source .env  # must export GROQ_API_KEY
    python translation_helper/tools/replay_review_batch.py \
        translation_helper/fixtures/review_exercise_batch1_request.json

No real SRS data is mutated: a temp DATA_DIR is created per run.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile

_HERE = os.path.dirname(os.path.abspath(__file__))
_TH = os.path.dirname(_HERE)
if _TH not in sys.path:
    sys.path.insert(0, _TH)

_INFINITIVE_SUFFIXES = ("are", "ere", "ire", "arsi", "ersi", "irsi")


def _looks_like_clean_verb(key: str) -> bool:
    """Mirror the server's clean-verb routing heuristic for seeding."""
    k = key.strip().casefold()
    if not k or " " in k or "'" in k:
        return False
    return k.endswith(_INFINITIVE_SUFFIXES)


def _seed_entry(key: str) -> dict:
    """Minimal SRS entry that passes the b1_priority gate and routes correctly."""
    entry = {
        "canonical_key": key,
        "original_texts": [key],
        "translation": "",
        "example_sentence": "",
        "example_translation": "",
        "verb_analysis": (
            {"is_verb": True, "infinitive": key} if _looks_like_clean_verb(key) else None
        ),
        "tags": ["replay-seed"],
        "notes": [],
        "lookup_count": 1,
        "review_count": 0,
        "interval_days": 1.0,
        "ease_factor": 2.5,
        "consecutive_correct": 0,
        # b1_priority gate: top-level priority must be in the active set.
        "priority": "B1_CORE",
        "priority_score": None,
    }
    return entry


def _seed_store(data_dir: str, keys: list[str]) -> None:
    store = {}
    for raw in keys:
        key = str(raw or "").strip()
        if not key:
            continue
        store[key.casefold()] = _seed_entry(key)
    with open(os.path.join(data_dir, "srs_vocab.json"), "w", encoding="utf-8") as f:
        json.dump(store, f, ensure_ascii=False, indent=2)


def _short(text: str, n: int = 90) -> str:
    text = str(text or "")
    return text if len(text) <= n else text[: n - 1] + "…"


def _print_report(req: dict, body: dict) -> dict:
    exercises = body.get("exercises", [])
    skipped = body.get("skipped", [])
    by_key_ex = {(e.get("canonical_key") or e.get("word")): e for e in exercises}
    by_key_skip = {s.get("canonical_key") or s.get("word"): s for s in skipped}
    traces = {t["canonical_key"]: t["trace"] for t in body.get("debug_traces", [])}

    requested = [str(k or "").strip().casefold() for k in req.get("canonical_keys", [])]
    print("=" * 100)
    print(
        f"requested={body.get('requested_count')} "
        f"eligible={body.get('eligible_count')} "
        f"generated={body.get('generated_count')} "
        f"skipped={len(skipped)}  tenses={req.get('tenses')}"
    )
    print("=" * 100)

    stats = {"generated": 0, "skipped": 0, "selected": 0, "fallback": 0, "fixed": 0}
    for key in requested:
        ex = by_key_ex.get(key)
        if ex:
            stats["generated"] += 1
            policy = ex.get("tense_policy")
            stats["selected"] += policy == "selected_tense_used"
            stats["fallback"] += policy == "fallback_used"
            stats["fixed"] += policy == "fixed_phrase_preserved"
            print(f"\n[OK ] {key!r}")
            print(f"      sent : {ex.get('answer')}")
            print(f"      tr   : {_short(ex.get('translation'), 80)}")
            print(
                f"      tense: {ex.get('tense')}  policy={policy} "
                f"selected={ex.get('selected_tense')} fallback={ex.get('fallback_reason')}"
            )
            if ex.get("verb_form_hint"):
                print(f"      hint : {ex.get('verb_form_hint')}")
        else:
            stats["skipped"] += 1
            skip = by_key_skip.get(key) or {}
            print(f"\n[SKIP] {key!r}  reason={skip.get('reason_code')} "
                  f"stage={skip.get('stage')} field={skip.get('field')} detail={_short(skip.get('detail'), 70)}")
            trace = traces.get(key)
            if trace:
                for step in trace:
                    errs = ", ".join(
                        f"{e.get('reason_code')}({e.get('field')})" for e in step.get("errors", [])
                    )
                    cand = step.get("candidate", {})
                    sent = cand.get("sentence") if isinstance(cand, dict) else None
                    line = f"        - {step.get('stage')}: {step.get('status')} [{errs}]"
                    if sent:
                        line += f"  cand={_short(sent, 60)}"
                    print(line)

    print("\n" + "-" * 100)
    print(
        f"SUMMARY: generated={stats['generated']}/{len(requested)} "
        f"(selected={stats['selected']} fallback={stats['fallback']} "
        f"fixed_phrase={stats['fixed']})  skipped={stats['skipped']}"
    )
    print("-" * 100)
    return stats


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__)
        return 2
    fixture_path = argv[1]
    with open(fixture_path, encoding="utf-8") as f:
        req = json.load(f)
    req.setdefault("debug", True)

    tmp = tempfile.mkdtemp(prefix="review_replay_")
    os.environ["DATA_DIR"] = tmp
    _seed_store(tmp, req.get("canonical_keys", []))

    if not os.environ.get("GROQ_API_KEY"):
        print("ERROR: GROQ_API_KEY not set. Run `set -a; source .env; set +a` first.")
        return 1

    import server  # imported after DATA_DIR is set

    client = server.app.test_client()
    resp = client.post("/review/exercises", json=req)
    if resp.status_code != 200:
        print(f"HTTP {resp.status_code}: {resp.get_data(as_text=True)[:500]}")
        return 1
    body = resp.get_json()
    _print_report(req, body)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
