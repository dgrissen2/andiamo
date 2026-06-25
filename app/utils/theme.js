import { colors } from '../theme/tokens';

// Theme constants for the two app modes
export const timerTheme = {
  background: colors.timer.background,
  surface: colors.timer.surface,
  text: colors.timer.text,
  textSecondary: colors.timer.textMuted,
  accent: colors.timer.accent,
  shortBreak: colors.timer.shortBreak,
  longBreak: colors.timer.longBreak,
  divider: colors.timer.border,
};

export const lessonsTheme = {
  background: colors.background,
  surface: colors.surface,
  text: colors.text,
  textSecondary: colors.textMuted,
  accent: colors.accent,
};

export function phaseColor(phase) {
  switch (phase) {
    case 'focus': return timerTheme.accent;
    case 'shortBreak': return timerTheme.shortBreak;
    case 'longBreak': return timerTheme.longBreak;
    default: return timerTheme.accent;
  }
}
