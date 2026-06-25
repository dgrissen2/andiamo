import React, { useState, useMemo, useCallback } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { CheckCircle, RotateCcw, SkipForward, Wrench } from 'lucide-react-native';
import { Button, Card, Chip } from '../ui';
import { colors, radii, spacing, typography } from '../../theme/tokens';

/**
 * RescueRearrangeScreen (§7.10, §7.11, E.5).
 *
 * Triggered ONLY after a failed production attempt (§7.11 rule).
 * User taps the target_it_example words in correct order to rebuild
 * the sentence. Lower-stakes than a full retype — keeps momentum.
 */
export default function RescueRearrangeScreen({ targetSentence, onComplete, onRipcord }) {
  const tokens = useMemo(() => _shuffle(_tokenize(targetSentence || '')), [targetSentence]);
  const [selected, setSelected] = useState([]);

  const handleTap = useCallback(
    (token, index) => {
      const already = selected.findIndex(
        (s) => s.token === token && s.originalIndex === index
      );
      if (already >= 0) {
        setSelected(selected.filter((_, i) => i !== already));
      } else {
        setSelected([...selected, { token, originalIndex: index }]);
      }
    },
    [selected]
  );

  const handleSubmit = useCallback(() => {
    const userOrder = selected.map((s) => s.token).join(' ');
    const target = (targetSentence || '').trim();
    const correct = userOrder === target;
    onComplete?.({ correct, userOrder });
  }, [selected, targetSentence, onComplete]);

  const handleReset = useCallback(() => setSelected([]), []);

  if (!targetSentence) return null;

  return (
    <View style={styles.container}>
      <Chip label="Rescue: rebuild the sentence" icon={Wrench} variant="warning" style={styles.label} />

      <Card variant="overlay" padding="md" style={styles.answerRow}>
        {selected.length === 0 ? (
          <Text style={styles.placeholder}>Tap the words below in order</Text>
        ) : (
          selected.map((s, i) => (
            <Chip key={`${s.token}-${i}`} label={s.token} variant="ink" />
          ))
        )}
      </Card>

      <View style={styles.poolGrid}>
        {tokens.map((t, idx) => {
          const used = selected.some((s) => s.originalIndex === idx);
          return (
            <Pressable
              key={`${t}-${idx}`}
              accessibilityRole="button"
              accessibilityLabel={`Use ${t}`}
              accessibilityState={{ disabled: used }}
              style={[styles.poolChip, used && styles.poolChipUsed]}
              disabled={used}
              onPress={() => handleTap(t, idx)}
            >
              <Text style={[styles.poolText, used && styles.poolTextUsed]}>{t}</Text>
            </Pressable>
          );
        })}
      </View>

      <View style={styles.buttonRow}>
        <Button
          title="Reset"
          variant="secondary"
          iconLeft={RotateCcw}
          onPress={handleReset}
          style={styles.resetButton}
        />
        <Button
          title="Check"
          variant="accent"
          iconLeft={CheckCircle}
          onPress={handleSubmit}
          disabled={selected.length === 0}
          style={styles.submitButton}
        />
      </View>

      <Button
        title="Skip this rescue"
        variant="ghost"
        iconLeft={SkipForward}
        onPress={onRipcord}
      />
    </View>
  );
}

function _tokenize(s) {
  return s.split(/\s+/).filter(Boolean);
}

function _shuffle(arr) {
  const copy = [...arr];
  for (let i = copy.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [copy[i], copy[j]] = [copy[j], copy[i]];
  }
  return copy;
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    gap: spacing[5],
    padding: spacing[6],
  },
  label: {
    alignSelf: 'center',
  },
  answerRow: {
    alignItems: 'center',
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing[2],
    minHeight: 68,
  },
  placeholder: {
    color: colors.textSubtle,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.md,
  },
  poolGrid: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing[3],
  },
  poolChip: {
    backgroundColor: colors.overlay,
    borderColor: colors.borderSubtle,
    borderRadius: radii.md,
    borderWidth: 1,
    minHeight: 40,
    paddingHorizontal: spacing[4],
    paddingVertical: spacing[3],
  },
  poolChipUsed: {
    backgroundColor: colors.borderSubtle,
    borderColor: colors.border,
    opacity: 0.58,
  },
  poolText: {
    color: colors.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.md,
    lineHeight: Math.round(typography.size.md * typography.lineHeight.snug),
  },
  poolTextUsed: {
    color: colors.textSubtle,
  },
  buttonRow: {
    flexDirection: 'row',
    gap: spacing[3],
  },
  resetButton: {
    flex: 1,
  },
  submitButton: {
    flex: 2,
  },
});
