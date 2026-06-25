"""Pull the real review queue from Fly and run every word through the pipeline.

GETs /review/due for N real due words, then POSTs them to /review/exercises in
batches of 20 (the per-call generation cap) with debug=true, and aggregates:
generated vs skipped, skip-reason histogram, tense_policy histogram, and the
per-key failures with the rejected candidate sentence + failing guards.

Usage:
    python translation_helper/tools/replay_due.py [N] [advanced]
        N         number of due words to pull (default 60)
        advanced  if present, use advanced-only tenses instead of the default set
"""

from __future__ import annotations

import collections
import json
import sys
import urllib.request

BASE = "http://localhost:8080"
DEFAULT_TENSES = ["presente", "passato prossimo", "imperfetto", "futuro semplice"]
ADVANCED_TENSES = [
    "condizionale presente", "trapassato prossimo", "imperativo",
    "congiuntivo presente", "congiuntivo imperfetto",
]
PRIORITIES = ["B1_CORE", "B1_PLUS"]


def _get(url):
    with urllib.request.urlopen(url, timeout=60) as r:
        return json.loads(r.read())


def _post(payload):
    req = urllib.request.Request(
        f"{BASE}/review/exercises", data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.loads(r.read())


def _short(t, n=70):
    t = str(t or "")
    return t if len(t) <= n else t[: n - 1] + "…"


def main(argv):
    n = int(argv[1]) if len(argv) > 1 and argv[1].isdigit() else 60
    tenses = ADVANCED_TENSES if "advanced" in argv else DEFAULT_TENSES
    due = _get(f"{BASE}/review/due?limit={n}&b1_priorities={','.join(PRIORITIES)}")
    keys = [w.get("canonical_key") for w in due.get("words", []) if w.get("canonical_key")]
    print(f"pulled {len(keys)} due words; tenses={tenses}\n")

    all_ex, all_skip, all_traces = [], [], {}
    for i in range(0, len(keys), 20):
        batch = keys[i:i + 20]
        body = _post({
            "canonical_keys": batch, "tenses": tenses,
            "b1_priorities": PRIORITIES, "target_count": 20, "debug": True,
        })
        all_ex.extend(body.get("exercises", []))
        all_skip.extend(body.get("skipped", []))
        for t in body.get("debug_traces", []):
            all_traces[t["canonical_key"]] = t["trace"]
        print(f"  batch {i//20+1}: generated {body.get('generated_count')}/{len(batch)} "
              f"(eligible {body.get('eligible_count')})")

    gen_keys = {(e.get("canonical_key") or e.get("word")) for e in all_ex}
    skip_reasons = collections.Counter(s.get("reason_code") for s in all_skip)
    policies = collections.Counter(e.get("tense_policy") for e in all_ex)
    # Which guard fired on the final attempt of each skipped key.
    final_guard = collections.Counter()
    for s in all_skip:
        k = s.get("canonical_key")
        tr = all_traces.get(k) or []
        last = tr[-1] if tr else {}
        codes = [e.get("reason_code") for e in last.get("errors", [])]
        for c in codes:
            final_guard[c] += 1
        if not codes:
            final_guard[s.get("reason_code")] += 1

    print("\n" + "=" * 90)
    print(f"TOTAL: {len(gen_keys)}/{len(keys)} generated  |  {len(all_skip)} skipped")
    print("=" * 90)
    print("\ntense_policy of generated:")
    for p, c in policies.most_common():
        print(f"  {c:3}  {p}")
    print("\nskip reason_code (route-level):")
    for r, c in skip_reasons.most_common():
        print(f"  {c:3}  {r}")
    print("\nfinal-attempt guard that blocked skipped keys:")
    for r, c in final_guard.most_common():
        print(f"  {c:3}  {r}")

    print("\n--- skipped keys (final candidate + guards) ---")
    for s in all_skip:
        k = s.get("canonical_key")
        tr = all_traces.get(k) or []
        last = tr[-1] if tr else {}
        codes = ", ".join(e.get("reason_code") for e in last.get("errors", []))
        cand = last.get("candidate", {})
        sent = cand.get("sentence") if isinstance(cand, dict) else None
        line = f"  {k!r}: {s.get('reason_code')} [{codes}]"
        if sent:
            line += f"  cand={_short(sent)}"
        print(line)

    print("\n--- sample generated (first 15) ---")
    for e in all_ex[:15]:
        print(f"  {(e.get('canonical_key') or e.get('word'))!r}: {e.get('answer')} "
              f"[{e.get('tense')}/{e.get('tense_policy')}]")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
