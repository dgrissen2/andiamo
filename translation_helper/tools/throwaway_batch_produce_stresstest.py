"""THROWAWAY stress test: batched produce generation vs current per-verb calls.

Compares three approaches for generating conjugation-produce cards for N verbs x M tenses:

  A. ONE big gpt-4o call returns EVERYTHING (italian sentence + english + the
     CONJUGATED verb form) for every (verb, tense). LLM does the morphology.
  B. ONE big gpt-4o call returns only a tense-neutral FRAME per verb; verbecc fills
     every (tense, person) form deterministically. (batched hybrid)
  CURRENT. N Groq calls, one frame per verb, verbecc fills. (today's design)

Plus an optional cheap Groq "verb extractor" pre-call.

Grades A's LLM conjugations against verbecc (ground truth). Reports tokens, $, latency.
Run:  set -a; . ~/Dev/italian_plan/.env; set +a
      python tools/throwaway_batch_produce_stresstest.py
"""

from __future__ import annotations

import json
import os
import time

import conjugator
from groq import Groq
from openai import OpenAI

# ── prices ($/1M tokens: input, output) ───────────────────────────────────────
PRICE = {
    "gpt-4o": (2.50, 10.00),
    "llama-3.3-70b-versatile": (0.59, 0.79),
    "llama-3.1-8b-instant": (0.05, 0.08),
}


def cost(model, tin, tout):
    pin, pout = PRICE[model]
    return tin / 1e6 * pin + tout / 1e6 * pout


VERBS = ["riprendere", "confrontare", "aggiornare", "condurre", "temere", "parlare",
         "alzarsi", "andare", "smettere", "finire", "pensare", "telefonare"]
TENSES = ["presente", "passato prossimo", "imperfetto", "futuro semplice"]
PRONOUNS = {"io": ("io", "m"), "tu": ("tu", "m"), "lui": ("lui", "m"),
            "noi": ("noi", "m"), "voi": ("voi", "m"), "loro": ("loro", "m")}

# Guidelines mirrored from the review-section exercise generator:
GUIDELINES = (
    "You generate B1-level Italian sentence-construction exercises (same rules as the "
    "app's 'review' exercises):\n"
    "- Natural, concrete, exam-plausible sentences an adult B1 learner would meet.\n"
    "- The target verb must be conjugated in the GIVEN tense and person.\n"
    "- 6-9 words per sentence; one clear clause.\n"
    "- If the verb governs a preposition, keep it natural (parlare con, pensare a).\n"
    "- Reflexives keep the clitic (mi alzo / ci siamo alzati).\n"
    "- Compound tenses: correct auxiliary (essere/avere) + participle agreement.\n"
)


def grade_against_verbecc(verb, tense, person, gender, llm_form):
    truth = conjugator.conjugate_answer(verb, tense, person=person, gender=gender, governed=False)
    if truth is None:
        return None, truth  # verbecc can't judge
    def norm(s): return " ".join(str(s or "").lower().split())
    # accept both gender variants for io/noi (ambiguous) compounds
    ok = norm(llm_form) == norm(truth)
    if not ok and gender == "m":
        alt = conjugator.conjugate_answer(verb, tense, person=person, gender="f", governed=False)
        ok = alt is not None and norm(llm_form) == norm(alt)
    return ok, truth


