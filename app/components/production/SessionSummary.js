import React from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { CheckCircle, Trophy } from 'lucide-react-native';
import { Button, Card } from '../ui';
import { colors, spacing, typography } from '../../theme/tokens';

export default function SessionSummary({ stats, onDone }) {
  if (!stats) return null;

  const accuracy = Math.round(stats.accuracyRate * 100);
  const minutes = Math.round(stats.elapsedMs / 60000);

  return (
    <View style={styles.container}>
      <Trophy color={colors.accent} size={34} strokeWidth={2} />
      <Text style={styles.title}>Session Complete</Text>

      <View style={styles.statsGrid}>
        <Card variant="overlay" padding="md" style={styles.statBox}>
          <Text style={styles.statValue}>{stats.attemptCount}</Text>
          <Text style={styles.statLabel}>attempts</Text>
        </Card>
        <Card variant="overlay" padding="md" style={styles.statBox}>
          <Text style={styles.statValue}>{stats.uniqueKeys}</Text>
          <Text style={styles.statLabel}>words</Text>
        </Card>
        <Card variant="overlay" padding="md" style={styles.statBox}>
          <Text style={[styles.statValue, accuracy >= 70 ? styles.good : styles.weak]}>
            {accuracy}%
          </Text>
          <Text style={styles.statLabel}>accuracy</Text>
        </Card>
        <Card variant="overlay" padding="md" style={styles.statBox}>
          <Text style={styles.statValue}>{minutes || '<1'}</Text>
          <Text style={styles.statLabel}>min</Text>
        </Card>
      </View>

      <Button
        title="Done"
        variant="accent"
        size="lg"
        iconLeft={CheckCircle}
        onPress={onDone}
        style={styles.doneButton}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    alignItems: 'center',
    flex: 1,
    gap: spacing[5],
    justifyContent: 'center',
    padding: spacing[6],
  },
  title: {
    color: colors.text,
    fontFamily: typography.fontFamily.serif,
    fontSize: typography.size['3xl'],
    fontWeight: typography.weight.bold,
    lineHeight: Math.round(typography.size['3xl'] * typography.lineHeight.snug),
    textAlign: 'center',
  },
  statsGrid: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing[4],
    justifyContent: 'center',
    maxWidth: 320,
  },
  statBox: {
    alignItems: 'center',
    flexBasis: 140,
    gap: spacing[1],
    minWidth: 136,
  },
  statValue: {
    color: colors.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size['3xl'],
    fontWeight: typography.weight.bold,
    lineHeight: Math.round(typography.size['3xl'] * typography.lineHeight.tight),
  },
  statLabel: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.xs,
  },
  good: {
    color: colors.success,
  },
  weak: {
    color: colors.warning,
  },
  doneButton: {
    maxWidth: 320,
    width: '100%',
  },
});
