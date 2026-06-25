"""Deterministic core for conjugation *produce* mode.

No LLM calls, no SRS writes — pure, unit-testable logic shared by the
``/review/production/conjugation`` endpoint and (mirrored in JS) the app's local
grader:

* the person model and legal ``(tense, person)`` cell rules,
* seeded, distinct, error-prone-weighted person assignment per verb,
* the ``accepted_forms`` builder (canonical + accent/elision/gender variants),
* a reference hybrid grader (``classify_attempt``) that returns a grade plus a
  near-miss reason/hint. The app reimplements this; keeping a Python reference
  pins the contract and lets us test it deterministically.

Design note: the produce mode deliberately does NOT advance the production SRS
(read-only selection only), so nothing here touches scheduling state.
"""

from __future__ import annotations

import hashlib
import random
import re
import unicodedata

# ── Person model ──────────────────────────────────────────────────────────────
# Label shown in the conjugation hint, plus grammatical number. "lui/lei" stands
# in for any 3rd-person-singular subject the sentence may actually use.
PRODUCE_PERSONS: list[tuple[str, str]] = [
    ("io", "sing"),
    ("tu", "sing"),
    ("lui/lei", "sing"),
    ("noi", "plur"),
    ("voi", "plur"),
    ("loro", "plur"),
]
PRODUCE_PERSON_LABELS: list[str] = [label for label, _ in PRODUCE_PERSONS]
_PERSON_NUMBER: dict[str, str] = {label: number for label, number in PRODUCE_PERSONS}

# Error-prone cells to over-sample (irregular stems / stress shifts cluster here).
_HARD_PERSONS: frozenset[str] = frozenset({"noi", "voi", "loro"})

_PROCLITICS: frozenset[str] = frozenset(
    {"mi", "ti", "si", "ci", "vi", "lo", "la", "li", "le", "ne", "gli"}
)
_REFLEXIVE_INFINITIVE_RE = re.compile(r"^[a-zàèéìòù]+(?:arsi|ersi|irsi)$", re.IGNORECASE)
_ELIDABLE_PROCLITICS: frozenset[str] = frozenset({"mi", "ti", "si", "ci", "vi", "lo", "la"})
_VOWEL_RE = re.compile(r"^[aeiouàèéìòù]", re.IGNORECASE)
_PARTICIPLE_RE = re.compile(r"(at|ut|it)[oaie]$")
# Auxiliaries across the produce tenses: present (passato prossimo) AND imperfect
# (trapassato prossimo). Without the imperfect forms, "ero andato/andata" would not
# be recognized as an essere-compound and its gender agreement would be lost.
_AVERE_AUX: frozenset[str] = frozenset({
    "ho", "hai", "ha", "abbiamo", "avete", "hanno",
    "avevo", "avevi", "aveva", "avevamo", "avevate", "avevano",
})
_ESSERE_AUX: frozenset[str] = frozenset({
    "sono", "sei", "è", "siamo", "siete",
    "ero", "eri", "era", "eravamo", "eravate", "erano",
})


# Defective / impersonal verbs that lack a full person paradigm — excluded from
# produce selection so we never ask for an impossible person (e.g. "io piovo").
PRODUCE_EXCLUDED_VERBS: frozenset[str] = frozenset(
    {"piovere", "nevicare", "grandinare", "tuonare", "urgere", "bisognare", "occorrere"}
)

# Verbs that take a THING as subject and read as nonsense in 1st/2nd person
# ("noi accadiamo"): kept in produce but restricted to 3rd person (lui/lei, loro).
IMPERSONAL_THIRD_PERSON_VERBS: frozenset[str] = frozenset(
    {"accadere", "succedere", "capitare", "bastare", "avvenire", "risultare"}
)
THIRD_PERSON_LABELS: list[str] = ["lui/lei", "loro"]

