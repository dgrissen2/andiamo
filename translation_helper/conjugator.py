"""Deterministic Italian conjugation for quiz answers (backed by verbecc).

The LLM decides *what* a blank needs (verb, tense, person, number, gender, and
whether the slot is a governed infinitive or already has its auxiliary in the
sentence); this module produces the morphologically correct *form*, so answers
like ``smettere -> smesso`` and ``andare -> e' andata`` are guaranteed rather
than hallucinated. Covers exactly the app's enabled tenses, including the
compound "helper" tenses with essere/avere selection and participle agreement.
"""

from __future__ import annotations

import threading

# App tense name -> (verbecc mood, verbecc tense, is_compound)
_TENSE_MAP: dict[str, tuple[str, str, bool]] = {
    "presente": ("indicativo", "presente", False),
    "passato prossimo": ("indicativo", "passato-prossimo", True),
    "imperfetto": ("indicativo", "imperfetto", False),
    "futuro semplice": ("indicativo", "futuro", False),
    "condizionale presente": ("condizionale", "presente", False),
    "trapassato prossimo": ("indicativo", "trapassato-prossimo", True),
    "imperativo": ("imperativo", "affermativo", False),
    "congiuntivo presente": ("congiuntivo", "presente", False),
    "congiuntivo imperfetto": ("congiuntivo", "imperfetto", False),
}

_PRONOUNS = {"io", "tu", "lui", "lei", "noi", "voi", "loro", "egli", "ella", "essi", "esse"}
_PERSON_BY_PRONOUN = {
    "io": ("1", "s"), "tu": ("2", "s"), "lui": ("3", "s"), "lei": ("3", "s"),
    "noi": ("1", "p"), "voi": ("2", "p"), "loro": ("3", "p"),
}

_lock = threading.Lock()
_conjugator = None


def _get_conjugator():
    global _conjugator
    if _conjugator is None:
        with _lock:
            if _conjugator is None:
                from verbecc import CompleteConjugator

                _conjugator = CompleteConjugator("it")
    return _conjugator


def supported_tenses() -> set[str]:
    return set(_TENSE_MAP)


def normalize_person(person: str | None) -> tuple[str, str] | None:
    """Map a pronoun or '1s'/'3p' style person to (person_digit, number)."""
    if not person:
        return None
    p = str(person).strip().lower()
    if p in _PERSON_BY_PRONOUN:
        return _PERSON_BY_PRONOUN[p]
    digit = p[0] if p and p[0] in "123" else None
    number = "p" if "p" in p else "s"
    return (digit, number) if digit else None


def _strip_lead(form: str) -> str:
    """Drop the leading subordinator/pronoun verbecc prepends (e.g. 'che io faccia')."""
    tokens = form.split()
    while tokens and (tokens[0].lower() == "che" or tokens[0].lower() in _PRONOUNS):
        tokens.pop(0)
    return " ".join(tokens)


def _mood_tense_items(infinitive: str, mood: str, tense: str) -> list[dict] | None:
    try:
        moods = _get_conjugator().conjugate(infinitive).get_data()["moods"]
        return moods[mood][tense]
    except Exception:
        return None


def _participle(infinitive: str, number: str, gender: str) -> str | None:
    items = _mood_tense_items(infinitive, "participio", "participio-passato")
    if not items:
        return None
    return _select_form(items, person=None, number=number, gender=gender)


def _select_form(items: list[dict], person: str | None, number: str, gender: str) -> str | None:
    def ok(it, attr, want):
        val = it.get(attr)
        val = getattr(val, "value", val)
        return want is None or val is None or str(val) == want

    # Prefer an exact person/number/gender match, then relax gender, then number.
    for require_gender in (True, False):
        for it in items:
            if person is not None and not ok(it, "p", person):
                continue
            if not ok(it, "n", number):
                continue
            if require_gender and not ok(it, "g", gender):
                continue
            forms = it.get("c") or []
            if forms:
                return _strip_lead(forms[0])
    return None


def conjugate_answer(
    infinitive: str,
    app_tense: str,
    *,
    person: str = "lui",
    number: str | None = None,
    gender: str = "m",
    governed: bool = False,
    aux_in_sentence: bool = False,
) -> str | None:
    """Return the correct Italian form for a quiz blank, or None if not derivable.

    - governed slot -> the infinitive itself.
    - simple tense -> the conjugated finite form (pronoun stripped).
    - compound tense -> full ``ha smesso`` / ``e' andata`` form, or just the agreed
      participle when the auxiliary is already in the sentence.
    """
    inf = (infinitive or "").strip().lower()
    if not inf:
        return None
    if governed:
        return inf

    mapped = _TENSE_MAP.get((app_tense or "").strip().lower())
    if not mapped:
        return None
    mood, tense, is_compound = mapped

    pn = normalize_person(person)
    p_digit, p_number = pn if pn else ("3", "s")
    num = (number or p_number or "s").lower()
    num = "p" if num.startswith("p") else "s"
    gen = "f" if str(gender).lower().startswith("f") else "m"

    if is_compound and aux_in_sentence:
        return _participle(inf, num, gen)

    items = _mood_tense_items(inf, mood, tense)
    if not items:
        return None
    return _select_form(items, person=p_digit, number=num, gender=gen)
