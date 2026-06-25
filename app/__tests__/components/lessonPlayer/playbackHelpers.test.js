import {
  LESSON_AUDIO_MODE,
  RESTART_SEEK_TIMEOUT_MS,
  formatTime,
  hasPlaybackEnded,
  secondsToMilliseconds,
  withTimeout,
} from '../../../components/lessonPlayer/playbackHelpers';

describe('lesson player playback helpers', () => {
  afterEach(() => {
    jest.useRealTimers();
  });

  test('exports the lesson audio mode contract', () => {
    expect(LESSON_AUDIO_MODE).toEqual({
      playsInSilentMode: true,
      shouldPlayInBackground: true,
      interruptionMode: 'doNotMix',
    });
    expect(RESTART_SEEK_TIMEOUT_MS).toBe(1500);
  });

  test('converts finite seconds to rounded milliseconds', () => {
    expect(secondsToMilliseconds(1.234)).toBe(1234);
    expect(secondsToMilliseconds(1.2345)).toBe(1235);
    expect(secondsToMilliseconds(0)).toBe(0);
  });

  test('rejects non-finite seconds when converting to milliseconds', () => {
    expect(secondsToMilliseconds(Number.NaN)).toBeNull();
    expect(secondsToMilliseconds(Number.POSITIVE_INFINITY)).toBeNull();
    expect(secondsToMilliseconds(undefined)).toBeNull();
  });

  test('detects ended playback from status and position candidates', () => {
    expect(hasPlaybackEnded({
      status: { didJustFinish: true },
      durationSec: 10,
    })).toBe(true);

    expect(hasPlaybackEnded({
      status: { didJustFinish: false, currentTime: 9.9 },
      positionMs: 10000,
      durationSec: 10,
    })).toBe(true);

    expect(hasPlaybackEnded({
      status: { didJustFinish: false, currentTime: 10 },
      positionMs: 100,
      durationSec: 10,
    })).toBe(true);

    expect(hasPlaybackEnded({
      status: { didJustFinish: false, currentTime: 1 },
      playerCurrentTime: 10,
      durationSec: 10,
    })).toBe(true);
  });

  test('does not detect ended playback without a finite duration or position', () => {
    expect(hasPlaybackEnded({
      status: { didJustFinish: false, currentTime: Number.NaN },
      positionMs: Number.NaN,
      playerCurrentTime: Number.POSITIVE_INFINITY,
      durationSec: Number.NaN,
    })).toBe(false);

    expect(hasPlaybackEnded({
      status: { didJustFinish: false, currentTime: 1 },
      positionMs: 1000,
      durationSec: 10,
    })).toBe(false);
  });

  test('wraps non-promises and resolved promises', async () => {
    await expect(withTimeout('done', 10, 'too slow')).resolves.toBe('done');
    await expect(withTimeout(Promise.resolve('done'), 10, 'too slow')).resolves.toBe('done');
  });

  test('rejects when a promise exceeds the timeout', async () => {
    jest.useFakeTimers();
    const promise = withTimeout(new Promise(() => {}), 50, 'too slow');

    jest.advanceTimersByTime(50);

    await expect(promise).rejects.toThrow('too slow');
  });

  test('formats seconds as m:ss', () => {
    expect(formatTime(0)).toBe('0:00');
    expect(formatTime(65.9)).toBe('1:05');
    expect(formatTime(600)).toBe('10:00');
  });
});