_THING_SUBJECT_FRAMES: dict[str, dict[str, str]] = {
    "accadere": {
        "sing_subject_it": "un evento inaspettato",
        "plur_subject_it": "alcuni eventi inaspettati",
        "tail_it": "durante la riunione",
        "sing_subject_en": "an unexpected event",
        "plur_subject_en": "some unexpected events",
        "base_en": "happen",
        "third_en": "happens",
        "pastpart_en": "happened",
        "rest_en": "during the meeting",
    },
    "succedere": {
        "sing_subject_it": "un evento inaspettato",
        "plur_subject_it": "alcuni eventi inaspettati",
        "tail_it": "durante la riunione",
        "sing_subject_en": "an unexpected event",
        "plur_subject_en": "some unexpected events",
        "base_en": "happen",
        "third_en": "happens",
        "pastpart_en": "happened",
        "rest_en": "during the meeting",
    },
    "capitare": {
        "sing_subject_it": "un imprevisto",
        "plur_subject_it": "alcuni imprevisti",
        "tail_it": "durante la riunione",
        "sing_subject_en": "an unexpected problem",
        "plur_subject_en": "some unexpected problems",
        "base_en": "happen",
        "third_en": "happens",
        "pastpart_en": "happened",
        "rest_en": "during the meeting",
    },
    "avvenire": {
        "sing_subject_it": "un cambiamento importante",
        "plur_subject_it": "alcuni cambiamenti importanti",
        "tail_it": "durante la riunione",
        "sing_subject_en": "an important change",
        "plur_subject_en": "some important changes",
        "base_en": "happen",
        "third_en": "happens",
        "pastpart_en": "happened",
        "rest_en": "during the meeting",
    },
    "bastare": {
        "sing_subject_it": "un documento",
        "plur_subject_it": "due documenti",
        "tail_it": "per la pratica",
        "sing_subject_en": "one document",
        "plur_subject_en": "two documents",
        "base_en": "be enough",
        "third_en": "is enough",
        "pastpart_en": "been enough",
        "rest_en": "for the application",
    },
    "risultare": {
        "sing_subject_it": "il risultato",
        "plur_subject_it": "i risultati",
        "sing_tail_it": "chiaro alla fine",
        "plur_tail_it": "chiari alla fine",
        "sing_subject_en": "the result",
        "plur_subject_en": "the results",
        "base_en": "be clear",
        "third_en": "is clear",
        "pastpart_en": "been clear",
        "rest_en": "in the end",
    },
}


def persons_for_verb(canonical_key: str) -> list[str] | None:
    """Person labels eligible for a verb: 3rd-person only for impersonal verbs, else all."""
    if str(canonical_key or "").strip().casefold() in IMPERSONAL_THIRD_PERSON_VERBS:
        return list(THIRD_PERSON_LABELS)
    return None  # None -> assign_person_cells uses the full PRODUCE_PERSON_LABELS


def thing_subject_frame(canonical_key: str, person: str) -> dict[str, str] | None:
    """Noun-subject frame for verbs where personal pronouns produce nonsense.

    Example: ``accadere`` should drill "un evento accadrebbe", not
    "loro accadrebbero qualcosa".
    """
    spec = _THING_SUBJECT_FRAMES.get(str(canonical_key or "").strip().casefold())
    if not spec or person not in THIRD_PERSON_LABELS:
        return None
    prefix = "plur" if person == "loro" else "sing"
    return {
        "subject_it": spec[f"{prefix}_subject_it"],
        "tail_it": spec.get(f"{prefix}_tail_it") or spec["tail_it"],
        "subject_en": spec[f"{prefix}_subject_en"],
        "base_en": spec["base_en"],
        "third_en": spec["third_en"],
        "pastpart_en": spec["pastpart_en"],
        "rest_en": spec["rest_en"],
    }


# ── Per-cell English cue (tense + person aware) ───────────────────────────────
_EN_SUBJECT: dict[str, str] = {
    "io": "I", "tu": "you", "lui/lei": "he", "noi": "we", "voi": "you", "loro": "they",
}


def english_for_cell(en: object, tense: str, person: str) -> str | None:
    """Build the English cue for one (tense, person) cell from the LLM-provided English
    verb forms ``en = {base, third, pastpart, rest}``. Returns None if ``en`` is missing
    or malformed (caller falls back to the subjectless base gloss).

    base="rush" -> "they would rush to the neighbor's aid" for (condizionale presente, loro).
    """
    if not isinstance(en, dict):
        return None
    base = str(en.get("base") or "").strip()
    if not base:
        return None
    third = str(en.get("third") or "").strip() or (base + "s")
    pastpart = str(en.get("pastpart") or "").strip() or (base + "ed")
    rest = str(en.get("rest") or "").strip()
    subj = _EN_SUBJECT.get(person, "they")
    is3sg = person == "lui/lei"
    vp = _english_verb_phrase(base, third, pastpart, tense, is3sg=is3sg)
    if vp is None:
        return None
    sentence = f"{subj} {vp}" + (f" {rest}" if rest else "")
    return sentence[:1].upper() + sentence[1:]


