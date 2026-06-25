import { getFirstRunSplashDecision } from '../../utils/firstRunSplash';

describe('first-run splash boot decision', () => {
  test('shows the splash only for unseen non-listen launches', () => {
    expect(
      getFirstRunSplashDecision({
        seenSplash: null,
        initialUrl: null,
      })
    ).toEqual({
      isListenLaunch: false,
      shouldShowSplash: true,
    });

    expect(
      getFirstRunSplashDecision({
        seenSplash: '1',
        initialUrl: null,
      }).shouldShowSplash
    ).toBe(false);
  });

  test('skips the splash for listen launches and runtime listen events', () => {
    expect(
      getFirstRunSplashDecision({
        seenSplash: null,
        initialUrl: 'andiamo://listen',
      })
    ).toEqual({
      isListenLaunch: true,
      shouldShowSplash: false,
    });

    expect(
      getFirstRunSplashDecision({
        seenSplash: null,
        initialUrl: null,
        runtimeListenHandled: true,
      })
    ).toEqual({
      isListenLaunch: false,
      shouldShowSplash: false,
    });
  });
});
