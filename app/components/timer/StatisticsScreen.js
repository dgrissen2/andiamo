import React, { useState, useEffect } from 'react';
import { View, Text, ScrollView, StyleSheet } from 'react-native';
import { colors, radii, spacing, typography } from '../../theme/tokens';
import { getAllSessions } from '../../services/sessionStorage';
import {
  totalFocusTime,
  totalBreakTime,
  totalFocusSessions,
  taskBreakdown,
  formatDuration,
} from '../../utils/statistics';
import StreakCard from './StreakCard';
import CalendarHeatmap from './CalendarHeatmap';

export default function StatisticsScreen({ isVisible }) {
  const [sessions, setSessions] = useState([]);

  useEffect(() => {
    if (isVisible) {
      getAllSessions().then(setSessions);
    }
  }, [isVisible]);

  const focusSecs = totalFocusTime(sessions);
  const breakSecs = totalBreakTime(sessions);
  const sessCount = totalFocusSessions(sessions);
  const tasks = taskBreakdown(sessions);
  const maxMinutes = tasks.length > 0 ? tasks[0].minutes : 1;

  return (
    <ScrollView style={styles.container} showsVerticalScrollIndicator={false}>
      <View style={styles.content}>
        <StreakCard sessions={sessions} />

        <View style={styles.card}>
          <Text style={styles.cardTitle}>Focus Summary</Text>
          <Text style={styles.bigNumber}>{formatDuration(focusSecs)}</Text>
          <Text style={styles.bigLabel}>Focused</Text>
          <View style={styles.divider} />
          <View style={styles.summaryRow}>
            <StatBlock value={sessCount} label="Sessions" />
            <View style={styles.summaryDivider} />
            <StatBlock value={formatDuration(focusSecs)} label="Total" />
            <View style={styles.summaryDivider} />
            <StatBlock value={formatDuration(breakSecs)} label="Break" />
          </View>
        </View>

        <View style={styles.card}>
          <Text style={styles.cardTitle}>Focus by Task</Text>
          {tasks.length === 0 ? (
            <Text style={styles.emptyText}>No sessions recorded yet</Text>
          ) : (
            tasks.map((t) => (
              <View key={t.name} style={styles.taskRow}>
                <Text style={styles.taskName} numberOfLines={1}>{t.name}</Text>
                <View style={styles.taskBarBg}>
                  <View
                    style={[
                      styles.taskBarFill,
                      { width: `${(t.minutes / maxMinutes) * 100}%` },
                    ]}
                  />
                </View>
                <Text style={styles.taskMinutes}>{t.minutes}m</Text>
              </View>
            ))
          )}
        </View>

        <CalendarHeatmap sessions={sessions} />
      </View>
    </ScrollView>
  );
}

function StatBlock({ value, label }) {
  return (
    <View style={styles.summaryItem}>
      <Text style={styles.summaryValue}>{value}</Text>
      <Text style={styles.summaryLabel}>{label}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
  },
  content: {
    gap: spacing[5],
    padding: spacing[5],
    paddingBottom: spacing[9],
  },
  card: {
    backgroundColor: colors.timer.surface,
    borderColor: colors.timer.border,
    borderRadius: radii.lg,
    borderWidth: 1,
    gap: spacing[4],
    padding: spacing[5],
  },
  cardTitle: {
    color: colors.timer.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.lg,
    fontWeight: typography.weight.semibold,
    lineHeight: Math.round(typography.size.lg * typography.lineHeight.snug),
  },
  bigNumber: {
    color: colors.timer.accent,
    fontFamily: typography.fontFamily.sans,
    fontSize: 48,
    fontWeight: typography.weight.bold,
    textAlign: 'center',
  },
  bigLabel: {
    color: colors.timer.accent,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.base,
    textAlign: 'center',
  },
  divider: {
    backgroundColor: colors.timer.border,
    height: 1,
  },
  summaryRow: {
    alignItems: 'center',
    flexDirection: 'row',
    justifyContent: 'space-around',
  },
  summaryItem: {
    alignItems: 'center',
    flex: 1,
    gap: spacing[2],
  },
  summaryValue: {
    color: colors.timer.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.lg,
    fontWeight: typography.weight.semibold,
  },
  summaryLabel: {
    color: colors.timer.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.xs,
  },
  summaryDivider: {
    backgroundColor: colors.timer.border,
    height: 30,
    width: 1,
  },
  emptyText: {
    color: colors.timer.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.base,
    fontStyle: 'italic',
    padding: spacing[5],
    textAlign: 'center',
  },
  taskRow: {
    alignItems: 'center',
    flexDirection: 'row',
    gap: spacing[3],
  },
  taskName: {
    color: colors.timer.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
    width: 88,
  },
  taskBarBg: {
    backgroundColor: colors.timer.surfaceElevated,
    borderRadius: radii.xs,
    flex: 1,
    height: 16,
    overflow: 'hidden',
  },
  taskBarFill: {
    backgroundColor: colors.timer.accent,
    borderRadius: radii.xs,
    height: '100%',
  },
  taskMinutes: {
    color: colors.timer.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.xs,
    textAlign: 'right',
    width: 40,
  },
});