def english_for_thing_subject_cell(frame: dict[str, str], tense: str, person: str) -> str | None:
    """English cue for noun-subject verbs such as accadere/succedere/capitare."""
    subject = str(frame.get("subject_en") or "").strip()
    base = str(frame.get("base_en") or "").strip()
    third = str(frame.get("third_en") or "").strip()
    pastpart = str(frame.get("pastpart_en") or "").strip()
    rest = str(frame.get("rest_en") or "").strip()
    if not (subject and base and third and pastpart):
        return None
    vp = _english_verb_phrase(base, third, pastpart, tense, is3sg=(person != "loro"))
    if vp is None:
        return None
    sentence = f"{subject} {vp}" + (f" {rest}" if rest else "")
    return sentence[:1].upper() + sentence[1:]


def produce_verb_rng(seed: int, key: str, *parts: str) -> random.Random:
    """Stable per-(verb[, cell]) RNG; independent of PYTHONHASHSEED."""
    raw = ":".join([str(seed), key, *parts]).encode("utf-8")
    return random.Random(int.from_bytes(hashlib.md5(raw).digest()[:8], "big"))


# Produce sentences target ~6-8 visible words (the hidden verb, incl. a compound
# aux+participle, counts as one chip). Allow 5-9 to absorb per-person/compound
# variance on a shared frame; out-of-window cells are skipped (verbecc owns the
# form, nothing to retry).
PRODUCE_MIN_WORDS = 5
PRODUCE_MAX_WORDS = 9

_FAST_PRODUCE_FRAMES: dict[str, tuple[str, str]] = {
    "avere": ("{SUBJ} {VERB} tempo libero ogni settimana", "have free time every week"),
    "essere": ("{SUBJ} {VERB} qui ogni settimana", "be here every week"),
    "stare": ("{SUBJ} {VERB} qui ogni settimana", "stay here every week"),
    "fare": ("{SUBJ} {VERB} pratica ogni settimana", "practice every week"),
    "dare": ("{SUBJ} {VERB} aiuto ogni settimana", "give help every week"),
    "dire": ("{SUBJ} {VERB} la risposta ogni settimana", "say the answer every week"),
    "andare": ("{SUBJ} {VERB} via ogni settimana", "go away every week"),
    "venire": ("{SUBJ} {VERB} qui ogni settimana", "come here every week"),
    "arrivare": ("{SUBJ} {VERB} qui ogni settimana", "arrive here every week"),
    "partire": ("{SUBJ} {VERB} presto ogni settimana", "leave early every week"),
    "tornare": ("{SUBJ} {VERB} qui ogni settimana", "return here every week"),
    "uscire": ("{SUBJ} {VERB} presto ogni settimana", "go out early every week"),
    "entrare": ("{SUBJ} {VERB} subito ogni settimana", "enter right away every week"),
    "potere": (
        "{SUBJ} {VERB} rispondere bene ogni settimana",
        "be able to answer well every week",
    ),
    "volere": ("{SUBJ} {VERB} rispondere bene ogni settimana", "want to answer well every week"),
    "dovere": ("{SUBJ} {VERB} rispondere bene ogni settimana", "have to answer well every week"),
    "sapere": (
        "{SUBJ} {VERB} rispondere bene ogni settimana",
        "know how to answer well every week",
    ),
}


