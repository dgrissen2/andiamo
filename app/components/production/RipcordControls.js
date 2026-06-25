import React from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { CalendarClock, RotateCcw, SkipForward, X } from 'lucide-react-native';
import { Button, Card } from '../ui';
import { colors, radii, spacing, typography } from '../../theme/tokens';

const ACTIONS = [
  {
    id: 'skip',
    label: 'Skip for now',
    description: 'Come back in 7 days',
    icon: SkipForward,
    tone: 'warning',
  },
  {
    id: 'practice_tomorrow',
    label: 'Practice tomorrow',
    description: 'Keep current level, try again tomorrow',
    icon: CalendarClock,
    tone: 'info',
  },
  {
    id: 'downgrade',
    label: 'Need more practice',
    description: 'Reset to beginner level',
    icon: RotateCcw,
    tone: 'danger',
  },
];

const ACTION_TONES = {
  danger: { color: colors.danger, backgroundColor: colors.dangerSoft },
  info: { color: colors.info, backgroundColor: colors.infoSoft },
  warning: { color: colors.warning, backgroundColor: colors.warningSoft },
};

export default function RipcordControls({ wordKey, onAction, onCancel }) {
  return (
    <View style={styles.container}>
      <Text style={styles.title}>What would you like to do?</Text>
      <Text style={styles.word}>{wordKey}</Text>

      {ACTIONS.map((action) => {
        const ActionIcon = action.icon;
        return (
          <Pressable
            key={action.id}
            accessibilityRole="button"
            accessibilityLabel={action.label}
            style={({ pressed }) => [
              styles.actionPressable,
              pressed && styles.pressed,
            ]}
            onPress={() => onAction?.(action.id)}
          >
            <Card
              variant="overlay"
              padding="md"
              style={[
                styles.actionCard,
                {
                  backgroundColor: ACTION_TONES[action.tone].backgroundColor,
                  borderColor: ACTION_TONES[action.tone].color,
                },
              ]}
            >
              <ActionIcon color={ACTION_TONES[action.tone].color} size={22} strokeWidth={2} />
              <View style={styles.actionCopy}>
                <Text style={[styles.buttonLabel, { color: ACTION_TONES[action.tone].color }]}>
                  {action.label}
                </Text>
                <Text style={styles.buttonDesc}>{action.description}</Text>
              </View>
            </Card>
          </Pressable>
        );
      })}

      <Button
        title="Cancel"
        variant="ghost"
        iconLeft={X}
        onPress={onCancel}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    gap: spacing[4],
    justifyContent: 'center',
    padding: spacing[6],
  },
  title: {
    color: colors.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.xl,
    fontWeight: typography.weight.semibold,
    lineHeight: Math.round(typography.size.xl * typography.lineHeight.snug),
    textAlign: 'center',
  },
  word: {
    color: colors.accent,
    fontFamily: typography.fontFamily.serif,
    fontSize: typography.size['2xl'],
    fontWeight: typography.weight.bold,
    fontStyle: 'italic',
    lineHeight: Math.round(typography.size['2xl'] * typography.lineHeight.snug),
    textAlign: 'center',
  },
  actionPressable: {
    borderRadius: radii.lg,
  },
  pressed: {
    opacity: 0.78,
  },
  actionCard: {
    alignItems: 'center',
    borderWidth: 1,
    flexDirection: 'row',
    gap: spacing[4],
  },
  actionCopy: {
    flex: 1,
    gap: spacing[1],
  },
  buttonLabel: {
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.md,
    fontWeight: typography.weight.semibold,
    lineHeight: Math.round(typography.size.md * typography.lineHeight.snug),
  },
  buttonDesc: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
    lineHeight: Math.round(typography.size.sm * typography.lineHeight.normal),
  },
});