# ── Approach A: one giant gpt-4o call, LLM does conjugation too ────────────────
def approach_a(client):
    cells = [{"verb": v, "tense": t, "person": p} for v in VERBS for t in TENSES
             for p in [list(PRONOUNS)[(hash(v + t) % 6)]]]  # 1 person per (verb,tense)
    instr = (
        GUIDELINES
        + "\nINPUT: json {\"cells\":[{\"verb\",\"tense\",\"person\"}, ...]}.\n"
        "OUTPUT: return EXACTLY this json shape — one object per input cell, in the same "
        "order, echoing verb/tense/person verbatim:\n"
        "{\n"
        "  \"cards\": [\n"
        "    {\n"
        "      \"verb\": \"parlare\",\n"
        "      \"tense\": \"passato prossimo\",\n"
        "      \"person\": \"noi\",\n"
        "      \"italian\": \"Ieri abbiamo parlato con il medico di famiglia.\",\n"
        "      \"english\": \"Yesterday we spoke with the family doctor.\",\n"
        "      \"verb_form\": \"abbiamo parlato\"\n"
        "    },\n"
        "    {\n"
        "      \"verb\": \"alzarsi\",\n"
        "      \"tense\": \"presente\",\n"
        "      \"person\": \"io\",\n"
        "      \"italian\": \"Ogni giorno mi alzo molto presto.\",\n"
        "      \"english\": \"Every day I get up very early.\",\n"
        "      \"verb_form\": \"mi alzo\"\n"
        "    }\n"
        "  ]\n"
        "}\n"
        "Rules: `verb_form` is ONLY the conjugated verb (auxiliary+participle for compounds, "
        "leading clitic for reflexives) and MUST appear verbatim inside `italian`. "
        "`italian` is 6-9 words, one clause, conjugated in the given tense+person. "
        "No markdown, no extra keys, no commentary — json only."
    )
    payload = {"cells": cells}
    t0 = time.time()
    r = client.responses.create(model="gpt-4o", instructions=instr,
                                input="Return json for these cells:\n" + json.dumps(payload, ensure_ascii=False),
                                text={"format": {"type": "json_object"}})
    dt = time.time() - t0
    data = json.loads(r.output_text)
    u = r.usage
    tin, tout = u.input_tokens, u.output_tokens
    # grade
    graded = judged = correct = 0
    errors = []
    for c in data.get("cards", []):
        v, t, p = c.get("verb"), c.get("tense"), c.get("verb_form")
        person = c.get("person", "")
        pr = PRONOUNS.get(person.split("/")[0].strip().lower(), (person, "m"))
        ok, truth = grade_against_verbecc(v, t, pr[0], pr[1], c.get("verb_form", ""))
        graded += 1
        if ok is not None:
            judged += 1
            if ok:
                correct += 1
            else:
                errors.append(f"{v} {t} {person}: LLM={c.get('verb_form')!r} verbecc={truth!r}")
    return {"calls": 1, "tin": tin, "tout": tout, "cost": cost("gpt-4o", tin, tout),
            "dt": dt, "cards": graded, "judged": judged, "correct": correct,
            "errors": errors[:12]}


# ── Approach B: one giant gpt-4o call, frames only; verbecc conjugates ─────────
def approach_b(client):
    instr = (
        GUIDELINES
        + "\nINPUT: json {\"verbs\":[infinitive, ...]}.\n"
        "OUTPUT: return EXACTLY this json shape — one frame per input verb, same order:\n"
        "{\n"
        "  \"frames\": [\n"
        "    {\n"
        "      \"verb\": \"parlare\",\n"
        "      \"frame_it\": \"{SUBJ} {VERB} con il medico di famiglia\",\n"
        "      \"frame_en\": \"to speak with the family doctor\",\n"
        "      \"governed_prep\": null\n"
        "    },\n"
        "    {\n"
        "      \"verb\": \"pensare\",\n"
        "      \"frame_it\": \"{SUBJ} {VERB} alla propria famiglia lontana\",\n"
        "      \"frame_en\": \"to think about one's distant family\",\n"
        "      \"governed_prep\": \"alla\"\n"
        "    }\n"
        "  ]\n"
        "}\n"
        "Rules: `frame_it` has EXACTLY one {SUBJ} then one {VERB} (subject before verb), is "
        "tense-neutral (NO ieri/oggi/domani/scorso/prossimo/fa), and has 4-6 non-placeholder "
        "words so the finished sentence is ~6-9 words. Do NOT write any conjugated form of the "
        "verb. `frame_en` is subjectless, base 'to ...' form. `governed_prep` = the surface "
        "preposition the verb governs placed right after {VERB}, else null. json only."
    )
    payload = {"verbs": VERBS}
    t0 = time.time()
    r = client.responses.create(model="gpt-4o", instructions=instr,
                                input="Return json frames for these verbs:\n" + json.dumps(payload, ensure_ascii=False),
                                text={"format": {"type": "json_object"}})
    dt = time.time() - t0
    data = json.loads(r.output_text)
    u = r.usage
    tin, tout = u.input_tokens, u.output_tokens
    # verbecc fills cells -> always correct; count producible cells + validate frames
    import produce_conjugation as pc
    cells = ok = bad_frame = 0
    samples = []
    for fr in data.get("frames", []):
        v = fr.get("verb")
        fit = fr.get("frame_it", "")
        if not pc.valid_frame(fit):
            bad_frame += 1
        nonph = len(fit.replace("{SUBJ}", "").replace("{VERB}", "").split())
        # show a built example (presente, io)
        form = conjugator.conjugate_answer(v, "presente", person="io", gender="m", governed=False)
        if len(samples) < 4 and form:
            samples.append(f"{v}: {fit!r} (+{nonph}w) -> io presente: "
                           f"{fit.replace('{SUBJ}','io').replace('{VERB}',form)!r}")
        for t in TENSES:
            person = list(PRONOUNS)[(hash(v + t) % 6)]
            cells += 1
            form = conjugator.conjugate_answer(v, t, person=PRONOUNS[person][0],
                                               gender=PRONOUNS[person][1], governed=False)
            if form:
                ok += 1
    return {"calls": 1, "tin": tin, "tout": tout, "cost": cost("gpt-4o", tin, tout),
            "dt": dt, "cells": cells, "verbecc_ok": ok, "bad_frame": bad_frame,
            "samples": samples}


