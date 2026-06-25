// Pure timer logic - phase transitions and time calculations

export const PHASES = {
  FOCUS: 'focus',
  SHORT_BREAK: 'shortBreak',
  LONG_BREAK: 'longBreak',
};

export const PHASE_DISPLAY = {
  focus: 'Focus',
  shortBreak: 'Short Break',
  longBreak: 'Long Break',
};

export function formatTime(totalSeconds) {
  const mins = Math.floor(totalSeconds / 60);
  const secs = totalSeconds % 60;
  return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
}

export function totalSecondsForPhase(phase, settings) {
  switch (phase) {
    case PHASES.FOCUS: return settings.focusDurationMinutes * 60;
    case PHASES.SHORT_BREAK: return settings.shortBreakDurationMinutes * 60;
    case PHASES.LONG_BREAK: return settings.longBreakDurationMinutes * 60;
    default: return settings.focusDurationMinutes * 60;
  }
}

export function calculateProgress(remainingSeconds, totalSeconds) {
  if (totalSeconds <= 0) return 0;
  return 1.0 - (remainingSeconds / totalSeconds);
}

export function getNextPhase(currentPhase, currentRound, sessionsUntilLongBreak) {
  switch (currentPhase) {
    case PHASES.FOCUS:
      if (currentRound >= sessionsUntilLongBreak) {
        return { phase: PHASES.LONG_BREAK, round: 1 };
      }
      return { phase: PHASES.SHORT_BREAK, round: currentRound };

    case PHASES.SHORT_BREAK:
      return { phase: PHASES.FOCUS, round: currentRound + 1 };

    case PHASES.LONG_BREAK:
      return { phase: PHASES.FOCUS, round: 1 };

    default:
      return { phase: PHASES.FOCUS, round: 1 };
  }
}

export function calculateRemainingFromTarget(targetEndTime) {
  if (!targetEndTime) return null;
  const remaining = Math.round((targetEndTime - Date.now()) / 1000);
  return Math.max(0, remaining);
}
