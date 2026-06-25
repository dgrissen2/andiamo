import React from 'react';
import { View, StyleSheet } from 'react-native';
import { phaseColor } from '../../utils/theme';
import { colors, spacing } from '../../theme/tokens';

export default function SessionIndicators({ currentRound, totalRounds, phase }) {
  const color = phaseColor(phase);

  return (
    <View style={styles.container}>
      {Array.from({ length: totalRounds }, (_, i) => (
        <View
          key={i}
          style={[
            styles.dot,
            { backgroundColor: i < currentRound ? color : colors.timer.border },
          ]}
        />
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flexDirection: 'row',
    gap: spacing[3],
    justifyContent: 'center',
  },
  dot: {
    width: 10,
    height: 10,
    borderRadius: 5,
  },
});
