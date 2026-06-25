import {
  NO_PREPOSITION,
  PREPOSITION_OPTION_GROUPS,
  VERB_PREPOSITION_PATTERNS,
} from '../data/verbPrepositionPatterns';
import {
  DEFAULT_WRITTEN_PRODUCE_TENSES,
  WRITTEN_PRODUCE_TENSES,
} from './tenseOptions';
import {
  DEFAULT_ACTIVE_B1_PRIORITIES,
  getWordB1Priority,
  normalizeB1Priorities,
} from '../services/reviewFilters';

export const WRITTEN_PRODUCE_BATCH_SIZES = [10, 20, 40];
export { DEFAULT_WRITTEN_PRODUCE_TENSES, WRITTEN_PRODUCE_TENSES };

export const DEFAULT_WRITTEN_PRODUCE_BATCH_SIZE = 20;
export const MIN_PREPOSITION_SENTENCE_FRACTION = 0.3;

const PERSON_VARIANTS = [
  { key: 'io', subject: 'Io', label: 'io' },
  { key: 'lui', subject: 'Lui', label: 'lui/lei' },
  { key: 'noi', subject: 'Noi', label: 'noi' },
];

const PRESENT_OVERRIDES = {
  andare: { io: 'vado', lui: 'va', noi: 'andiamo' },
  avere: { io: 'ho', lui: 'ha', noi: 'abbiamo' },
  bere: { io: 'bevo', lui: 'beve', noi: 'beviamo' },
  dare: { io: 'do', lui: 'dà', noi: 'diamo' },
  dire: { io: 'dico', lui: 'dice', noi: 'diciamo' },
  dovere: { io: 'devo', lui: 'deve', noi: 'dobbiamo' },
  essere: { io: 'sono', lui: 'è', noi: 'siamo' },
  fare: { io: 'faccio', lui: 'fa', noi: 'facciamo' },
  piacere: { io: 'piaccio', lui: 'piace', noi: 'piacciamo' },
  potere: { io: 'posso', lui: 'può', noi: 'possiamo' },
  rimanere: { io: 'rimango', lui: 'rimane', noi: 'rimaniamo' },
  riuscire: { io: 'riesco', lui: 'riesce', noi: 'riusciamo' },
  sapere: { io: 'so', lui: 'sa', noi: 'sappiamo' },
  scegliere: { io: 'scelgo', lui: 'sceglie', noi: 'scegliamo' },
  stare: { io: 'sto', lui: 'sta', noi: 'stiamo' },
  tenere: { io: 'tengo', lui: 'tiene', noi: 'teniamo' },
  venire: { io: 'vengo', lui: 'viene', noi: 'veniamo' },
  volere: { io: 'voglio', lui: 'vuole', noi: 'vogliamo' },
};

const SUBJUNCTIVE_PRESENT_OVERRIDES = {
  andare: { io: 'vada', lui: 'vada', noi: 'andiamo' },
  avere: { io: 'abbia', lui: 'abbia', noi: 'abbiamo' },
  bere: { io: 'beva', lui: 'beva', noi: 'beviamo' },
  dare: { io: 'dia', lui: 'dia', noi: 'diamo' },
  dire: { io: 'dica', lui: 'dica', noi: 'diciamo' },
  dovere: { io: 'debba', lui: 'debba', noi: 'dobbiamo' },
  essere: { io: 'sia', lui: 'sia', noi: 'siamo' },
  fare: { io: 'faccia', lui: 'faccia', noi: 'facciamo' },
  piacere: { io: 'piaccia', lui: 'piaccia', noi: 'piacciamo' },
  potere: { io: 'possa', lui: 'possa', noi: 'possiamo' },
  rimanere: { io: 'rimanga', lui: 'rimanga', noi: 'rimaniamo' },
  riuscire: { io: 'riesca', lui: 'riesca', noi: 'riusciamo' },
  sapere: { io: 'sappia', lui: 'sappia', noi: 'sappiamo' },
  scegliere: { io: 'scelga', lui: 'scelga', noi: 'scegliamo' },
  stare: { io: 'stia', lui: 'stia', noi: 'stiamo' },
  tenere: { io: 'tenga', lui: 'tenga', noi: 'teniamo' },
  venire: { io: 'venga', lui: 'venga', noi: 'veniamo' },
  volere: { io: 'voglia', lui: 'voglia', noi: 'vogliamo' },
};