_FAST_PRODUCE_EN: dict[str, dict[str, str]] = {
    "avere": {"base": "have", "third": "has", "pastpart": "had", "rest": "free time every week"},
    "essere": {"base": "be", "third": "is", "pastpart": "been", "rest": "here every week"},
    "stare": {"base": "stay", "third": "stays", "pastpart": "stayed", "rest": "here every week"},
    "fare": {
        "base": "practice",
        "third": "practices",
        "pastpart": "practiced",
        "rest": "every week",
    },
    "dare": {"base": "give", "third": "gives", "pastpart": "given", "rest": "help every week"},
    "dire": {"base": "say", "third": "says", "pastpart": "said", "rest": "the answer every week"},
    "andare": {"base": "go", "third": "goes", "pastpart": "gone", "rest": "away every week"},
    "venire": {"base": "come", "third": "comes", "pastpart": "come", "rest": "here every week"},
    "arrivare": {
        "base": "arrive",
        "third": "arrives",
        "pastpart": "arrived",
        "rest": "here every week",
    },
    "partire": {"base": "leave", "third": "leaves", "pastpart": "left", "rest": "early every week"},
    "tornare": {
        "base": "return",
        "third": "returns",
        "pastpart": "returned",
        "rest": "here every week",
    },
    "uscire": {"base": "go", "third": "goes", "pastpart": "gone", "rest": "out early every week"},
    "entrare": {
        "base": "enter",
        "third": "enters",
        "pastpart": "entered",
        "rest": "right away every week",
    },
    "potere": {
        "base": "be able to answer well",
        "third": "is able to answer well",
        "pastpart": "been able to answer well",
        "rest": "every week",
    },
    "volere": {
        "base": "want to answer well",
        "third": "wants to answer well",
        "pastpart": "wanted to answer well",
        "rest": "every week",
    },
    "dovere": {
        "base": "have to answer well",
        "third": "has to answer well",
        "pastpart": "had to answer well",
        "rest": "every week",
    },
    "sapere": {
        "base": "know how to answer well",
        "third": "knows how to answer well",
        "pastpart": "known how to answer well",
        "rest": "every week",
    },
}

_EN_THIRD_OVERRIDES: dict[str, str] = {
    "be": "is",
    "do": "does",
    "go": "goes",
    "have": "has",
}
_EN_PASTPART_OVERRIDES: dict[str, str] = {
    "be": "been",
    "come": "come",
    "do": "done",
    "give": "given",
    "go": "gone",
    "have": "had",
    "know": "known",
    "leave": "left",
    "make": "made",
    "run": "run",
    "say": "said",
    "see": "seen",
    "speak": "spoken",
    "take": "taken",
    "write": "written",
}


def _is_reflexive_infinitive_key(key: str) -> bool:
    return bool(_REFLEXIVE_INFINITIVE_RE.fullmatch((key or "").strip().casefold()))


def _english_base_from_translation(translation: object) -> str:
    text = str(translation or "").strip().casefold()
    if not text:
        return ""
    text = re.sub(r"\([^)]*\)", " ", text)
    text = text.replace("/", ",").replace(";", ",")
    for part in text.split(","):
        phrase = part.strip(" .")
        for prefix in ("to ", "they ", "he ", "she ", "it ", "we ", "you ", "i "):
            if phrase.startswith(prefix):
                phrase = phrase[len(prefix):].strip()
                break
        if re.fullmatch(r"[a-z][a-z '\-]*", phrase):
            return phrase
    return ""


def _inflect_en_verb_word(base: str, *, third: bool) -> str:
    word = str(base or "").strip().casefold()
    if not word:
        return ""
    if third and word in _EN_THIRD_OVERRIDES:
        return _EN_THIRD_OVERRIDES[word]
    if not third and word in _EN_PASTPART_OVERRIDES:
        return _EN_PASTPART_OVERRIDES[word]
    if third:
        if re.search(r"[^aeiou]y$", word):
            return word[:-1] + "ies"
        if re.search(r"(s|sh|ch|x|z|o)$", word):
            return word + "es"
        return word + "s"
    if word.endswith("e"):
        return word + "d"
    if re.search(r"[^aeiou]y$", word):
        return word[:-1] + "ied"
    return word + "ed"


def _inflect_en_phrase(base: str, *, third: bool) -> str:
    first, _, rest = str(base or "").strip().partition(" ")
    inflected = _inflect_en_verb_word(first, third=third)
    return f"{inflected} {rest}".strip()


def fast_produce_en_forms(
    infinitive: str,
    *,
    translation: object = None,
    rest: str = "well every week",
) -> dict[str, str]:
    """English verb forms for deterministic produce cards.

    Hand-authored fast frames get precise English. Generic fallback frames derive
    their verb phrase from the SRS gloss so unknown verbs do not all say
    "do it well every week".
    """
    key = str(infinitive or "").strip().casefold()
    if key in _FAST_PRODUCE_EN:
        return dict(_FAST_PRODUCE_EN[key])
    base = _english_base_from_translation(translation)
    if not base:
        base = "get ready" if _is_reflexive_infinitive_key(key) else "do it"
    return {
        "base": base,
        "third": _inflect_en_phrase(base, third=True),
        "pastpart": _inflect_en_phrase(base, third=False),
        "rest": rest,
    }


