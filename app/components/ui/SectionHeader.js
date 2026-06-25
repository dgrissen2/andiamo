import React from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { colors, spacing, typography } from '../../theme/tokens';

export default function SectionHeader({
  eyebrow,
  title,
  subtitle,
  action,
  inverse = false,
  style,
}) {
  const textColor = inverse ? colors.textInverse : colors.text;
  const mutedColor = inverse ? colors.textInverseMuted : colors.textMuted;

  return (
    <View style={[styles.container, style]}>
      <View style={styles.copy}>
        {eyebrow ? (
          <Text style={[styles.eyebrow, { color: mutedColor }]}>{eyebrow}</Text>
        ) : null}
        <Text style={[styles.title, { color: textColor }]}>{title}</Text>
        {subtitle ? (
          <Text style={[styles.subtitle, { color: mutedColor }]}>{subtitle}</Text>
        ) : null}
      </View>
      {action ? <View style={styles.action}>{action}</View> : null}
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    alignItems: 'flex-start',
    flexDirection: 'row',
    gap: spacing[4],
    justifyContent: 'space-between',
  },
  copy: {
    flex: 1,
    gap: spacing[1],
  },
  eyebrow: {
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.xs,
    fontWeight: typography.weight.bold,
    letterSpacing: typography.tracking.wider,
    textTransform: 'uppercase',
  },
  title: {
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.xl,
    fontWeight: typography.weight.bold,
    lineHeight: Math.round(typography.size.xl * typography.lineHeight.snug),
  },
  subtitle: {
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
    lineHeight: Math.round(typography.size.sm * typography.lineHeight.normal),
  },
  action: {
    flexShrink: 0,
  },
});
