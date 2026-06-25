"""THROWAWAY demo: batch-generate B1 produce sentences for a live verb set.

ONE Groq-70b call writes a tense-neutral B1 frame per verb (6-8 word finished
sentences, grounded in common B1 scenarios); verbecc fills every (tense, person)
cell deterministically. Prints ~40 finished sentences.

Verbs come from argv (passed in by the caller after a live /review/due retrieve).
Run via the wrapper that fetches them live; or: python throwaway_batch_b1_demo.py parlare andare ...
"""

from __future__ import annotations

import json
import os
import sys
import time

import conjugator
from groq import Groq

MODEL = "llama-3.3-70b-versatile"
TENSES = ["presente", "passato prossimo", "imperfetto", "futuro semplice"]
PERSONS = ["io", "tu", "lui", "noi", "voi", "loro"]
PRON = {"io": ("io", "m"), "tu": ("tu", "m"), "lui": ("lui", "m"),
        "noi": ("noi", "m"), "voi": ("voi", "m"), "loro": ("loro", "m")}

PROMPT = """You write Italian B1 sentence frames for an adult intermediate Italian learner preparing for practical B1 communication. For EACH input verb return ONE
reusable, tense-neutral frame.

B1 guidelines (same as the app's 'review' exercises):
- Ground each sentence in a COMMON B1 everyday scenario: salute/medico, lavoro/ufficio,
  burocrazia (comune, permesso di soggiorno, documenti), casa/affitto, famiglia, spesa,
  trasporti/viaggio, routine quotidiana, scuola.
- The FINISHED sentence (subject + verb + the rest) must be 6-8 words — so write 4-6
  natural content words besides the two placeholders. Not a bare 3-word phrase.
- Natural, concrete, exam-plausible; ONE clear clause; no lists.

Hard format for frame_it:
- EXACTLY one {SUBJ} then one {VERB}, subject before verb.
- TENSE-NEUTRAL: no time words that pin a tense (no ieri/oggi/domani/scorso/prossimo/fa).
- Do NOT write any conjugated form of the verb — only {VERB}.

Return ONLY json in this exact shape, one frame per input verb, same order:
{
  "frames": [
    {
      "verb": "parlare",
      "frame_it": "{SUBJ} {VERB} con il medico di famiglia",
      "frame_en": "to speak with the family doctor",
      "governed_prep": null,
      "scenario": "salute"
    },
    {
      "verb": "pensare",
      "frame_it": "{SUBJ} {VERB} spesso alla famiglia lontana",
      "frame_en": "to think about the distant family",
      "governed_prep": "alla",
      "scenario": "famiglia"
    }
  ]
}
frame_en = subjectless base 'to ...' gloss. governed_prep = the surface preposition the
verb governs right after {VERB}, else null. json only, no markdown."""


def _gen_groq(verbs):
    c = Groq(api_key=os.environ["GROQ_API_KEY"])
    t0 = time.time()
    r = c.chat.completions.create(model=MODEL,
        messages=[{"role": "system", "content": PROMPT},
                  {"role": "user", "content": json.dumps({"verbs": verbs}, ensure_ascii=False)}],
        response_format={"type": "json_object"}, temperature=0.4)
    dt = time.time() - t0
    u = r.usage
    return (json.loads(r.choices[0].message.content), "Groq-70b",
            u.prompt_tokens, u.completion_tokens,
            u.prompt_tokens / 1e6 * 0.59 + u.completion_tokens / 1e6 * 0.79, dt)


def _gen_gpt4o(verbs):
    from openai import OpenAI
    c = OpenAI()
    t0 = time.time()
    r = c.responses.create(model="gpt-4o", instructions=PROMPT,
        input="Return json frames for these verbs:\n" + json.dumps({"verbs": verbs}, ensure_ascii=False),
        text={"format": {"type": "json_object"}})
    dt = time.time() - t0
    u = r.usage
    return (json.loads(r.output_text), "gpt-4o",
            u.input_tokens, u.output_tokens,
            u.input_tokens / 1e6 * 2.50 + u.output_tokens / 1e6 * 10.00, dt)


def main(verbs, provider="groq"):
    data, label, tin, tout, cost, dt = (_gen_gpt4o if provider == "gpt4o" else _gen_groq)(verbs)
    frames = {f["verb"]: f for f in data.get("frames", [])}

    print(f"\n=== ONE batched {label} call: {len(verbs)} verbs, "
          f"{tin}+{tout} tok, ${cost:.5f}, {dt:.1f}s ===\n")

    n = oor = 0
    for vi, v in enumerate(verbs):
        fr = frames.get(v)
        if not fr:
            print(f"  [{v}] no frame returned"); continue
        fit = fr.get("frame_it", "")
        for ti, t in enumerate(TENSES):
            person = PERSONS[(vi + ti) % 6]
            subj, g = PRON[person]
            form = conjugator.conjugate_answer(v, t, person=subj, gender=g, governed=False)
            if not form:
                continue
            sent = fit.replace("{SUBJ}", subj.capitalize()).replace("{VERB}", form).strip()
            words = len(sent.split())
            n += 1
            flag = "" if 6 <= words <= 8 else f"  <-- {words}w (out of 6-8)"
            if not (6 <= words <= 8):
                oor += 1
            print(f"{n:2d}. {sent:46s} | {form:20s} ({t}, {person}) "
                  f'| "{fr.get("frame_en","")}" [{fr.get("scenario","?")}]{flag}')
    print(f"\n{n} sentences | {n-oor} in 6-8 words, {oor} out of range "
          f"| est cost for this batch ${cost:.5f}")


if __name__ == "__main__":
    args = sys.argv[1:]
    provider = "groq"
    if args and args[0] in ("groq", "gpt4o"):
        provider, args = args[0], args[1:]
    vs = args or ["parlare", "andare", "pensare", "alzarsi", "smettere",
                  "finire", "telefonare", "lavorare", "comprare", "aspettare"]
    main(vs, provider)
