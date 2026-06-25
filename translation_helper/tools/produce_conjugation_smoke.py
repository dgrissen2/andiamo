"""Live smoke for /review/production/conjugation against Fly.

Pulls due VERBS from the recognition /review/due (which exposes verb_analysis),
asks the produce endpoint for N tense/person variants per verb, and prints each
card (hint, scrambled-with-hidden-verb, accepted_forms, prep) plus contract
checks: every requested tense represented-or-explicitly-skipped, distinct legal
persons, auxiliary hidden for compounds.

The endpoint now requires X-API-Key + X-User-Id (M2). The server passcode is read
from ANDIAMO_SERVER_PASSCODE, with legacy LESSON_API_KEY fallback; user id defaults
to "smoke" and can be overridden with USER_ID.

Usage: ANDIAMO_SERVER_PASSCODE=... python tools/produce_conjugation_smoke.py [verb_count] [tenses csv]
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request

BASE = "http://localhost:8080"
_SUFF = ("are", "ere", "ire", "arsi", "ersi", "irsi")
EST_PER_VERB_USD = 0.002  # mirrors PRODUCE_EST_PER_VERB_USD


def _api_key() -> str:
    key = (os.environ.get("ANDIAMO_SERVER_PASSCODE") or os.environ.get("LESSON_API_KEY", "")).strip()
    if key:
        return key
    for path in (".env", "../.env", os.path.expanduser("~/Dev/italian_plan/.env")):
        try:
            with open(path, encoding="utf-8") as fh:
                for line in fh:
                    if line.strip().startswith("ANDIAMO_SERVER_PASSCODE="):
                        return line.split("=", 1)[1].strip().strip("'\"")
                    if line.strip().startswith("LESSON_API_KEY="):
                        return line.split("=", 1)[1].strip().strip("'\"")
        except OSError:
            continue
    raise SystemExit("ANDIAMO_SERVER_PASSCODE not found in env or .env")


_HEADERS = {
    "Content-Type": "application/json",
    "X-API-Key": _api_key(),
    "X-User-Id": os.environ.get("USER_ID", "smoke"),
}


def _get(url):
    req = urllib.request.Request(url, headers=_HEADERS)
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())


def _post(path, body):
    req = urllib.request.Request(
        BASE + path, data=json.dumps(body).encode(), headers=_HEADERS
    )
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.loads(r.read())


def _is_verb(w):
    va = w.get("verb_analysis") or {}
    if va.get("is_verb"):
        return True
    k = (w.get("canonical_key") or "").strip().casefold()
    return " " not in k and "'" not in k and k.endswith(_SUFF)


def main(argv):
    verb_count = int(argv[1]) if len(argv) > 1 and argv[1].isdigit() else 8
    tenses = argv[2].split(",") if len(argv) > 2 else [
        "presente", "passato prossimo", "imperfetto", "futuro semplice"
    ]
    due = _get(f"{BASE}/review/due?limit=60&b1_priorities=B1_CORE,B1_PLUS")
    verbs = [w["canonical_key"] for w in due.get("words", []) if _is_verb(w)][:verb_count]
    print(f"due verbs ({len(verbs)}): {verbs}\ntenses: {tenses}\n")

    body = _post(
        "/review/production/conjugation",
        {"canonical_keys": verbs, "tenses": tenses, "verb_count": verb_count, "debug": True},
    )
    llm_calls = body.get("llm_calls", 0)
    print("=" * 92)
    print(
        f"requested={body.get('requested_count')} generated={body.get('generated_count')} "
        f"verbs={len(body.get('verbs', []))} skipped={len(body.get('skipped', []))} "
        f"rejected_tenses={body.get('rejected_tenses')}"
    )
    cost = body.get("llm_cost_usd")
    cost_str = f"${cost:.5f} (actual)" if cost is not None else f"${llm_calls * EST_PER_VERB_USD:.4f} (est)"
    print(f"LLM calls={llm_calls} (batched: 1 for all verbs)  cost={cost_str}")
    print("=" * 92)

    for v in body.get("verbs", []):
        print(f"\n### {v['infinitive']}  ({len(v['cards'])} cards)")
        for c in v["cards"]:
            chips = " ".join(c.get("scrambled", []))
            prep = ""
            if c.get("preps"):
                prep = "  ?=" + ",".join(
                    pd.get("correct", "") for pd in c["preps"].values()
                )
            aux = " [aux hidden]" if c.get("auxiliary_hidden") else ""
            print(f"  coniuga {c.get('verb_form_hint')}{aux}")
            print(f"    EN : {c.get('answer_translation')}")
            print(f"    IT : {c.get('answer')}")
            print(f"    chips: {chips}{prep}")
            print(f"    accepted: {c.get('accepted_forms')}")

    skipped = body.get("skipped", [])
    if skipped:
        print("\n--- skipped (explicit) ---")
        for s in skipped[:20]:
            print(f"  {s.get('canonical_key')} {s.get('tense','')} {s.get('person','')} -> {s.get('reason_code')}")

    # ── contract checks ──
    print("\n--- contract checks ---")
    tset = set(tenses)
    for v in body.get("verbs", []):
        cards = v["cards"]
        persons = [c["person"] for c in cards]
        produced = {c["tense"] for c in cards}
        sk = {s.get("tense") for s in skipped if s.get("canonical_key") == v["infinitive"] and s.get("tense")}
        missing = [t for t in tset if t not in produced and t not in sk]
        distinct = len(set(persons)) == len(persons)
        no_io_imp = not any(c["tense"] == "imperativo" and c["person"] == "io" for c in cards)
        flag = "OK" if (not missing and distinct and no_io_imp) else "CHECK"
        print(f"  [{flag}] {v['infinitive']}: persons={persons} missing_tenses={missing}")


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
