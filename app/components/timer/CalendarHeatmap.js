import React from 'react';
import { View, Text, StyleSheet } from 'react-native';
import Svg, { Rect } from 'react-native-svg';
import { colors, palette, radii, spacing, typography } from '../../theme/tokens';
import {
  focusMinutesOnDate,
  intensityLevel,
  totalFocusSessions,
  totalFocusTime,
  formatDuration,
} from '../../utils/statistics';

const WEEKS = 12;
const CELL_SIZE = 12;
const CELL_GAP = 3;
const DAY_LABEL_WIDTH = 24;

const INTENSITY_COLORS = [
  colors.timer.surfaceElevated,
  palette.coralla100,
  palette.coralla,
  palette.coralla600,
  palette.danger,
  palette.danger700,
];

const DAY_LABELS = ['S', 'M', 'T', 'W', 'T', 'F', 'S'];

export default function CalendarHeatmap({ sessions }) {
  const today = new Date();
  const sessCount = totalFocusSessions(sessions);
  const focusSecs = totalFocusTime(sessions);

  const weeksData = [];
  for (let w = -(WEEKS - 1); w <= 0; w++) {
    const weekStart = new Date(today);
    weekStart.setDate(weekStart.getDate() + w * 7 - today.getDay());
    const week = [];
    for (let d = 0; d < 7; d++) {
      const date = new Date(weekStart);
      date.setDate(date.getDate() + d);
      if (date > today) {
        week.push(null);
      } else {
        const mins = focusMinutesOnDate(sessions, date);
        week.push({ date, intensity: intensityLevel(mins) });
      }
    }
    weeksData.push(week);
  }

  const monthLabels = [];
  let lastMonth = -1;
  weeksData.forEach((week, wi) => {
    const first = week.find((d) => d !== null);
    if (first) {
      const m = first.date.getMonth();
      if (m !== lastMonth) {
        const names = ['J', 'F', 'M', 'A', 'M', 'J', 'J', 'A', 'S', 'O', 'N', 'D'];
        monthLabels.push({ index: wi, label: names[m] });
        lastMonth = m;
      }
    }
  });

  const gridWidth = WEEKS * (CELL_SIZE + CELL_GAP);
  const gridHeight = 7 * (CELL_SIZE + CELL_GAP);

  return (
    <View style={styles.card}>
      <Text style={styles.title}>The Pattern of Your Focus</Text>

      <View style={styles.statsRow}>
        <View style={styles.statBlock}>
          <Text style={styles.statNumber}>{sessCount}</Text>
          <Text style={styles.statLabel}>Sessions</Text>
        </View>
        <View style={styles.statDivider} />
        <View style={styles.statBlock}>
          <Text style={styles.statNumber}>{formatDuration(focusSecs)}</Text>
          <Text style={styles.statLabel}>Focused</Text>
        </View>
      </View>

      <View style={styles.gridContainer}>
        <View style={styles.dayLabelSpacer} />
        <View style={styles.monthRow}>
          {weeksData.map((_, wi) => {
            const lbl = monthLabels.find((l) => l.index === wi);
            return (
              <Text key={wi} style={[styles.monthLabel, { width: CELL_SIZE + CELL_GAP }]}>
                {lbl ? lbl.label : ''}
              </Text>
            );
          })}
        </View>
      </View>

      <View style={styles.gridContainer}>
        <View style={styles.dayLabels}>
          {DAY_LABELS.map((l, i) => (
            <Text key={i} style={[styles.dayLabel, { height: CELL_SIZE + CELL_GAP }]}>
              {l}
            </Text>
          ))}
        </View>

        <Svg width={gridWidth} height={gridHeight}>
          {weeksData.map((week, wi) =>
            week.map((day, di) => (
              <Rect
                key={`${wi}-${di}`}
                x={wi * (CELL_SIZE + CELL_GAP)}
                y={di * (CELL_SIZE + CELL_GAP)}
                width={CELL_SIZE}
                height={CELL_SIZE}
                rx={2}
                fill={day ? INTENSITY_COLORS[day.intensity] : INTENSITY_COLORS[0]}
              />
            ))
          )}
        </Svg>
      </View>

      <View style={styles.legend}>
        <Text style={styles.legendText}>No focus</Text>
        <View style={styles.legendDivider} />
        <Text style={styles.legendText}>Light</Text>
        {INTENSITY_COLORS.slice(1).map((c, i) => (
          <View key={`level-${i + 1}`} style={[styles.legendCell, { backgroundColor: c }]} />
        ))}
        <Text style={styles.legendText}>Deep</Text>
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
  title: {
    color: colors.timer.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.lg,
    fontWeight: typography.weight.semibold,
    lineHeight: Math.round(typography.size.lg * typography.lineHeight.snug),
  },
  statsRow: {
    alignItems: 'center',
    flexDirection: 'row',
    gap: spacing[7],
  },
  statBlock: {
    gap: spacing[2],
  },
  statNumber: {
    color: colors.timer.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size['2xl'],
    fontWeight: typography.weight.bold,
  },
  statLabel: {
    color: colors.timer.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.xs,
  },
  statDivider: {
    backgroundColor: colors.timer.border,
    height: 40,
    width: 1,
  },
  gridContainer: {
    flexDirection: 'row',
  },
  dayLabelSpacer: {
    width: DAY_LABEL_WIDTH,
  },
  monthRow: {
    flexDirection: 'row',
  },
  monthLabel: {
    color: colors.timer.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.xs,
    fontWeight: typography.weight.medium,
    textAlign: 'center',
  },
  dayLabels: {
    paddingRight: spacing[2],
    width: DAY_LABEL_WIDTH,
  },
  dayLabel: {
    color: colors.timer.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: 10,
    lineHeight: CELL_SIZE + CELL_GAP,
    textAlign: 'right',
  },
  legend: {
    alignItems: 'center',
    flexDirection: 'row',
    gap: spacing[3],
  },
  legendText: {
    color: colors.timer.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: 10,
  },
  legendDivider: {
    backgroundColor: colors.timer.border,
    height: 12,
    width: 1,
  },
  legendCell: {
    borderRadius: radii.xs,
    height: 12,
    width: 12,
  },
});
