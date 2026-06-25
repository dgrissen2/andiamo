import {
  MAX_REORDER_CHIP_COUNT,
  MAX_REORDER_PROMPT_CHARS,
  MAX_REORDER_TOKEN_CHARS,
  getReorderTokens,
  insertTokenAtSelection,
} from '../../utils/reorderInput';

describe('reorderInput', () => {
  test('splits slash-separated prompts into clean tokens', () => {
    expect(getReorderTokens('ieri / sono andato / al lavoro')).toEqual([
      'ieri',
      'sono andato',
      'al lavoro',
    ]);
  });

  test('appends tapped chips when there is no selection', () => {
    expect(insertTokenAtSelection('ieri', null, 'sono andato')).toEqual({
      answer: 'ieri sono andato',
      selection: { start: 16, end: 16 },
    });
  });

  test('inserts tapped chips at the cursor with spacing', () => {
    expect(
      insertTokenAtSelection('ieri al lavoro', { start: 5, end: 5 }, 'sono andato')
    ).toEqual({
      answer: 'ieri sono andato al lavoro',
      selection: { start: 17, end: 17 },
    });
  });

  test('replaces selected text and clamps out-of-range selections', () => {
    expect(
      insertTokenAtSelection('ieri qualcosa', { start: 5, end: 50 }, 'sono andato')
    ).toEqual({
      answer: 'ieri sono andato',
      selection: { start: 16, end: 16 },
    });
  });

  test('rejects reorder prompts with too many chips', () => {
    const prompt = Array.from(
      { length: MAX_REORDER_CHIP_COUNT + 1 },
      (_, index) => `word${index}`
    ).join(' / ');

    expect(getReorderTokens(prompt)).toEqual([]);
  });

  test('rejects overlong reorder prompts and tokens', () => {
    const overlongPrompt = 'a'.repeat(MAX_REORDER_PROMPT_CHARS + 1);
    const overlongToken = 'a'.repeat(MAX_REORDER_TOKEN_CHARS + 1);

    expect(getReorderTokens(overlongPrompt)).toEqual([]);
    expect(getReorderTokens(`ieri / ${overlongToken}`)).toEqual([]);
  });

  test('counts token length by Unicode code point', () => {
    const emojiToken = '🙂'.repeat(MAX_REORDER_TOKEN_CHARS);

    expect(getReorderTokens(`ieri / ${emojiToken}`)).toEqual(['ieri', emojiToken]);
  });

  test('ignores overlong inserted chips', () => {
    const overlongToken = 'a'.repeat(MAX_REORDER_TOKEN_CHARS + 1);

    expect(insertTokenAtSelection('ieri', null, overlongToken)).toEqual({
      answer: 'ieri',
      selection: { start: 4, end: 4 },
    });
  });
});