def fast_produce_translation(
    infinitive: str,
    tense: str,
    person: str,
    *,
    translation: object = None,
    rest: str = "well every week",
) -> str:
    en = fast_produce_en_forms(infinitive, translation=translation, rest=rest)
    return english_for_cell(en, tense, person) or ""


def fast_produce_frame_for_verb(infinitive: str) -> tuple[str, str]:
    """Small deterministic frame set for instant conjugation drills.

    The fast mode drills morphology, not bespoke sentence generation. These frames
    are deliberately tense-neutral so the same card works across the app's produce
    tense set without any LLM call.
    """
    key = str(infinitive or "").strip().casefold()
    if key in _FAST_PRODUCE_FRAMES:
        return _FAST_PRODUCE_FRAMES[key]
    if _is_reflexive_infinitive_key(key):
        return "{SUBJ} {VERB} lentamente ogni settimana", "get ready slowly every week"
    return "{SUBJ} {VERB} bene ogni settimana", "do it well every week"


def fast_produce_cue(infinitive: str, tense: str, person: str, frame_en: str) -> str:
    return fast_produce_translation(infinitive, tense, person) or str(frame_en or "")


def fast_produce_rest_for_frame(infinitive: str) -> str:
    key = str(infinitive or "").strip().casefold()
    return "slowly every week" if _is_reflexive_infinitive_key(key) else "well every week"


def thing_subject_produce_surface(
    infinitive: str,
    tense: str,
    person: str,
    form: str,
) -> tuple[str, str, str] | None:
    frame = thing_subject_frame(infinitive, person)
    if frame is None:
        return None
    subject = str(frame["subject_it"])
    tail = str(frame["tail_it"])
    sentence = f"{subject} {form} {tail}".strip()
    translation = english_for_thing_subject_cell(frame, tense, person)
    return sentence, translation or "", subject


def _english_verb_phrase(
    base: str,
    third: str,
    pastpart: str,
    tense: str,
    *,
    is3sg: bool,
) -> str | None:
    t = str(tense or "").strip().casefold()
    if t == "presente":
        return third if is3sg else base
    elif t == "passato prossimo":
        return ("has " if is3sg else "have ") + pastpart
    elif t == "imperfetto":
        return "used to " + base
    elif t == "futuro semplice":
        return "will " + base
    elif t == "condizionale presente":
        return "would " + base
    elif t == "trapassato prossimo":
        return "had " + pastpart
    return None


def validate_produce_tenses(
    values, known_tenses, *, min_n: int = 2, max_n: int = 5
) -> tuple[list[str], list[str], str | None]:
    """Validate the produce tense set: 2–5 known tenses, deduped.

    Returns ``(tenses, rejected, error)``. ``error`` is non-None (and tenses
    empty) when fewer than ``min_n`` known tenses are supplied. More than
    ``max_n`` are clamped to the first ``max_n``. Unlike the recognition
    normalizer, this NEVER silently substitutes a default set.
    """
    if not isinstance(values, list):
        return [], [], "tenses must be a list of 2-5 known tense labels"
    known_by_fold = {str(k).strip().casefold(): k for k in known_tenses}
    tenses: list[str] = []
    rejected: list[str] = []
    for raw in values:
        text = str(raw or "").strip()
        canon = known_by_fold.get(text.casefold())
        if canon and canon not in tenses:
            tenses.append(canon)
        elif text and canon is None:
            rejected.append(text)
    if len(tenses) < min_n:
        return [], rejected, f"produce mode needs at least {min_n} known tenses"
    return tenses[:max_n], rejected, None


# person label -> (Italian subject pronoun, English subject, gender for compound
# agreement). The SERVER fills the subject, so person/gender are deterministic and
# there is no LLM-supplied subject to verify. 3rd-sing -> masculine "lui"; plural
# "loro" -> masculine; 1st/2nd default masculine but both genders are accepted.
PRODUCE_PRONOUNS: dict[str, tuple[str, str, str]] = {
    "io": ("io", "I", "m"),
    "tu": ("tu", "you", "m"),
    "lui/lei": ("lui", "he", "m"),
    "noi": ("noi", "we", "m"),
    "voi": ("voi", "you", "m"),
    "loro": ("loro", "they", "m"),
}