const IMPERFECT_OVERRIDES = {
  bere: { io: 'bevevo', lui: 'beveva', noi: 'bevevamo' },
  dire: { io: 'dicevo', lui: 'diceva', noi: 'dicevamo' },
  essere: { io: 'ero', lui: 'era', noi: 'eravamo' },
  fare: { io: 'facevo', lui: 'faceva', noi: 'facevamo' },
};

const FUTURE_STEMS = {
  andare: 'andr',
  avere: 'avr',
  bere: 'berr',
  dare: 'dar',
  dovere: 'dovr',
  essere: 'sar',
  fare: 'far',
  potere: 'potr',
  rimanere: 'rimarr',
  sapere: 'sapr',
  stare: 'star',
  tenere: 'terr',
  vedere: 'vedr',
  venire: 'verr',
  volere: 'vorr',
};

const PAST_PARTICIPLES = {
  accendere: 'acceso',
  aprire: 'aperto',
  bere: 'bevuto',
  chiedere: 'chiesto',
  chiudere: 'chiuso',
  conoscere: 'conosciuto',
  correre: 'corso',
  decidere: 'deciso',
  dire: 'detto',
  essere: 'stato',
  fare: 'fatto',
  leggere: 'letto',
  mettere: 'messo',
  morire: 'morto',
  nascere: 'nato',
  offrire: 'offerto',
  perdere: 'perso',
  prendere: 'preso',
  proporre: 'proposto',
  rimanere: 'rimasto',
  rispondere: 'risposto',
  scegliere: 'scelto',
  scrivere: 'scritto',
  succedere: 'successo',
  vedere: 'visto',
  venire: 'venuto',
  vincere: 'vinto',
  vivere: 'vissuto',
};

const ESSERE_AUXILIARY = new Set([
  'andare',
  'arrivare',
  'cadere',
  'entrare',
  'essere',
  'morire',
  'nascere',
  'partire',
  'restare',
  'rimanere',
  'stare',
  'succedere',
  'tornare',
  'uscire',
  'venire',
]);

const ISC_VERBS = new Set([
  'capire',
  'finire',
  'preferire',
  'pulire',
  'spedire',
]);

const PATTERN_BY_VERB = VERB_PREPOSITION_PATTERNS.reduce((acc, pattern) => {
  if (!acc[pattern.verb]) acc[pattern.verb] = [];
  acc[pattern.verb].push(pattern);
  return acc;
}, {});

export function categoryForWord(word) {
  const metadata = word?.b1_metadata && typeof word.b1_metadata === 'object'
    ? word.b1_metadata
    : {};
  return (
    word?.b1_category ||
    word?.cluster_id ||
    metadata.b1_category ||
    metadata.category ||
    'uncategorized'
  );
}

export function categoryLabel(category) {
  return String(category || 'uncategorized')
    .replace(/[_-]+/g, ' ')
    .replace(/\b\w/g, (char) => char.toUpperCase());
}

export function reviewedVerbWords(words = []) {
  return words.filter((word) => {
    const key = normalizeInfinitiveKey(word?.canonical_key);
    return Boolean(key && (word?.review_count || 0) > 0 && isSupportedInfinitive(key));
  });
}

export function availableProduceCategories(words = []) {
  const counts = new Map();
  for (const word of reviewedVerbWords(words)) {
    const category = categoryForWord(word);
    counts.set(category, (counts.get(category) || 0) + 1);
  }
  return [...counts.entries()]
    .map(([key, count]) => ({ key, label: categoryLabel(key), count }))
    .sort((a, b) => a.label.localeCompare(b.label));
}

