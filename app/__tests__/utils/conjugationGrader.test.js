import { classifyConjugationAttempt } from '../../utils/localEvaluator';

// Mirrors translation_helper/test_produce_conjugation.py::classify_* — the JS grader
// is a faithful port of produce_conjugation.classify_attempt.
describe('classifyConjugationAttempt', () => {
  test('exact match is correct', () => {
    const r = classifyConjugationAttempt('ho mangiato', {
      acceptedForms: ['ho mangiato'],
      expected: 'ho mangiato',
    });
    expect(r.grade).toBe('correct');
    expect(r.reason).toBeNull();
  });

  test('elision variant accepted (m\'alzo == mi alzo)', () => {
    const r = classifyConjugationAttempt("m'alzo", {
      acceptedForms: ['mi alzo', "m'alzo"],
      expected: 'mi alzo',
    });
    expect(r.grade).toBe('correct');
  });

  test('accent-only is a near-miss (parlo vs parlò)', () => {
    const r = classifyConjugationAttempt('parlo', { acceptedForms: ['parlò'], expected: 'parlò' });
    expect(r).toMatchObject({ grade: 'needs_work', reason: 'accent' });
  });

  test('auxiliary swap is a near-miss (ho andato vs sono andato)', () => {
    const r = classifyConjugationAttempt('ho andato', {
      acceptedForms: ['sono andato', 'sono andata'],
      expected: 'sono andato',
    });
    expect(r).toMatchObject({ grade: 'needs_work', reason: 'auxiliary' });
  });

  test('dropped reflexive clitic is a near-miss (alzo vs mi alzo)', () => {
    const r = classifyConjugationAttempt('alzo', { acceptedForms: ['mi alzo'], expected: 'mi alzo' });
    expect(r).toMatchObject({ grade: 'needs_work', reason: 'clitic' });
  });

  test('wrong agreement on avere-compound is agreement, not typo', () => {
    const r = classifyConjugationAttempt('ho mangiata', {
      acceptedForms: ['ho mangiato'],
      expected: 'ho mangiato',
    });
    expect(r).toMatchObject({ grade: 'needs_work', reason: 'agreement' });
  });

  test('small edit distance is a typo near-miss', () => {
    const r = classifyConjugationAttempt('mangavo', { acceptedForms: ['mangiavo'], expected: 'mangiavo' });
    expect(r).toMatchObject({ grade: 'needs_work', reason: 'typo' });
  });

  test('far-off answer is again/wrong', () => {
    const r = classifyConjugationAttempt('dormire', {
      acceptedForms: ['ho mangiato'],
      expected: 'ho mangiato',
    });
    expect(r).toMatchObject({ grade: 'again', reason: 'wrong' });
  });

  test('empty answer is again/empty', () => {
    const r = classifyConjugationAttempt('', { acceptedForms: ['parlo'], expected: 'parlo' });
    expect(r).toMatchObject({ grade: 'again', reason: 'empty' });
  });

  test('accepted gender variant (io) is correct', () => {
    const r = classifyConjugationAttempt('sono andata', {
      acceptedForms: ['sono andato', 'sono andata'],
      expected: 'sono andato',
    });
    expect(r.grade).toBe('correct');
  });
});
