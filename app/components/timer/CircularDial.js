import React from 'react';
import { View, Text, StyleSheet } from 'react-native';
import Svg, { Circle } from 'react-native-svg';
import { phaseColor } from '../../utils/theme';
import { PHASE_DISPLAY } from '../../services/timerEngine';
import { colors, typography } from '../../theme/tokens';

const DIAL_SIZE = 280;
const STROKE_WIDTH = 12;
const RADIUS = (DIAL_SIZE - STROKE_WIDTH) / 2;
const CIRCUMFERENCE = 2 * Math.PI * RADIUS;

export default function CircularDial({ progress, remainingTime, phase }) {
  const color = phaseColor(phase);
  const strokeDashoffset = CIRCUMFERENCE * (1 - progress);

  return (
    <View style={styles.container}>
      <Svg width={DIAL_SIZE} height={DIAL_SIZE}>
        {/* Background track */}
        <Circle
          cx={DIAL_SIZE / 2}
          cy={DIAL_SIZE / 2}
          r={RADIUS}
          stroke={colors.timer.border}
          strokeWidth={STROKE_WIDTH}
          fill="none"
        />
        {/* Progress arc */}
        <Circle
          cx={DIAL_SIZE / 2}
          cy={DIAL_SIZE / 2}
          r={RADIUS}
          stroke={color}
          strokeWidth={STROKE_WIDTH}
          strokeLinecap="round"
          strokeDasharray={CIRCUMFERENCE}
          strokeDashoffset={strokeDashoffset}
          fill="none"
          rotation="-90"
          origin={`${DIAL_SIZE / 2}, ${DIAL_SIZE / 2}`}
        />
      </Svg>
      {/* Time display centered over the SVG */}
      <View style={styles.timeContainer}>
        <Text style={styles.timeText}>{remainingTime}</Text>
        <Text style={styles.phaseText}>{PHASE_DISPLAY[phase] || 'Focus'}</Text>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    width: DIAL_SIZE,
    height: DIAL_SIZE,
    alignItems: 'center',
    justifyContent: 'center',
  },
  timeContainer: {
    position: 'absolute',
    alignItems: 'center',
  },
  timeText: {
    fontSize: 64,
    fontFamily: typography.fontFamily.sans,
    fontWeight: typography.weight.bold,
    color: colors.timer.text,
    fontVariant: ['tabular-nums'],
  },
  phaseText: {
    fontFamily: typography.fontFamily.sans,
    fontSize: 14,
    color: colors.timer.textMuted,
    textTransform: 'uppercase',
    marginTop: 4,
  },
});
