export const PLAYBACK_CLOCK_POLL_MS = 100;
export const PLAYBACK_TRANSITION_RESYNC_MS = 500;

export function secondsToPositionMs(seconds) {
  if (!Number.isFinite(seconds)) return null;
  return Math.max(0, Math.round(seconds * 1000));
}

export function clampPositionMs(positionMs, durationSec = 0) {
  const fallback = Number.isFinite(positionMs) ? positionMs : 0;
  const durationMs = secondsToPositionMs(durationSec);
  if (durationMs === null || durationMs <= 0) return Math.max(0, Math.round(fallback));
  return Math.max(0, Math.min(durationMs, Math.round(fallback)));
}

export function resolvePlaybackPositionMs({
  playerSeconds,
  statusSeconds,
  fallbackMs = 0,
  durationSec = 0,
  transitionStartedAtMs = null,
  transitionToleranceMs = 500,
  nowMs = Date.now(),
}) {
  const fallbackPositionMs = clampPositionMs(fallbackMs, durationSec);
  const playerMs = secondsToPositionMs(playerSeconds);
  if (playerMs !== null) {
    return resolveCandidatePositionMs(
      clampPositionMs(playerMs, durationSec),
      fallbackPositionMs,
      transitionStartedAtMs,
      transitionToleranceMs,
      nowMs
    );
  }

  const statusMs = secondsToPositionMs(statusSeconds);
  if (statusMs !== null) {
    return resolveCandidatePositionMs(
      clampPositionMs(statusMs, durationSec),
      fallbackPositionMs,
      transitionStartedAtMs,
      transitionToleranceMs,
      nowMs
    );
  }

  return fallbackPositionMs;
}

export function optimisticSeekPositionMs(targetSeconds, durationSec = 0) {
  return clampPositionMs(secondsToPositionMs(targetSeconds) || 0, durationSec);
}

export function shouldResyncTransition(transitionStartedAtMs, nowMs = Date.now()) {
  if (!Number.isFinite(transitionStartedAtMs)) return false;
  return nowMs - transitionStartedAtMs <= PLAYBACK_TRANSITION_RESYNC_MS;
}

function resolveCandidatePositionMs(
  candidateMs,
  fallbackMs,
  transitionStartedAtMs,
  transitionToleranceMs,
  nowMs
) {
  if (
    shouldResyncTransition(transitionStartedAtMs, nowMs) &&
    Math.abs(candidateMs - fallbackMs) > transitionToleranceMs
  ) {
    return fallbackMs;
  }
  return candidateMs;
}