# Deictic time words that PIN a tense — forbidden in a reusable (tense-neutral)
# frame. Kept deliberately narrow: only words that lock a specific time anchor.
# Frequency adverbs (sempre/spesso/mai…) and time-of-day/period nouns
# (mattina/sera/settimana…) are tense-neutral and stay allowed — banning them only
# lowered yield with no correctness benefit (red-team M1 finding #5).
_BANNED_FRAME_ADVERBS: frozenset[str] = frozenset({
    "ieri", "oggi", "domani", "ora", "adesso", "stamattina", "stamane",
    "stasera", "stanotte", "fa",
    # deictic adjectives, both genders/numbers ("l'anno scorso", "nei mesi scorsi",
    # "la prossima settimana", "nelle prossime settimane")
    "scorso", "scorsa", "scorsi", "scorse",
    "prossimo", "prossima", "prossimi", "prossime",
})

# Tenses produce can render with a SINGLE declarative frame. Congiuntivo needs a
# trigger clause ("…che lui parli") and imperativo has its own syntax, so neither
# is correct when a verbecc form is dropped into a plain declarative frame — they
# are excluded here (codex M1 findings #2/#3). verbecc still supports them; a
# mood-specific frame is a future enhancement, not M1.
PRODUCE_SUPPORTED_TENSES: frozenset[str] = frozenset({
    "presente",
    "passato prossimo",
    "imperfetto",
    "trapassato prossimo",
    "futuro semplice",
    "condizionale presente",
})


def tense_supported_in_produce(tense: str) -> bool:
    """Whether ``tense`` works with the single-declarative-frame design."""
    return str(tense or "").strip().casefold() in PRODUCE_SUPPORTED_TENSES


# Multi-word time anchors the single-token check can't catch.
_BANNED_FRAME_PHRASES: tuple[str, ...] = (
    "tra poco", "fra poco", "più tardi", "poco fa", "tra qualche", "fra qualche",
    "tra un", "fra un",
)


def frame_is_tense_neutral(frame_it: str) -> bool:
    """True if the frame has no tense-pinning time word/phrase (safe to reuse across tenses)."""
    norm = normalize_form(frame_it)
    if any(phrase in norm for phrase in _BANNED_FRAME_PHRASES):
        return False
    words = re.findall(r"[a-zàèéìòù']+", norm)
    return not any(w in _BANNED_FRAME_ADVERBS for w in words)


def prep_follows_verb(frame_it: str, gov_prep: str) -> bool:
    """True if ``gov_prep`` is the token immediately after ``{VERB}`` in the frame.

    The prompt requires a governed preposition to sit right after the verb. Enforcing
    that prevents honoring a prep that actually belongs to a later noun modifier (e.g.
    ``di`` in "con il medico di famiglia"), which would blank the wrong token.
    """
    if not gov_prep:
        return False
    match = re.search(r"\{verb\}\s+([a-zàèéìòù']+)", frame_it.casefold())
    return bool(match) and match.group(1) == normalize_form(gov_prep)


def valid_frame(frame_it: str) -> bool:
    """One {SUBJ} and one {VERB}, subject before verb, and tense-neutral."""
    if frame_it.count("{SUBJ}") != 1 or frame_it.count("{VERB}") != 1:
        return False
    if frame_it.index("{SUBJ}") > frame_it.index("{VERB}"):
        return False
    return frame_is_tense_neutral(frame_it)


def frame_leaks_any_form(frame_it: str, forms) -> bool:
    """True if the frame text already contains one of the verb's conjugated forms.

    The prompt forbids writing the verb in the frame; if it slips in and the leaked
    surface equals a cell's computed form, that form would survive as a visible chip
    (an answer leak). Checked against the *actual* verbecc forms we will insert (not a
    stem heuristic), so it is exact for every verb including short-stem irregulars
    (va, è, ha). The distinctive token = the last word of the form (the participle for
    compounds, the verb itself for simple tenses); common auxiliaries are ignored.
    """
    text_words: set[str] = set()
    for w in re.findall(
        r"[a-zàèéìòù']+",
        normalize_form(frame_it.replace("{SUBJ}", " ").replace("{VERB}", " ")),
    ):
        text_words.add(w)
        if "'" in w:  # elided proclitic ("m'alzo") -> also index the bare form
            text_words.add(w.rsplit("'", 1)[-1])
    for form in forms:
        toks = normalize_form(form).split()
        if toks and toks[-1] in text_words:
            return True
    return False


