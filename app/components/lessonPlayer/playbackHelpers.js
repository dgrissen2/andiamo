export const LESSON_AUDIO_MODE = {
  playsInSilentMode: true,
  shouldPlayInBackground: true,
  interruptionMode: 'doNotMix',
};

export const RESTART_SEEK_TIMEOUT_MS = 1500;

export function secondsToMilliseconds(seconds) {
  return Number.isFinite(seconds) ? Math.round(seconds * 1000) : null;
}

export function hasPlaybackEnded({ status, positionMs, durationSec, playerCurrentTime }) {
  if (status.didJustFinish) return true;

  const durationMs = secondsToMilliseconds(durationSec);
  if (!durationMs) return false;

  const candidatePositions = [
    Number.isFinite(positionMs) ? positionMs : null,
    secondsToMilliseconds(status.currentTime),
    secondsToMilliseconds(playerCurrentTime),
  ].filter((value) => Number.isFinite(value));

  if (candidatePositions.length === 0) return false;
  return Math.max(...candidatePositions) >= durationMs;
}

export function withTimeout(operation, timeoutMs, errorMessage) {
  if (!operation || typeof operation.then !== 'function') {
    return Promise.resolve(operation);
  }

  let timeoutId;
  const timeout = new Promise((_, reject) => {
    timeoutId = setTimeout(() => reject(new Error(errorMessage)), timeoutMs);
  });

  return Promise.race([
    operation.finally(() => clearTimeout(timeoutId)),
    timeout,
  ]);
}

export function formatTime(seconds) {
  const totalSeconds = Math.floor(seconds);
  const minutes = Math.floor(totalSeconds / 60);
  const secs = totalSeconds % 60;
  return `${minutes}:${secs.toString().padStart(2, '0')}`;
}
