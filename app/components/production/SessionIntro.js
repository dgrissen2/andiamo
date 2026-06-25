import React from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { ArrowLeft, Play, Speech } from 'lucide-react-native';
import { Button, Card } from '../ui';
import { colors, spacing, typography } from '../../theme/tokens';

export default function SessionIntro({ dueCount, onStart, onBack }) {
  return (
    <View style={styles.container}>
      <Text style={styles.title}>Production Practice</Text>
      <Text style={styles.subtitle}>Active recall — produce Italian from English prompts</Text>

      <Card variant="overlay" padding="lg" style={styles.card}>
        <Speech color={colors.accent} size={28} strokeWidth={2} />
        <Text style={styles.statNumber}>{dueCount ?? '—'}</Text>
        <Text style={styles.statLabel}>words due for practice</Text>
      </Card>

      <Button
        title="Start Session"
        variant="accent"
        size="lg"
        iconLeft={Play}
        onPress={onStart}
        disabled={!dueCount}
        style={styles.actionButton}
      />

      <Button
        title="Back"
        variant="ghost"
        iconLeft={ArrowLeft}
        onPress={onBack}
        style={styles.actionButton}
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
  subtitle: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.base,
    lineHeight: Math.round(typography.size.base * typography.lineHeight.normal),
    maxWidth: 320,
    textAlign: 'center',
  },
  card: {
    alignItems: 'center',
    gap: spacing[2],
    maxWidth: 320,
    width: '100%',
  },
  statNumber: {
    color: colors.accent,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size['4xl'],
    fontWeight: typography.weight.bold,
    lineHeight: Math.round(typography.size['4xl'] * typography.lineHeight.tight),
  },
  statLabel: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
  },
  actionButton: {
    maxWidth: 320,
    width: '100%',
  },
});
