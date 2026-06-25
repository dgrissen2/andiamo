"""Transcript-anchored lesson quiz generator.

Generates a lesson's quiz (``exercises.md`` / ``answers.md``) from the lesson's
own dialogue, in the EXACT same 3-exercise format the app's ``parseExercises``
already renders:

- Esercizio 1: Comprensione   -> multiple-choice about the dialogue
- Esercizio 2: Vocabolario e Grammatica -> fill-blank conjugation, ``(infinitive)`` prompt
- Esercizio 3: Analisi        -> multiple-choice

Conjugation correctness is grammar-dependent and cannot be checked with a flat
rule: the blank must be a FINITE form in one of the learner's selected tenses
when it is the main verb (``Marco ha ___ (smettere) di fumare`` -> ``smesso``),
but an INFINITIVE when the construction governs one (``ha smesso di ___
(fumare)`` -> ``fumare``; ``voglio ___ (andare)`` -> ``andare``). A deterministic
check can't distinguish these, so a second LLM pass validates and repairs each
conjugation answer in context. The generated exercise markdown also includes
optional ``Hint:`` lines for conjugation slots so the app can reveal tense/person
guidance and governed-infinitive flagging.
"""

from __future__ import annotations

import json
import re
from typing import Any, Callable

import conjugator  # noqa: E402  (kept: used by _fill_conjugation_answers)

QUIZ_SCHEMA_VERSION = 2
_LETTERS = ["A", "B", "C", "D"]

# An auxiliary immediately before the blank means the blank is the MAIN verb's
# participle ("ho ___ (smettere) di fumare" -> "smesso"), never a governed
# infinitive. Includes present (passato prossimo) and imperfect (trapassato)
# forms of essere/avere.
_AUX_BEFORE = {
    "ho",
    "hai",
    "ha",
    "abbiamo",
    "avete",
    "hanno",
    "sono",
    "sei",
    "è",
    "e'",
    "siamo",
    "siete",
    "avevo",
    "avevi",
    "aveva",
    "avevamo",
    "avevate",
    "avevano",
    "ero",
    "eri",
    "era",
    "eravamo",
    "eravate",
    "erano",
}
# A preposition or modal immediately before the blank governs an INFINITIVE
# ("ha smesso di ___ (fumare)" -> "fumare"; "voglio ___ (andare)" -> "andare";
# "vorrei ___ (correre)" -> "correre"). Includes present AND conditional modal
# forms (the conditional ones, e.g. "vorrei", caused "Vorrei correrò" in review).
_INF_GOVERNOR_BEFORE = {
    "di",
    "a",
    "da",
    "per",
    "senza",
    "voglio",
    "vuoi",
    "vuole",
    "vogliamo",
    "volete",
    "vogliono",
    "vorrei",
    "vorresti",
    "vorrebbe",
    "vorremmo",
    "vorreste",
    "vorrebbero",
    "devo",
    "devi",
    "deve",
    "dobbiamo",
    "dovete",
    "devono",
    "dovrei",
    "dovresti",
    "dovrebbe",
    "dovremmo",
    "dovreste",
    "dovrebbero",
    "posso",
    "puoi",
    "può",
    "possiamo",
    "potete",
    "possono",
    "potrei",
    "potresti",
    "potrebbe",
    "potremmo",
    "potreste",
    "potrebbero",
    "so",
    "sai",
    "sa",
    "sappiamo",
    "sapete",
    "sanno",
}

# Phrases that grammatically force the SUBJUNCTIVE in the clause that follows.
# If the learner hasn't selected a congiuntivo tense, the deterministic
# conjugator can only emit an indicative/future form, yielding wrong Italian
# ("Penso che andrò" instead of "Penso che vada"). Such a slot is rejected so
# the generator regenerates a cleaner sentence rather than ship the error.
_CONGIUNTIVO_TRIGGERS = (
    "penso che",
    "credo che",
    "pensa che",
    "crede che",
    "pensano che",
    "credono che",
    "spero che",
    "speriamo che",
    "spera che",
    "voglio che",
    "vuole che",
    "bisogna che",
    "è possibile che",
    "e' possibile che",
    "è probabile che",
    "e' probabile che",
    "sebbene",
    "benché",
    "benche",
    "affinché",
    "affinche",
    "prima che",
    "nonostante",
    "purché",
    "purche",
    "a meno che",
    "senza che",
)


