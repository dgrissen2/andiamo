import {
  priorityFromAnalysis,
  priorityFromSaveResult,
  saveWord,
} from '../../services/translationService';

describe('translationService', () => {
  beforeEach(() => {
    global.fetch = jest.fn();
  });

  afterEach(() => {
    jest.restoreAllMocks();
  });

  test('saveWord saves the analyzed collection text, matching the Chrome extension path', async () => {
    global.fetch.mockResolvedValue({
      ok: true,
      json: jest.fn().mockResolvedValue({ status: 'saved' }),
    });

    await saveWord(
      {
        collection_text: 'cameriere',
        selected_text: 'waitresses',
        translation: 'cameriere',
        b1_metadata: { priority: 'B1_CORE' },
      },
      'waitresses'
    );

    const [, options] = global.fetch.mock.calls[0];
    expect(JSON.parse(options.body)).toEqual(
      expect.objectContaining({
        collection_text: 'cameriere',
        selected_text: 'waitresses',
        original_text: 'cameriere',
      })
    );
  });

  test('saveWord falls back to the selected text when analyze returns no collection text', async () => {
    global.fetch.mockResolvedValue({
      ok: true,
      json: jest.fn().mockResolvedValue({ status: 'saved' }),
    });

    await saveWord({ translation: 'hello' }, ' ciao ');

    const [, options] = global.fetch.mock.calls[0];
    expect(JSON.parse(options.body).original_text).toBe('ciao');
  });

  test('priority helpers normalize model label variants', () => {
    expect(priorityFromAnalysis({ b1_metadata: { priority: 'B1 plus' } })).toBe('B1_PLUS');
    expect(priorityFromAnalysis({ priority: 'B1CORE' })).toBe('B1_CORE');
    expect(
      priorityFromSaveResult(
        { srs: { canonical_key: 'andare', b1_metadata: { priority: 'na' } } },
        { priority: 'B1_CORE' }
      )
    ).toEqual({ canonicalKey: 'andare', priority: 'B1_NA' });
  });
});
