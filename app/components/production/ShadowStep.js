import React, { useState, useCallback } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { CheckCircle, Eye, Speech } from 'lucide-react-native';
import { Button, Card, Chip } from '../ui';
import { colors, spacing, typography } from '../../theme/tokens';

export default function ShadowStep({ card, onComplete }) {
  const [revealed, setRevealed] = useState(false);

  const handleReveal = useCallback(() => setRevealed(true), []);

  const handleReady = useCallback(() => {
    onComplete?.();
  }, [onComplete]);

  if (!card) return null;

  return (
    <View style={styles.container}>
      <Chip label="Shadow Step" icon={Speech} variant="violet" style={styles.label} />
      <Text style={styles.hint}>Read the Italian aloud, then tap to continue</Text>

      <Card variant="overlay" padding="lg" style={styles.card}>
        <Text style={styles.translation}>{card.translation}</Text>
        <View style={styles.divider} />
        {revealed ? (
          <Text style={styles.italian}>{card.anchor_sentence}</Text>
        ) : (
          <Button
            title="Tap to see Italian"
            variant="secondary"
            iconLeft={Eye}
            onPress={handleReveal}
          />
        )}
      </Card>

      {revealed && (
        <Button
          title="I've read it aloud — ready"
          variant="accent"
          iconLeft={CheckCircle}
          onPress={handleReady}
        />
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    gap: spacing[5],
    justifyContent: 'center',
    padding: spacing[6],
  },
  label: {
    alignSelf: 'center',
  },
  hint: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.md,
    lineHeight: Math.round(typography.size.md * typography.lineHeight.normal),
    textAlign: 'center',
  },
  card: {
    gap: spacing[5],
  },
  translation: {
    color: colors.text,
    fontFamily: typography.fontFamily.serif,
    fontSize: typography.size.xl,
    lineHeight: Math.round(typography.size.xl * typography.lineHeight.normal),
    textAlign: 'center',
  },
  divider: {
    height: 1,
    backgroundColor: colors.borderSubtle,
  },
  italian: {
    color: colors.accent,
    fontFamily: typography.fontFamily.serif,
    fontSize: typography.size['2xl'],
    fontWeight: typography.weight.semibold,
    fontStyle: 'italic',
    lineHeight: Math.round(typography.size['2xl'] * typography.lineHeight.snug),
    textAlign: 'center',
  },
});
