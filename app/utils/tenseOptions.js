export const TENSE_OPTIONS = [
  {
    label: 'presente',
    review: false,
    conjugationProduce: true,
    writtenProduce: true,
    browserStaticDrill: false,
  },
  {
    label: 'passato prossimo',
    review: true,
    conjugationProduce: true,
    writtenProduce: true,
    browserStaticDrill: false,
  },
  {
    label: 'imperfetto',
    review: true,
    conjugationProduce: true,
    writtenProduce: true,
    browserStaticDrill: false,
  },
  {
    label: 'futuro semplice',
    review: true,
    conjugationProduce: true,
    writtenProduce: true,
    browserStaticDrill: true,
  },
  {
    label: 'condizionale presente',
    review: true,
    conjugationProduce: true,
    writtenProduce: true,
    browserStaticDrill: true,
  },
  {
    label: 'trapassato prossimo',
    review: true,
    conjugationProduce: true,
    writtenProduce: true,
    browserStaticDrill: false,
  },
  {
    label: 'imperativo',
    review: true,
    conjugationProduce: false,
    writtenProduce: false,
    browserStaticDrill: false,
  },
  {
    label: 'congiuntivo presente',
    review: true,
    conjugationProduce: false,
    writtenProduce: true,
    browserStaticDrill: true,
  },
  {
    label: 'congiuntivo imperfetto',
    review: true,
    conjugationProduce: false,
    writtenProduce: false,
    browserStaticDrill: false,
  },
];

export const ALL_TENSE_LABELS = TENSE_OPTIONS.map((option) => option.label);
export const REVIEW_TENSES = TENSE_OPTIONS.filter((option) => option.review)
  .map((option) => option.label);
export const DEFAULT_REVIEW_TENSES = [
  'passato prossimo',
  'imperfetto',
  'futuro semplice',
  'condizionale presente',
  'trapassato prossimo',
  'imperativo',
];
export const CONJUGATION_PRODUCE_TENSES = TENSE_OPTIONS
  .filter((option) => option.conjugationProduce)
  .map((option) => option.label);
export const WRITTEN_PRODUCE_TENSES = TENSE_OPTIONS
  .filter((option) => option.writtenProduce)
  .map((option) => option.label);
export const DEFAULT_WRITTEN_PRODUCE_TENSES = [
  'presente',
  'passato prossimo',
  'imperfetto',
  'futuro semplice',
];