def person_number(person: str) -> str:
    """Grammatical number ('sing'/'plur') for a produce person label."""
    return _PERSON_NUMBER.get(str(person or "").strip().casefold(), "sing")


def is_legal_cell(tense: str, person: str) -> bool:
    """Whether a ``(tense, person)`` cell exists in standard Italian.

    The only systematic gap among produce tenses/persons is the imperative,
    which has no 1st-person-singular form ("io").
    """
    t = (tense or "").strip().casefold()
    p = (person or "").strip().casefold()
    if "imperativo" in t and p == "io":
        return False
    return True


def assign_person_cells(
    tenses: list[str],
    *,
    rng,
    persons: list[str] | None = None,
) -> list[dict[str, str]]:
    """Assign one ``{tense, person}`` cell per tense.

    Persons are kept distinct across a verb's cells where the cell count allows,
    sampled with a 2x weight toward error-prone plural persons, and filtered to
    legal cells. Deterministic given ``rng`` (a ``random.Random``).
    """
    persons = persons or PRODUCE_PERSON_LABELS
    cells: list[dict[str, str]] = []
    used: set[str] = set()
    for tense in tenses:
        legal = [p for p in persons if is_legal_cell(tense, p)]
        if not legal:
            continue
        pool = [p for p in legal if p not in used] or legal
        weighted: list[str] = []
        for p in pool:
            weighted.extend([p] * (2 if p.casefold() in _HARD_PERSONS else 1))
        person = weighted[rng.randrange(len(weighted))]
        cells.append({"tense": tense, "person": person})
        used.add(person)
    return cells


# ── Form normalization + accepted-form generation ─────────────────────────────
def normalize_form(value: str) -> str:
    """Lowercase, NFC, collapse whitespace, normalize apostrophes. Accents kept."""
    s = unicodedata.normalize("NFC", str(value or "")).strip().casefold()
    s = s.replace("’", "'").replace("ʼ", "'")
    s = re.sub(r"\s+", " ", s)
    return s.strip(" .!?,;:")


def strip_accents(value: str) -> str:
    """Drop combining accents (for accent-only near-miss detection only)."""
    decomposed = unicodedata.normalize("NFD", normalize_form(value))
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _elision_variants(form: str) -> set[str]:
    """``mi alzo`` ↔ ``m'alzo`` when a proclitic precedes a vowel-initial word."""
    toks = form.split()
    out: set[str] = set()
    if len(toks) >= 2 and toks[0] in _ELIDABLE_PROCLITICS and _VOWEL_RE.match(toks[1]):
        out.add(" ".join([toks[0][:-1] + "'" + toks[1]] + toks[2:]))
    return out


def _gender_variants(form: str, number: str, gender: str | None = None) -> set[str]:
    """Gender agreement(s) of a final past participle, for the given number.

    Singular → -o/-a, plural → -i/-e. When ``gender`` is "m"/"f" only that
    agreement is produced (used when the displayed subject pins the gender, e.g.
    a fixed 3rd-person "lui" / "loro"); otherwise both are produced (used when the
    speaker's gender is genuinely ambiguous, e.g. io/tu/noi/voi). Only applies when
    the last token looks like a past participle (essere-compound / reflexive).
    """
    toks = form.split()
    if not toks or not _PARTICIPLE_RE.search(toks[-1]):
        return set()
    stem = toks[-1][:-1]
    if gender == "m":
        endings: tuple[str, ...] = ("o",) if number == "sing" else ("i",)
    elif gender == "f":
        endings = ("a",) if number == "sing" else ("e",)
    else:
        endings = ("o", "a") if number == "sing" else ("i", "e")
    return {" ".join(toks[:-1] + [stem + e]) for e in endings}