def _last_token(text: str) -> str:
    """Lowercased final word of ``text`` (the token right before the blank)."""
    tokens = re.findall(r"[A-Za-zàèéìòùÀÈÉÌÒÙ']+", text or "")
    return tokens[-1].lower() if tokens else ""


def _forces_congiuntivo(before: str) -> bool:
    """True when ``before`` contains a phrase that requires the subjunctive."""
    haystack = " " + " ".join((before or "").lower().split()) + " "
    return any(f" {trig} " in haystack for trig in _CONGIUNTIVO_TRIGGERS)


class QuizGenerationError(Exception):
    """Raised when the model output cannot be turned into a valid quiz."""


def validate_structure(quiz: Any) -> list[str]:
    """Structural checks only (no grammar). Empty list means structurally valid."""
    problems: list[str] = []
    if not isinstance(quiz, dict):
        return ["quiz must be an object"]
    comprehension = quiz.get("comprehension") or []
    conjugation = quiz.get("conjugation") or []
    analysis = quiz.get("analysis") or []

    if not comprehension:
        problems.append("missing comprehension exercises")
    if not conjugation:
        problems.append("missing conjugation exercises")
    if not analysis:
        problems.append("missing analysis exercises")

    for kind, items in (("comprehension", comprehension), ("analysis", analysis)):
        for i, item in enumerate(items, start=1):
            if not isinstance(item, dict):
                problems.append(f"{kind} #{i} must be an object")
                continue
            options = item.get("options") or []
            answer = str(item.get("answer", "")).strip().upper()
            if len(options) != 4:
                problems.append(f"{kind} #{i} must have 4 options")
            if answer not in _LETTERS:
                problems.append(f"{kind} #{i} answer must be one of A-D")

    for i, item in enumerate(conjugation, start=1):
        if not isinstance(item, dict):
            problems.append(f"conjugation #{i} must be an object")
            continue
        if not str(item.get("infinitive", "")).strip():
            problems.append(f"conjugation #{i} missing infinitive prompt")
        if not str(item.get("answer", "")).strip():
            problems.append(f"conjugation #{i} missing answer")
    return problems


