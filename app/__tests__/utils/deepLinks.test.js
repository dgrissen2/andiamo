import { isListenDeepLink } from '../../utils/deepLinks';

describe('deep link routing', () => {
  test('supports Andiamo listen links and temporary Parola alias', () => {
    expect(isListenDeepLink('andiamo://listen')).toBe(true);
    expect(isListenDeepLink('andiamo://listen?auto=1')).toBe(true);
    expect(isListenDeepLink('parola://listen')).toBe(true);
    expect(isListenDeepLink('parola://listen#shortcut')).toBe(true);
  });

  test('rejects unrelated links', () => {
    expect(isListenDeepLink('andiamo://review')).toBe(false);
    expect(isListenDeepLink('https://example.com/listen')).toBe(false);
    expect(isListenDeepLink('')).toBe(false);
    expect(isListenDeepLink(null)).toBe(false);
  });
});
