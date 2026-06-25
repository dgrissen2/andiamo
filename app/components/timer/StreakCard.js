import React from 'react';
import { View, Text, StyleSheet } from 'react-native';
import { Check, Flame } from 'lucide-react-native';
import { colors, radii, spacing, typography } from '../../theme/tokens';
import { computeStreak, hasSessionOnDate } from '../../utils/statistics';

const DAY_NAMES = ['S', 'M', 'T', 'W', 'T', 'F', 'S'];

export default function StreakCard({ sessions }) {
  const streak = computeStreak(sessions);

  const today = new Date();
  const days = Array.from({ length: 7 }, (_, i) => {
    const d = new Date(today);
    d.setDate(d.getDate() + (i - 2));
    return d;
  });
  const dayLabels = days.map((d) => DAY_NAMES[d.getDay()]);

  return (
    <View style={styles.card}>
      <View style={styles.header}>
        <View style={styles.iconBadge}>
          <Flame color={colors.timer.accent} size={20} strokeWidth={2} />
        </View>
        <Text style={styles.streakText}>{streak} Focus streaks</Text>
      </View>

      <View style={styles.weekRow}>
        {days.map((date, i) => {
          const has = hasSessionOnDate(sessions, date);
          return (
            <View key={date.toISOString()} style={styles.dayCol}>
              <View style={[styles.circle, has && styles.circleFilled]}>
                {has && <Check color={colors.timer.text} size={13} strokeWidth={3} />}
              </View>
              <Text style={[styles.dayLabel, i === 2 && styles.dayLabelToday]}>
                {dayLabels[i]}
              </Text>
            </View>
          );
        })}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    backgroundColor: colors.timer.surface,
    borderColor: colors.timer.border,
    borderRadius: radii.lg,
    borderWidth: 1,
    gap: spacing[5],
    padding: spacing[5],
  },
  header: {
    alignItems: 'center',
    flexDirection: 'row',
    gap: spacing[3],
  },
  iconBadge: {
    alignItems: 'center',
    backgroundColor: colors.timer.surfaceElevated,
    borderRadius: radii.full,
    height: 36,
    justifyContent: 'center',
    width: 36,
  },
  streakText: {
    color: colors.timer.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.lg,
    fontWeight: typography.weight.semibold,
    lineHeight: Math.round(typography.size.lg * typography.lineHeight.snug),
  },
  weekRow: {
    flexDirection: 'row',
    justifyContent: 'space-around',
  },
  dayCol: {
    alignItems: 'center',
    gap: spacing[3],
  },
  circle: {
    alignItems: 'center',
    backgroundColor: colors.timer.surfaceElevated,
    borderRadius: radii.full,
    height: 36,
    justifyContent: 'center',
    width: 36,
  },
  circleFilled: {
    backgroundColor: colors.timer.accent,
  },
  dayLabel: {
    color: colors.timer.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.xs,
  },
  dayLabelToday: {
    color: colors.timer.text,
    fontWeight: typography.weight.semibold,
  },
});