def _render_mc_block(title: str, items: list[dict[str, Any]]) -> str:
    lines = [f"## {title}", ""]
    for i, item in enumerate(items, start=1):
        lines.append(f"{i}. {item.get('q', '').strip()}")
        for letter, opt in zip(_LETTERS, item.get("options") or []):
            lines.append(f"   {letter}) {str(opt).strip()}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _inline_hint_value(value: Any) -> str:
    return "" if value is None else " ".join(str(value).split())


def _derive_conjugation_slot_flags(item: dict[str, Any]) -> tuple[bool, bool]:
    """Return ``(governed, aux_in_sentence)`` from the local sentence context."""
    # The token right before the blank decides governed-vs-participle far more
    # reliably than the model's boolean. Fall back to the model's flags only
    # when the preceding token is neither an auxiliary nor an infinitive governor.
    last = _last_token(str(item.get("before", "")))
    if last in _AUX_BEFORE:
        return False, True
    if last in _INF_GOVERNOR_BEFORE:
        return True, False
    return bool(item.get("governed")), bool(item.get("aux_in_sentence"))


def render_exercises_md(title: str, quiz: dict[str, Any]) -> str:
    parts = [f"# Esercizi - Lezione: {title}", ""]
    parts.append(_render_mc_block("Esercizio 1: Comprensione", quiz.get("comprehension") or []))
    parts.append("")
    conj_lines = ["## Esercizio 2: Vocabolario e Grammatica", ""]
    for i, item in enumerate(quiz.get("conjugation") or [], start=1):
        before = str(item.get("before", "")).strip()
        after = str(item.get("after", "")).strip()
        infinitive = str(item.get("infinitive", "")).strip()
        sentence = f"{before} _____ ({infinitive}) {after}".strip()
        conj_lines.append(f"{i}. {sentence}")
        hint = _conjugation_hint(item)
        if hint:
            conj_lines.append(f"   Hint: {hint}")
        conj_lines.append("")
    parts.append("\n".join(conj_lines).rstrip() + "\n")
    parts.append("")
    parts.append(_render_mc_block("Esercizio 3: Analisi", quiz.get("analysis") or []))
    return "\n".join(parts).rstrip() + "\n"


def _conjugation_hint(item: dict[str, Any]) -> str:
    governed, aux_in_sentence = _derive_conjugation_slot_flags(item)
    if governed:
        return "infinitive governed by the preceding verb"

    parts = []
    tense = _inline_hint_value(item.get("tense", "")).lower()
    person = _inline_hint_value(item.get("person", "")).lower()
    if tense:
        parts.append(f"tense: {tense}")
    if person:
        parts.append(f"person: {person}")
    if aux_in_sentence:
        parts.append("blank: participle only")
    return " · ".join(parts)


def render_answers_md(title: str, quiz: dict[str, Any]) -> str:
    parts = [f"# Risposte - Lezione: {title}", ""]

    def answer_block(heading: str, items: list[dict[str, Any]], letters: bool) -> str:
        lines = [f"## {heading}", ""]
        for i, item in enumerate(items, start=1):
            value = str(item.get("answer", "")).strip()
            lines.append(f"{i}. {value.upper() if letters else value}")
        return "\n".join(lines).rstrip() + "\n"

    parts.append(answer_block("Esercizio 1: Comprensione", quiz.get("comprehension") or [], True))
    parts.append("")
    parts.append(
        answer_block("Esercizio 2: Vocabolario e Grammatica", quiz.get("conjugation") or [], False)
    )
    parts.append("")
    parts.append(answer_block("Esercizio 3: Analisi", quiz.get("analysis") or [], True))
    return "\n".join(parts).rstrip() + "\n"


def _transcript_from_dialogue(dialogue: list[dict[str, Any]]) -> str:
    lines = []
    for line in dialogue:
        speaker = line.get("speaker", "")
        text = line.get("spoken_text") or line.get("text") or line.get("display_text") or ""
        lines.append(f"{speaker}: {text}".strip(": ").strip())
    return "\n".join(lines)


def _generation_prompt(title: str, transcript: str, enabled_tenses: list[str]) -> str:
    tenses = ", ".join(enabled_tenses) if enabled_tenses else "passato prossimo, imperfetto"
    return (
        "You write Italian B1 lesson quizzes. Using ONLY the dialogue below, return a JSON "
        "object with keys 'comprehension' (5 items), 'conjugation' (5 items), 'analysis' "
        "(2-4 items).\n"
        '- comprehension/analysis item: {"q": str, "options": [4 strings], "answer": '
        '"A|B|C|D"} about THIS dialogue.\n'
        '- conjugation item: {"before": str, "infinitive": str, "after": str, '
        '"tense": str, "person": str, "number": str, "gender": str, '
        '"governed": bool, "aux_in_sentence": bool, "answer": str}. The blank sits '
        "between 'before' and 'after'. DESCRIBE the slot precisely; the answer is computed "
        "deterministically from your fields:\n"
        f"  * 'tense': the intended tense, one of [{tenses}].\n"
        "  * 'person': the subject pronoun of the blanked verb (io|tu|lui|lei|noi|voi|loro); "
        "'number': s|p; 'gender': m|f (the subject's).\n"
        "  * 'governed': true when the blank is an INFINITIVE governed by a preceding modal "
        "(voglio/devo/posso ___) or verb+preposition ('ha smesso di ___', 'comincia a ___').\n"
        "  * 'aux_in_sentence': true when a passato-prossimo/trapassato auxiliary "
        "(ho/hai/ha/abbiamo/avete/hanno/sono/sei/è/siamo/siete) already appears in 'before', "
        "so the blank is ONLY the participle (e.g. 'Marco ha ___ (smettere)').\n"
        "  * 'answer': your best-guess form (used only as a fallback).\n"
        f"Lesson title: {title}\n\nDIALOGUE:\n{transcript}"
    )


def _fill_conjugation_answers(quiz: dict[str, Any], enabled_tenses: list[str]) -> list[str]:
    """Set each conjugation 'answer' to a deterministically verified form.

    No fallback to the model's guess: every shipped answer must be either a
    governed infinitive or a conjugator-derived form in one of the SELECTED
    tenses. Returns a list of problems; a non-empty list means this generation
    attempt must be retried rather than shipping an unverified answer.
    """
    allowed = {t.strip().lower() for t in (enabled_tenses or [])}
    problems: list[str] = []
    for i, item in enumerate(quiz.get("conjugation") or [], start=1):
        if not isinstance(item, dict):
            continue
        infinitive = str(item.get("infinitive", "")).strip()

        governed, aux_in_sentence = _derive_conjugation_slot_flags(item)

        if governed:
            if infinitive:
                item["answer"] = infinitive.lower()
            else:
                problems.append(f"conjugation #{i}: governed slot missing infinitive")
            continue
        tense = str(item.get("tense", "")).strip().lower()
        if _forces_congiuntivo(item.get("before", "")) and not tense.startswith("congiuntivo"):
            # Subjunctive context but a non-subjunctive tense -> the conjugator
            # would emit wrong Italian. Reject so a cleaner sentence is generated.
            problems.append(
                f"conjugation #{i}: subjunctive context requires congiuntivo, got {tense!r}"
            )
            continue
        if allowed and tense not in allowed:
            problems.append(f"conjugation #{i}: tense {tense!r} not in selected tenses")
            continue
        computed = conjugator.conjugate_answer(
            infinitive,
            tense,
            person=str(item.get("person", "lui")),
            number=item.get("number"),
            gender=str(item.get("gender", "m")),
            governed=False,
            aux_in_sentence=aux_in_sentence,
        )
        if computed:
            item["answer"] = computed
        else:
            problems.append(f"conjugation #{i}: could not conjugate {infinitive!r} in {tense!r}")
    return problems


def generate_quiz(
    title: str,
    dialogue: list[dict[str, Any]],
    enabled_tenses: list[str],
    *,
    call_llm: Callable[[str], str] | None = None,
    max_attempts: int = 3,
) -> dict[str, Any]:
    """Generate the quiz and return schema version plus exercise/answer markdown.

    The LLM describes each conjugation slot (verb, tense, person, number, gender,
    governed?, aux_in_sentence?); the deterministic conjugator then computes the
    correct answer, so morphology is guaranteed rather than hallucinated.
    ``call_llm`` takes a prompt and returns a JSON string; defaults to the OpenAI
    Responses API.
    """
    call = call_llm or _default_call_llm
    transcript = _transcript_from_dialogue(dialogue)
    gen_prompt = _generation_prompt(title, transcript, enabled_tenses)

    last_problems: list[str] = []
    for _ in range(max(1, max_attempts)):
        quiz = _parse_json(call(gen_prompt))
        if quiz is None:
            last_problems = ["invalid JSON from model"]
            continue
        last_problems = validate_structure(quiz)
        if last_problems:
            continue
        last_problems = _fill_conjugation_answers(quiz, enabled_tenses)
        if last_problems:
            continue
        return {
            "schema_version": QUIZ_SCHEMA_VERSION,
            "exercises": render_exercises_md(title, quiz),
            "answers": render_answers_md(title, quiz),
        }
    raise QuizGenerationError("; ".join(last_problems) or "quiz generation failed")


def _parse_json(raw: str) -> dict[str, Any] | None:
    try:
        value = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return None
    return value if isinstance(value, dict) else None


def _default_call_llm(prompt: str) -> str:
    from openai import OpenAI

    client = OpenAI()
    response = client.responses.create(
        model="gpt-4o",
        instructions="Return only a single valid JSON object. No markdown, no commentary.",
        input=prompt,
        text={"format": {"type": "json_object"}},
    )
    return response.output_text
