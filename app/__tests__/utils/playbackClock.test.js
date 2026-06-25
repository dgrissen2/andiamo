import {
  optimisticSeekPositionMs,
  resolvePlaybackPositionMs,
  shouldResyncTransition,
} from "../../utils/playbackClock";

describe("playbackClock", () => {
  test("uses player time ahead of delayed status updates", () => {
    expect(
      resolvePlaybackPositionMs({
        playerSeconds: 12.25,
        statusSeconds: 11.8,
        fallbackMs: 0,
        durationSec: 30,
      })
    ).toBe(12250);
  });

  test("falls back to status when direct player time is unavailable", () => {
    expect(
      resolvePlaybackPositionMs({
        playerSeconds: undefined,
        statusSeconds: 5.5,
        fallbackMs: 0,
        durationSec: 30,
      })
    ).toBe(5500);
  });

  test("keeps the previous clock when player and status are unavailable", () => {
    expect(
      resolvePlaybackPositionMs({
        playerSeconds: undefined,
        statusSeconds: undefined,
        fallbackMs: 3210,
        durationSec: 30,
      })
    ).toBe(3210);
  });

  test("clamps optimistic seeks to the audio duration", () => {
    expect(optimisticSeekPositionMs(40, 30)).toBe(30000);
    expect(optimisticSeekPositionMs(-5, 30)).toBe(0);
  });

  test("tracks the 500ms transition resync window after seek or rate change", () => {
    expect(shouldResyncTransition(1000, 1499)).toBe(true);
    expect(shouldResyncTransition(1000, 1501)).toBe(false);
  });

  test("failed seek fallback never produces a non-finite clock", () => {
    expect(
      resolvePlaybackPositionMs({
        playerSeconds: Number.NaN,
        statusSeconds: Number.NaN,
        fallbackMs: Number.NaN,
        durationSec: 30,
      })
    ).toBe(0);
  });

  test("does not regress to stale native samples during seek transition", () => {
    expect(
      resolvePlaybackPositionMs({
        playerSeconds: 10,
        statusSeconds: 10,
        fallbackMs: 30000,
        durationSec: 60,
        transitionStartedAtMs: 1000,
        nowMs: 1200,
      })
    ).toBe(30000);
  });

  test("trusts native samples again after the transition window", () => {
    expect(
      resolvePlaybackPositionMs({
        playerSeconds: 10,
        statusSeconds: 10,
        fallbackMs: 30000,
        durationSec: 60,
        transitionStartedAtMs: 1000,
        nowMs: 1700,
      })
    ).toBe(10000);
  });
});
