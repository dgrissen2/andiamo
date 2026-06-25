const FUZZY_THRESHOLD = 0.85;

function normalize(s) {
  return s
    .normalize('NFC')
    .toLowerCase()
    .replace(/[.,!?;:'"()‘’“”]/g, '')
    .replace(/\s+/g, ' ')
    .trim();
}

function levenshtein(a, b) {
  const m = a.length;
  const n = b.length;
  const dp = Array.from({ length: m + 1 }, () => Array(n + 1).fill(0));
  for (let i = 0; i <= m; i++) dp[i][0] = i;
  for (let j = 0; j <= n; j++) dp[0][j] = j;
  for (let i = 1; i <= m; i++) {
    for (let j = 1; j <= n; j++) {
      dp[i][j] =
        a[i - 1] === b[j - 1]
          ? dp[i - 1][j - 1]
          : 1 + Math.min(dp[i - 1][j], dp[i][j - 1], dp[i - 1][j - 1]);
    }
  }
  return dp[m][n];
}

function similarity(a, b) {
  if (!a && !b) return 1;
  if (!a || !b) return 0;
  const maxLen = Math.max(a.length, b.length);
  if (maxLen === 0) return 1;
  return 1 - levenshtein(a, b) / maxLen;
}

export function evaluateAnchorRecall(userInput, target) {
  const normUser = normalize(userInput);
  const normTarget = normalize(target);

  if (normUser === normTarget) {
    return { correct: true, grade: 'correct', similarity: 1.0 };
  }

  const sim = similarity(normUser, normTarget);
  if (sim >= FUZZY_THRESHOLD) {
    return { correct: true, grade: 'needs_work', similarity: sim };
  }

  return { correct: false, grade: 'again', similarity: sim };
}

export function evaluateCloze(userInput, targetWord) {
  const normUser = normalize(userInput);
  const normTarget = normalize(targetWord);

  if (normUser === normTarget) {
    return { correct: true, grade: 'correct', similarity: 1.0 };
  }

  const sim = similarity(normUser, normTarget);
  if (sim >= FUZZY_THRESHOLD) {
    return { correct: true, grade: 'needs_work', similarity: sim };
  }

  return { correct: false, grade: 'again', similarity: sim };
}

export function evaluateFastPhrase(userInput, targetPhrase) {
  const normUser = normalize(userInput);
  const normTarget = normalize(targetPhrase);

  if (normUser === normTarget) {
    return { correct: true, grade: 'correct', similarity: 1.0 };
  }

  const userWords = normUser.split(' ').filter(Boolean);
  const targetWords = normTarget.split(' ').filter(Boolean);

  if (targetWords.length === 0) {
    return { correct: false, grade: 'again', similarity: 0 };
  }

  const matched = targetWords.filter((tw) =>
    userWords.some((uw) => similarity(uw, tw) >= FUZZY_THRESHOLD)
  );
  const chunkRatio = matched.length / targetWords.length;

  if (chunkRatio >= 1.0) {
    const sim = similarity(normUser, normTarget);
    return { correct: true, grade: sim >= 0.95 ? 'correct' : 'needs_work', similarity: sim };
  }

  if (chunkRatio >= 0.8) {
    return { correct: true, grade: 'needs_work', similarity: chunkRatio };
  }

  return { correct: false, grade: 'again', similarity: chunkRatio };
}

export function evaluate(drillType, userInput, target, options = {}) {
  if (!userInput || !target) {
    return { correct: false, grade: 'again', similarity: 0 };
  }

  switch (drillType) {
    case 'anchor_recall':
      return evaluateAnchorRecall(userInput, target);
    case 'cloze':
      return evaluateCloze(userInput, options.targetWord || target);
    case 'fast_phrase':
      return evaluateFastPhrase(userInput, target);
    default:
      return evaluateAnchorRecall(userInput, target);
  }
}

export function mapGradeForMode(grade, inputMode) {
  if (inputMode !== 'voice') return grade;
  switch (grade) {
    case 'correct':
      return 'good';
    case 'needs_work':
      return 'slow';
    case 'again':
      return 'again';
    default:
      return grade;
  }
}

// ── Conjugation-produce grader ───────────────────────────────────────────────
// Faithful JS port of translation_helper/produce_conjugation.py `classify_attempt`
// (tested in test_produce_conjugation.py). NOTE: this does NOT reuse `normalize()`
// above because that strips apostrophes — conjugation must KEEP elision ("m'alzo")
// and accents are significant ("parlo" != "parlò").
const _PROCLITICS = new Set(['mi', 'ti', 'si', 'ci', 'vi', 'lo', 'la', 'li', 'le', 'ne', 'gli']);
const _AVERE_AUX = new Set([
  'ho', 'hai', 'ha', 'abbiamo', 'avete', 'hanno',
  'avevo', 'avevi', 'aveva', 'avevamo', 'avevate', 'avevano',
]);
const _ESSERE_AUX = new Set([
  'sono', 'sei', 'è', 'siamo', 'siete',
  'ero', 'eri', 'era', 'eravamo', 'eravate', 'erano',
]);

// Mirror of Python normalize_form: NFC, casefold, normalize apostrophes, collapse
// whitespace, strip surrounding punctuation. Accents and internal apostrophes kept.
function cNorm(value) {
  let s = String(value == null ? '' : value).normalize('NFC').trim().toLowerCase();
  s = s.replace(/[’ʼ]/g, "'").replace(/\s+/g, ' ');
  return s.replace(/^[ .!?,;:]+|[ .!?,;:]+$/g, '');
}

function stripAccents(value) {
  return cNorm(value).normalize('NFD').replace(/[\u0300-\u036f]/g, '');
}

function auxSwapped(tToks, eToks) {
  if (tToks.length < 2 || eToks.length < 2) return false;
  if (tToks.slice(1).join(' ') !== eToks.slice(1).join(' ')) return false;
  const t0 = tToks[0];
  const e0 = eToks[0];
  return (
    (_AVERE_AUX.has(t0) && _ESSERE_AUX.has(e0)) ||
    (_ESSERE_AUX.has(t0) && _AVERE_AUX.has(e0))
  );
}

/**
 * Grade a typed verb form against the backend-provided acceptedForms.
 * Returns { grade: 'correct'|'needs_work'|'again', reason, hint }.
 * Mirrors produce_conjugation.classify_attempt exactly.
 */
export function classifyConjugationAttempt(typed, { acceptedForms = [], expected = null } = {}) {
  const t = cNorm(typed);
  const accepted = new Set(acceptedForms.map((a) => cNorm(a)));
  if (t && accepted.has(t)) {
    return { grade: 'correct', reason: null, hint: null };
  }
  const exp = expected
    ? cNorm(expected)
    : (accepted.size ? [...accepted].sort()[0] : '');
  if (!t) {
    return { grade: 'again', reason: 'empty', hint: `Expected: ${exp}` };
  }
  if (stripAccents(t) === stripAccents(exp) && t !== exp) {
    return { grade: 'needs_work', reason: 'accent', hint: `Watch the accent: ${exp}` };
  }
  const tToks = t.split(' ');
  const eToks = exp.split(' ');
  if (auxSwapped(tToks, eToks)) {
    return { grade: 'needs_work', reason: 'auxiliary', hint: `Auxiliary: ${exp}` };
  }
  // Dropped reflexive/object clitic: expected leads with a proclitic, typed lacks it.
  if (eToks.length >= 2 && _PROCLITICS.has(eToks[0]) && tToks.join(' ') === eToks.slice(1).join(' ')) {
    return { grade: 'needs_work', reason: 'clitic', hint: `Don't drop the pronoun: ${exp}` };
  }
  // Wrong participle agreement: identical except final -o/-a/-i/-e of the last token.
  const tl = tToks[tToks.length - 1] || '';
  const el = eToks[eToks.length - 1] || '';
  if (
    tToks.length &&
    eToks.length &&
    tToks.slice(0, -1).join(' ') === eToks.slice(0, -1).join(' ') &&
    tl.length === el.length &&
    tl.slice(0, -1) === el.slice(0, -1) &&
    'oaie'.includes(tl.slice(-1)) &&
    'oaie'.includes(el.slice(-1)) &&
    tl !== el
  ) {
    return { grade: 'needs_work', reason: 'agreement', hint: `Agreement: ${exp}` };
  }
  if (levenshtein(t, exp) <= 2) {
    return { grade: 'needs_work', reason: 'typo', hint: `Spelling: ${exp}` };
  }
  return { grade: 'again', reason: 'wrong', hint: `Expected: ${exp}` };
}

export { normalize, similarity, levenshtein, FUZZY_THRESHOLD };
