"""Replay a review batch against the live Fly server (real Groq) and report.

Usage:
    python translation_helper/tools/replay_fly.py [batch_name]

Batches are defined below from the user's real failing review sessions. The Fly
server reads its own SRS volume, so keys must already exist there (they do — these
are words the user actually reviewed).
"""

from __future__ import annotations

import json
import sys
import urllib.request

URL = "http://localhost:8080/review/exercises"
ADV_TENSES = [
    "condizionale presente",
    "trapassato prossimo",
    "imperativo",
    "congiuntivo presente",
    "congiuntivo imperfetto",
]

BATCHES = {
    "today8": [
        "tovaglia", "tovagliolo", "avere sede", "lavastovglie",
        "mensa", "oddio", "asili", "capitare",
    ],
    "transcript": [
        "mensa", "attesa", "cartina", "avere sede", "capitare",
        "oddio", "tovaglia", "asili", "lavastoviglie",
    ],
}


def _short(t, n=90):
    t = str(t or "")
    return t if len(t) <= n else t[: n - 1] + "…"


def run(keys, tenses):
    payload = json.dumps(
        {"canonical_keys": keys, "tenses": tenses,
         "b1_priorities": ["B1_CORE", "B1_PLUS"], "debug": True}
    ).encode()
    req = urllib.request.Request(URL, data=payload,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=180) as resp:
        body = json.loads(resp.read())

    ex = {(e.get("canonical_key") or e.get("word")): e for e in body.get("exercises", [])}
    sk = {s.get("canonical_key"): s for s in body.get("skipped", [])}
    traces = {t["canonical_key"]: t["trace"] for t in body.get("debug_traces", [])}
    print("=" * 96)
    print(f"requested={body.get('requested_count')} eligible={body.get('eligible_count')} "
          f"generated={body.get('generated_count')} skipped={len(body.get('skipped', []))}")
    print("=" * 96)
    gen = sel = fb = fx = 0
    for k in [str(x).strip().casefold() for x in keys]:
        if k in ex:
            gen += 1
            e = ex[k]
            p = e.get("tense_policy")
            sel += p == "selected_tense_used"; fb += p == "fallback_used"; fx += p == "fixed_phrase_preserved"
            print(f"\n[OK ] {k}\n      {e.get('answer')}\n      tense={e.get('tense')} policy={p} "
                  f"selected={e.get('selected_tense')} fb={e.get('fallback_reason')}")
        else:
            s = sk.get(k, {})
            print(f"\n[SKIP] {k}  reason={s.get('reason_code')} stage={s.get('stage')} "
                  f"field={s.get('field')} detail={_short(s.get('detail'), 60)}")
            for step in traces.get(k, []):
                errs = ", ".join(f"{e.get('reason_code')}" for e in step.get("errors", []))
                c = step.get("candidate", {})
                line = f"        - {step.get('stage')}: {step.get('status')} [{errs}]"
                if isinstance(c, dict) and c.get("sentence"):
                    line += f"  cand={_short(c.get('sentence'), 55)}"
                print(line)
    print(f"\n{'-'*96}\nSUMMARY generated={gen}/{len(keys)} "
          f"(selected={sel} fallback={fb} fixed={fx}) skipped={len(keys)-gen}\n{'-'*96}")


if __name__ == "__main__":
    name = sys.argv[1] if len(sys.argv) > 1 else "today8"
    run(BATCHES[name], ADV_TENSES)
