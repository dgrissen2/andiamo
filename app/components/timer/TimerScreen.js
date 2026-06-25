import React, { useState } from 'react';
import { View, Text, Pressable, StyleSheet } from 'react-native';
import { Pause, Play, RotateCcw, SkipForward, Tag } from 'lucide-react-native';
import { IconButton } from '../ui';
import { useTimer } from '../../contexts/TimerContext';
import { formatTime, calculateProgress, totalSecondsForPhase } from '../../services/timerEngine';
import { phaseColor } from '../../utils/theme';
import { requestNotificationPermission } from '../../services/notificationService';
import { colors, radii, spacing, typography } from '../../theme/tokens';
import CircularDial from './CircularDial';
import SessionIndicators from './SessionIndicators';
import TaskPicker from './TaskPicker';

export default function TimerScreen() {
  const { state, start, togglePlayPause, skip, reset, setTask } = useTimer();
  const [showTaskPicker, setShowTaskPicker] = useState(false);

  const totalSecs = totalSecondsForPhase(state.phase, state.settings);
  const progress = calculateProgress(state.remainingSeconds, totalSecs);
  const timeStr = formatTime(state.remainingSeconds);
  const color = phaseColor(state.phase);
  const isRunning = state.status === 'running';

  function handlePlayPause() {
    if (state.status === 'idle' && !state.currentTaskName) {
      setShowTaskPicker(true);
    } else {
      togglePlayPause();
    }
  }

  function handleTaskSelect(taskName) {
    setShowTaskPicker(false);
    setTask(taskName);
    requestNotificationPermission();
    start();
  }

  return (
    <View style={styles.container}>
      {state.currentTaskName ? (
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="Change task"
          accessibilityState={{ disabled: state.status !== 'idle' }}
          disabled={state.status !== 'idle'}
          style={({ pressed }) => [
            styles.taskChip,
            { borderColor: color },
            pressed && styles.taskChipPressed,
            state.status !== 'idle' && styles.taskChipLocked,
          ]}
          onPress={() => setShowTaskPicker(true)}
        >
          <Tag color={color} size={16} strokeWidth={2} />
          <Text style={[styles.taskText, { color }]} numberOfLines={1}>
            {state.currentTaskName}
          </Text>
        </Pressable>
      ) : null}

      <CircularDial progress={progress} remainingTime={timeStr} phase={state.phase} />

      <SessionIndicators
        currentRound={state.currentRound}
        totalRounds={state.settings.sessionsUntilLongBreak}
        phase={state.phase}
      />

      <View style={styles.statsRow}>
        <View style={styles.statItem}>
          <Text style={styles.statLabel}>Session</Text>
          <Text style={styles.statValue}>{state.completedSessionsToday + 1}</Text>
        </View>
        <View style={styles.statDivider} />
        <View style={styles.statItem}>
          <Text style={styles.statLabel}>Round</Text>
          <Text style={styles.statValue}>
            {state.currentRound}/{state.settings.sessionsUntilLongBreak}
          </Text>
        </View>
      </View>

      <View style={styles.controls}>
        <IconButton
          accessibilityLabel="Reset timer"
          icon={RotateCcw}
          size="lg"
          variant="solid"
          style={styles.secondaryButton}
          onPress={reset}
        />
        <IconButton
          accessibilityLabel={isRunning ? 'Pause timer' : 'Start timer'}
          icon={isRunning ? Pause : Play}
          size="lg"
          variant="solid"
          style={[styles.primaryButton, { backgroundColor: color }]}
          onPress={handlePlayPause}
        />
        <IconButton
          accessibilityLabel="Skip phase"
          icon={SkipForward}
          size="lg"
          variant="solid"
          style={styles.secondaryButton}
          onPress={skip}
        />
      </View>

      <TaskPicker
        visible={showTaskPicker}
        onSelect={handleTaskSelect}
        onCancel={() => setShowTaskPicker(false)}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    alignItems: 'center',
    flex: 1,
    gap: spacing[8],
    justifyContent: 'center',
    paddingBottom: spacing[9],
    paddingHorizontal: spacing[6],
  },
  taskChip: {
    alignItems: 'center',
    backgroundColor: colors.timer.surface,
    borderRadius: radii.full,
    borderWidth: 1,
    flexDirection: 'row',
    gap: spacing[2],
    maxWidth: '88%',
    minHeight: 40,
    paddingHorizontal: spacing[5],
  },
  taskChipPressed: {
    backgroundColor: colors.timer.surfaceElevated,
  },
  taskChipLocked: {
    opacity: 0.8,
  },
  taskText: {
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.base,
    fontWeight: typography.weight.semibold,
    lineHeight: Math.round(typography.size.base * typography.lineHeight.snug),
  },
  statsRow: {
    alignItems: 'center',
    flexDirection: 'row',
    gap: spacing[7],
  },
  statItem: {
    alignItems: 'center',
    gap: spacing[2],
  },
  statLabel: {
    color: colors.timer.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.xs,
    lineHeight: Math.round(typography.size.xs * typography.lineHeight.normal),
  },
  statValue: {
    color: colors.timer.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.xl,
    fontWeight: typography.weight.semibold,
    lineHeight: Math.round(typography.size.xl * typography.lineHeight.snug),
  },
  statDivider: {
    backgroundColor: colors.timer.border,
    height: 40,
    width: 1,
  },
  controls: {
    alignItems: 'center',
    flexDirection: 'row',
    gap: spacing[9],
  },
  secondaryButton: {
    backgroundColor: colors.timer.surfaceElevated,
    height: 60,
    width: 60,
  },
  primaryButton: {
    height: 80,
    width: 80,
  },
});