def build_accepted_forms(
    conjugated_verb: str, *, person: str, subject_gender: str | None = None
) -> list[str]:
    """All forms accepted as correct for a typed answer.

    Canonical normalized form + apostrophe-elision variant + (for compound/
    reflexive participles) gender agreement(s) for the person's number, plus
    elision of those. Accents are significant and never stripped here.

    ``subject_gender`` ("m"/"f") restricts participle agreement to that gender —
    pass it when the card shows a gendered subject pronoun (3rd-person/plural use a
    fixed pronoun, so "Lui … andata" must NOT be accepted). Leave it ``None`` for
    io/tu/noi/voi, where the speaker's gender is unknown and both are accepted.
    """
    base = normalize_form(conjugated_verb)
    if not base:
        return []
    forms: set[str] = {base}
    # Participle agrees with the subject ONLY for essere-compounds and reflexives
    # (which take essere). Avere-compounds keep an invariant -o participle, so
    # "ho mangiato" must NOT accept "ho mangiata".
    toks = base.split()
    reflexive = bool(toks) and toks[0] in _PROCLITICS
    essere_compound = any(t in _ESSERE_AUX for t in toks)
    if reflexive or essere_compound:
        forms |= _gender_variants(base, person_number(person), gender=subject_gender)
    for f in list(forms):
        forms |= _elision_variants(f)
    return sorted(forms)


# ── Reference hybrid grader (mirrored by the app) ─────────────────────────────
def _edit_distance(a: str, b: str) -> int:
    """Levenshtein distance (small strings)."""
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def _aux_swapped(typed_toks: list[str], exp_toks: list[str]) -> bool:
    """Same participle tail but the auxiliary is from the wrong family."""
    if len(typed_toks) < 2 or len(exp_toks) < 2:
        return False
    if typed_toks[1:] != exp_toks[1:]:
        return False
    t0, e0 = typed_toks[0], exp_toks[0]
    return (t0 in _AVERE_AUX and e0 in _ESSERE_AUX) or (
        t0 in _ESSERE_AUX and e0 in _AVERE_AUX
    )


def classify_attempt(
    typed: str,
    accepted_forms: list[str],
    *,
    expected: str | None = None,
) -> dict[str, object]:
    """Grade a typed verb form against ``accepted_forms`` with a near-miss reason.

    Returns ``{"grade": "correct"|"needs_work"|"again", "reason": str|None,
    "hint": str|None}``. ``correct`` = exact match of any accepted form;
    ``needs_work`` = a recognizable near miss (accent, auxiliary, dropped clitic,
    small typo); ``again`` otherwise. The reference; the app mirrors it, and the
    LLM fallback handles cases this returns ``again`` for.
    """
    t = normalize_form(typed)
    accepted = {normalize_form(a) for a in accepted_forms}
    if t and t in accepted:
        return {"grade": "correct", "reason": None, "hint": None}

    exp = normalize_form(expected) if expected else (min(accepted) if accepted else "")
    if not t:
        return {"grade": "again", "reason": "empty", "hint": f"Expected: {exp}"}

    if strip_accents(t) == strip_accents(exp) and t != exp:
        return {"grade": "needs_work", "reason": "accent", "hint": f"Watch the accent: {exp}"}

    t_toks, e_toks = t.split(), exp.split()
    if _aux_swapped(t_toks, e_toks):
        return {"grade": "needs_work", "reason": "auxiliary", "hint": f"Auxiliary: {exp}"}

    # Dropped reflexive/object clitic: expected leads with a proclitic, typed is
    # the same minus that leading clitic.
    if len(e_toks) >= 2 and e_toks[0] in _PROCLITICS and t_toks == e_toks[1:]:
        return {
            "grade": "needs_work",
            "reason": "clitic",
            "hint": f"Don't drop the pronoun: {exp}",
        }

    # Wrong participle agreement: identical except the final -o/-a/-i/-e of the
    # last token (e.g. avere-compound "ho mangiata" vs "ho mangiato"). Checked
    # before "typo" so the learner gets agreement feedback, not a spelling note.
    if (
        t_toks
        and e_toks
        and t_toks[:-1] == e_toks[:-1]
        and len(t_toks[-1]) == len(e_toks[-1])
        and t_toks[-1][:-1] == e_toks[-1][:-1]
        and t_toks[-1][-1:] in "oaie"
        and e_toks[-1][-1:] in "oaie"
        and t_toks[-1] != e_toks[-1]
    ):
        return {"grade": "needs_work", "reason": "agreement", "hint": f"Agreement: {exp}"}

    if _edit_distance(t, exp) <= 2:
        return {"grade": "needs_work", "reason": "typo", "hint": f"Spelling: {exp}"}

    return {"grade": "again", "reason": "wrong", "hint": f"Expected: {exp}"}