# ── Optional cheap Groq verb-extractor pre-call ───────────────────────────────
def groq_extract(gclient):
    raw = ["riprendere", "la casa", "confrontare", "bello", "andare", "velocemente",
           "alzarsi", "il treno", "pensare"]
    instr = ("From this list, return JSON {\"verbs\":[infinitives]} keeping ONLY Italian "
             "verbs in the infinitive (drop nouns/adjectives/adverbs).")
    t0 = time.time()
    r = gclient.chat.completions.create(model="llama-3.1-8b-instant",
        messages=[{"role": "system", "content": instr},
                  {"role": "user", "content": json.dumps(raw)}],
        response_format={"type": "json_object"}, temperature=0)
    dt = time.time() - t0
    u = r.usage
    data = json.loads(r.choices[0].message.content)
    return {"out": data.get("verbs"), "dt": dt,
            "cost": cost("llama-3.1-8b-instant", u.prompt_tokens, u.completion_tokens)}


def main():
    oa = OpenAI()
    gq = Groq(api_key=os.environ["GROQ_API_KEY"])
    N = len(VERBS)
    print(f"=== Stress test: {N} verbs x {len(TENSES)} tenses = {N*len(TENSES)} cells ===\n")

    print(">>> Cheap Groq verb-extractor pre-call (8b)")
    try:
        ex = groq_extract(gq)
        print(f"    kept: {ex['out']}\n    {ex['dt']*1000:.0f}ms  ${ex['cost']:.5f}\n")
    except Exception as e:
        print(f"    error: {e}\n")

    print(">>> APPROACH A — one gpt-4o call, LLM conjugates everything")
    try:
        a = approach_a(oa)
        acc = (a["correct"] / a["judged"] * 100) if a["judged"] else 0
        print(f"    calls={a['calls']} tok={a['tin']}+{a['tout']} ${a['cost']:.4f} {a['dt']:.1f}s")
        print(f"    conjugation accuracy vs verbecc: {a['correct']}/{a['judged']} = {acc:.1f}%")
        for e in a["errors"]:
            print(f"      ✗ {e}")
    except Exception as e:
        print(f"    error: {e}")
    print()

    print(">>> APPROACH B — one gpt-4o call (frames only) + verbecc")
    try:
        b = approach_b(oa)
        print(f"    calls={b['calls']} tok={b['tin']}+{b['tout']} ${b['cost']:.4f} {b['dt']:.1f}s")
        print(f"    verbecc filled {b['verbecc_ok']}/{b['cells']} cells (deterministically correct)")
        print(f"    bad/invalid frames: {b['bad_frame']}")
        for s in b["samples"]:
            print(f"      • {s}")
    except Exception as e:
        print(f"    error: {e}")
    print()

    print(">>> CURRENT (reference) — N Groq 70b calls (1 frame/verb) + verbecc")
    print(f"    calls={N}  est ${N*0.002:.4f}  (measured smoke: 6 calls = $0.0120)")
    print("    verbecc accuracy = 100% by construction")


if __name__ == "__main__":
    main()