export function buildWrittenProduceExercises(words = [], settings = {}) {
  const activeTenses = normalizeTenses(settings.tenses);
  const batchSize = normalizeBatchSize(settings.batchSize);
  const activeB1Priorities = normalizeB1Priorities(
    settings.b1Priorities,
    DEFAULT_ACTIVE_B1_PRIORITIES
  );
  const selectedCategories = Array.isArray(settings.categories)
    ? settings.categories.filter(Boolean)
    : [];
  const categoryFilter = new Set(selectedCategories);
  const reviewedWords = reviewedVerbWords(words);
  const hasB1PriorityData = reviewedWords.some((word) => getWordB1Priority(word));

  const eligible = reviewedWords.filter((word) => {
    const matchesCategory = categoryFilter.size === 0 || categoryFilter.has(categoryForWord(word));
    const priority = getWordB1Priority(word);
    const matchesPriority = !hasB1PriorityData || activeB1Priorities.includes(priority);
    return matchesCategory && matchesPriority;
  });

  const prepPatternWords = eligible.filter((word) => {
    const pattern = selectPatternForWord(word, { preferPreposition: true });
    return Boolean(pattern && pattern.slot !== NO_PREPOSITION);
  });
  const noPrepPatternWords = eligible.filter((word) => {
    if (prepPatternWords.includes(word)) return false;
    return Boolean(selectPatternForWord(word, { includeNoPreposition: true }));
  });
  const genericWords = eligible.filter((word) => (
    !prepPatternWords.includes(word) && !noPrepPatternWords.includes(word)
  ));

  const minPatternWords = Math.ceil(batchSize * MIN_PREPOSITION_SENTENCE_FRACTION);
  const selected = uniqueByKey([
    ...prepPatternWords.slice(0, minPatternWords),
    ...noPrepPatternWords,
    ...prepPatternWords.slice(minPatternWords),
    ...genericWords,
  ]).slice(0, batchSize);

  const exercises = [];
  selected.forEach((word, wordIndex) => {
    const preferredPattern = selectPatternForWord(word, { preferPreposition: true, wordIndex })
      || selectPatternForWord(word, { includeNoPreposition: true, wordIndex })
      || genericPatternForWord(word);
    const variants = variantsForTenses(activeTenses);
    variants.forEach((variant, variantIndex) => {
      const exercise = buildExercise(word, preferredPattern, variant, {
        wordIndex,
        variantIndex,
        totalVariants: variants.length,
      });
      if (exercise) exercises.push(exercise);
    });
  });

  const prepositionSentenceCount = exercises.filter((exercise) => exercise.hasPrepSlot).length;
  return {
    exercises,
    diagnostics: {
      eligibleWordCount: eligible.length,
      selectedWordCount: selected.length,
      sentenceCount: exercises.length,
      prepositionSentenceCount,
      prepositionSentenceFraction: exercises.length
        ? prepositionSentenceCount / exercises.length
        : 0,
      requestedBatchSize: batchSize,
      activeTenses,
      selectedCategories,
      activeB1Priorities,
    },
  };
}

export function normalizeTenses(tenses) {
  if (!Array.isArray(tenses)) return [...DEFAULT_WRITTEN_PRODUCE_TENSES];
  const allowed = new Set(WRITTEN_PRODUCE_TENSES);
  const normalized = [];
  for (const rawTense of tenses) {
    const tense = normalizeTenseLabel(rawTense);
    if (!allowed.has(tense) || normalized.includes(tense)) continue;
    normalized.push(tense);
  }
  return normalized.length > 0 ? normalized : [...DEFAULT_WRITTEN_PRODUCE_TENSES];
}

export function normalizeBatchSize(value) {
  const numeric = Number(value);
  if (WRITTEN_PRODUCE_BATCH_SIZES.includes(numeric)) return numeric;
  return DEFAULT_WRITTEN_PRODUCE_BATCH_SIZE;
}

export function prepDisplay(value) {
  return value === NO_PREPOSITION ? 'no prep' : value;
}

export function prepValueForAnswer(value) {
  return value === NO_PREPOSITION ? '' : value;
}

export function normalizeProduceAnswer(value) {
  return String(value || '')
    .toLowerCase()
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/[’‘]/g, "'")
    .replace(/[.,!?;:"]/g, '')
    .replace(/\s+/g, ' ')
    .trim();
}

function buildExercise(word, pattern, variant, meta) {
  const infinitive = normalizeInfinitiveKey(word?.canonical_key);
  const conjugation = conjugate(infinitive, variant.tense, variant.person.key);
  if (!conjugation) return null;

  const beforeObject = pattern.beforeObject || [];
  const after = pattern.after || ['questa', 'cosa'];
  const hasPrepSlot = Boolean(pattern.slot);
  const expectedPrep = hasPrepSlot ? pattern.slot : null;
  const timeTokens = timeTokensForTense(variant.tense);
  const subjectText = variant.tense === 'congiuntivo presente'
    ? variant.person.subject.toLowerCase()
    : variant.person.subject;

  const clauseTokens = [
    subjectText,
    ...conjugation.split(' '),
    ...beforeObject,
    ...(expectedPrep && expectedPrep !== NO_PREPOSITION ? [expectedPrep] : []),
    ...after,
    ...timeTokens,
  ].filter(Boolean);
  const answerTokens = variant.tense === 'congiuntivo presente'
    ? ['Spero', 'che', ...clauseTokens]
    : clauseTokens;

  const clauseScaffold = [
    { type: 'text', text: subjectText },
    { type: 'verbBlank' },
    ...beforeObject.map((text) => ({ type: 'text', text })),
    ...(hasPrepSlot ? [{ type: 'prepBlank' }] : []),
    ...after.map((text) => ({ type: 'text', text })),
    ...timeTokens.map((text) => ({ type: 'text', text })),
  ];
  const scaffold = variant.tense === 'congiuntivo presente'
    ? [{ type: 'text', text: 'Spero' }, { type: 'text', text: 'che' }, ...clauseScaffold]
    : clauseScaffold;

  return {
    id: `${word.canonical_key}-${meta.wordIndex}-${meta.variantIndex}`,
    canonical_key: word.canonical_key,
    targetEnglish: englishCueForExercise(word, pattern, variant),
    targetItalian: word.canonical_key,
    tense: variant.tense,
    person: variant.person.label,
    variantNumber: meta.variantIndex + 1,
    variantTotal: meta.totalVariants,
    scaffold,
    answer: answerTokens.join(' '),
    expectedVerb: conjugation,
    expectedPrep,
    prepOptions: hasPrepSlot
      ? optionsForPrep(expectedPrep, `${word.canonical_key}-${meta.variantIndex}`)
      : [],
    hasPrepSlot,
    isPrepositionPattern: Boolean(pattern.sourcePattern),
    patternSlot: pattern.slot || null,
    patternMeaning: pattern.afterEn || '',
  };
}

function variantsForTenses(activeTenses) {
  return [0, 1, 2].map((index) => ({
    tense: activeTenses[index % activeTenses.length],
    person: PERSON_VARIANTS[index % PERSON_VARIANTS.length],
  }));
}

function optionsForPrep(correct, seed = '') {
  if (!correct) return [];
  const base = [
    correct,
    NO_PREPOSITION,
    ...PREPOSITION_OPTION_GROUPS,
  ].filter(Boolean);
  const unique = [];
  for (const value of base) {
    if (unique.includes(value)) continue;
    unique.push(value);
    if (unique.length === 6) break;
  }
  if (unique.length <= 1) return unique;
  const shift = hashString(seed || correct) % unique.length;
  return [...unique.slice(shift), ...unique.slice(0, shift)];
}

function selectPatternForWord(word, options = {}) {
  const key = normalizeInfinitiveKey(word?.canonical_key);
  const patterns = PATTERN_BY_VERB[key] || [];
  const allowed = patterns.filter((pattern) => {
    if (options.preferPreposition) return pattern.slot !== NO_PREPOSITION;
    if (options.includeNoPreposition) return true;
    return false;
  });
  if (allowed.length === 0) return null;
  const index = options.wordIndex ? options.wordIndex % allowed.length : 0;
  return { ...allowed[index], sourcePattern: true };
}

function genericPatternForWord(word) {
  return {
    verb: normalizeInfinitiveKey(word?.canonical_key),
    slot: null,
    after: ['questa', 'cosa'],
    afterEn: 'this thing',
    sourcePattern: false,
  };
}

function uniqueByKey(words) {
  const seen = new Set();
  const result = [];
  for (const word of words) {
    const key = word?.canonical_key;
    if (!key || seen.has(key)) continue;
    seen.add(key);
    result.push(word);
  }
  return result;
}

function normalizeInfinitiveKey(value) {
  return String(value || '').trim().toLowerCase();
}

function isSupportedInfinitive(value) {
  return /[a-z]+(?:are|ere|ire|arsi|ersi|irsi)$/.test(value);
}

function timeTokensForTense(tense) {
  switch (tense) {
    case 'passato prossimo':
      return ['ieri'];
    case 'imperfetto':
      return ['ogni', 'settimana'];
    case 'futuro semplice':
      return ['domani'];
    case 'condizionale presente':
      return ['volentieri'];
    case 'trapassato prossimo':
      return ['prima'];
    default:
      return ['oggi'];
  }
}

function conjugate(infinitive, tense, person) {
  const reflexive = isReflexiveInfinitive(infinitive);
  const base = reflexive ? baseInfinitiveForReflexive(infinitive) : infinitive;
  const simple = conjugateSimple(base, tense, person);
  if (tense === 'passato prossimo' || tense === 'trapassato prossimo') {
    return conjugateCompound(base, tense, person, reflexive);
  }
  if (!simple) return null;
  return reflexive ? `${reflexivePronoun(person)} ${simple}` : simple;
}

function conjugateSimple(infinitive, tense, person) {
  switch (tense) {
    case 'presente':
      return presentForm(infinitive, person);
    case 'imperfetto':
      return imperfectForm(infinitive, person);
    case 'futuro semplice':
      return futureOrConditionalForm(infinitive, person, 'future');
    case 'condizionale presente':
      return futureOrConditionalForm(infinitive, person, 'conditional');
    case 'congiuntivo presente':
      return subjunctivePresentForm(infinitive, person);
    default:
      return null;
  }
}

function presentForm(infinitive, person) {
  const override = PRESENT_OVERRIDES[infinitive]?.[person];
  if (override) return override;
  const stem = infinitive.slice(0, -3);
  const ending = infinitive.slice(-3);
  if (ending === 'are') {
    const suffix = { io: 'o', lui: 'a', noi: 'iamo' }[person] || 'a';
    const hardStem = hardCGStem(infinitive, stem, suffix);
    return softIStem(infinitive, hardStem, suffix) + suffix;
  }
  if (ending === 'ere') {
    return stem + ({ io: 'o', lui: 'e', noi: 'iamo' }[person] || 'e');
  }
  if (ending === 'ire') {
    if (ISC_VERBS.has(infinitive) && person !== 'noi') {
      return stem + ({ io: 'isco', lui: 'isce' }[person] || 'isce');
    }
    return stem + ({ io: 'o', lui: 'e', noi: 'iamo' }[person] || 'e');
  }
  return null;
}

function imperfectForm(infinitive, person) {
  const override = IMPERFECT_OVERRIDES[infinitive]?.[person];
  if (override) return override;
  const stem = infinitive.slice(0, -2);
  return stem + ({ io: 'vo', lui: 'va', noi: 'vamo' }[person] || 'va');
}

function subjunctivePresentForm(infinitive, person) {
  const override = SUBJUNCTIVE_PRESENT_OVERRIDES[infinitive]?.[person];
  if (override) return override;
  const stem = infinitive.slice(0, -3);
  const ending = infinitive.slice(-3);
  if (ending === 'are') {
    const suffix = { io: 'i', lui: 'i', noi: 'iamo' }[person] || 'i';
    const hardStem = hardCGStem(infinitive, stem, suffix);
    return softIStem(infinitive, hardStem, suffix) + suffix;
  }
  if (ending === 'ere') {
    return stem + ({ io: 'a', lui: 'a', noi: 'iamo' }[person] || 'a');
  }
  if (ending === 'ire') {
    if (ISC_VERBS.has(infinitive) && person !== 'noi') {
      return stem + ({ io: 'isca', lui: 'isca' }[person] || 'isca');
    }
    return stem + ({ io: 'a', lui: 'a', noi: 'iamo' }[person] || 'a');
  }
  return null;
}

function futureOrConditionalForm(infinitive, person, mode) {
  const stem = FUTURE_STEMS[infinitive] || regularFutureStem(infinitive);
  if (!stem) return null;
  const endings = mode === 'future'
    ? { io: 'ò', lui: 'à', noi: 'emo' }
    : { io: 'ei', lui: 'ebbe', noi: 'emmo' };
  return stem + (endings[person] || endings.lui);
}

function regularFutureStem(infinitive) {
  if (infinitive.endsWith('are')) {
    const stem = infinitive.slice(0, -3);
    return `${hardCGStem(infinitive, stem, 'er')}er`;
  }
  if (infinitive.endsWith('ere') || infinitive.endsWith('ire')) {
    return infinitive.slice(0, -1);
  }
  return null;
}

function conjugateCompound(infinitive, tense, person, reflexive) {
  const auxiliary = reflexive || ESSERE_AUXILIARY.has(infinitive) ? 'essere' : 'avere';
  const auxTense = tense === 'trapassato prossimo' ? 'imperfetto' : 'presente';
  const aux = conjugateSimple(auxiliary, auxTense, person);
  if (!aux) return null;
  const participle = agreePastParticiple(pastParticiple(infinitive), auxiliary, person);
  if (reflexive) return `${reflexivePronoun(person)} ${aux} ${participle}`;
  return `${aux} ${participle}`;
}

function pastParticiple(infinitive) {
  const override = PAST_PARTICIPLES[infinitive];
  if (override) return override;
  if (infinitive.endsWith('are')) return `${infinitive.slice(0, -3)}ato`;
  if (infinitive.endsWith('ere')) return `${infinitive.slice(0, -3)}uto`;
  if (infinitive.endsWith('ire')) return `${infinitive.slice(0, -3)}ito`;
  return infinitive;
}

function agreePastParticiple(participle, auxiliary, person) {
  if (auxiliary !== 'essere') return participle;
  if (person === 'noi' && participle.endsWith('o')) {
    return `${participle.slice(0, -1)}i`;
  }
  return participle;
}

function isReflexiveInfinitive(infinitive) {
  return /[a-z]+(?:arsi|ersi|irsi)$/.test(infinitive);
}

function baseInfinitiveForReflexive(infinitive) {
  const withoutSi = infinitive.slice(0, -2);
  return withoutSi.endsWith('r') ? `${withoutSi}e` : withoutSi;
}

function reflexivePronoun(person) {
  return { io: 'mi', lui: 'si', noi: 'ci' }[person] || 'si';
}

function hardCGStem(infinitive, stem, suffix) {
  if ((infinitive.endsWith('care') || infinitive.endsWith('gare')) && /^[ei]/.test(suffix)) {
    return `${stem}h`;
  }
  return stem;
}

function softIStem(infinitive, stem, suffix) {
  if (infinitive.endsWith('iare') && /^[i]/.test(suffix)) {
    return stem.slice(0, -1);
  }
  return stem;
}

function hashString(value) {
  return String(value || '').split('').reduce((acc, char) => (
    (acc + char.charCodeAt(0)) % 997
  ), 0);
}

function normalizeTenseLabel(value) {
  const normalized = String(value || '').trim().toLowerCase();
  if (normalized === 'congiuntivo' || normalized === 'conjuntivo') {
    return 'congiuntivo presente';
  }
  return normalized;
}

function englishCueForExercise(word, pattern, variant) {
  const verbPhrase = englishVerbPhrase(word?.translation || word?.canonical_key || '');
  const personVerbPhrase = englishPhraseForPerson(verbPhrase, variant.person.key);
  const objectPhrase = pattern.afterEn || 'this thing';
  const subject = englishSubject(variant.person.key);
  if (variant.tense === 'congiuntivo presente') {
    return `I hope that ${subject} ${englishVerbForSubject(personVerbPhrase, variant.person.key)} ${objectPhrase}.`;
  }
  if (variant.tense === 'condizionale presente') {
    return `${capitalize(subject)} would ${personVerbPhrase} ${objectPhrase}.`;
  }
  const temporal = {
    presente: 'today',
    'passato prossimo': 'yesterday',
    imperfetto: 'every week',
    'futuro semplice': 'tomorrow',
    'trapassato prossimo': 'before then',
  }[variant.tense] || '';
  return `${capitalize(subject)} ${verbPhrase} ${objectPhrase}${temporal ? ` ${temporal}` : ''}.`;
}

function englishSubject(person) {
  return { io: 'I', lui: 'he', noi: 'we' }[person] || 'he';
}

function englishVerbPhrase(value) {
  const cleaned = String(value || '').trim().replace(/^to\s+/i, '');
  if (!cleaned) return 'use';
  return cleaned.split(/[,;]/)[0].trim();
}

function englishPhraseForPerson(verbPhrase, person) {
  const reflexive = { io: 'myself', lui: 'himself', noi: 'ourselves' }[person] || 'himself';
  return String(verbPhrase || '')
    .replace(/\boneself\b/gi, reflexive)
    .replace(/\bmyself\b/gi, reflexive);
}

function englishVerbForSubject(verbPhrase, person) {
  if (person !== 'lui') return verbPhrase;
  const parts = String(verbPhrase || '').split(' ');
  if (parts.length === 0 || !parts[0]) return verbPhrase;
  const [verb, ...rest] = parts;
  const lower = verb.toLowerCase();
  const third = lower === 'be'
    ? 'is'
    : lower === 'have'
    ? 'has'
    : lower.endsWith('s') || lower.endsWith('sh') || lower.endsWith('ch') || lower.endsWith('x')
    ? `${verb}es`
    : lower.endsWith('y') && !/[aeiou]y$/.test(lower)
    ? `${verb.slice(0, -1)}ies`
    : `${verb}s`;
  return [third, ...rest].join(' ');
}

function capitalize(value) {
  const text = String(value || '');
  return text ? text.charAt(0).toUpperCase() + text.slice(1) : text;
}
