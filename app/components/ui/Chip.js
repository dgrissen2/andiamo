import React from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { colors, palette, radii, spacing, typography, touch } from '../../theme/tokens';
import { renderIcon } from './iconUtils';

const VARIANTS = {
  neutral: { backgroundColor: colors.accentSoft, color: colors.text },
  ink: { backgroundColor: colors.inverse, color: colors.textInverse },
  coral: { backgroundColor: colors.successSoft, color: palette.coralla600 },
  violet: { backgroundColor: colors.infoSoft, color: palette.viola600 },
  warning: { backgroundColor: colors.warningSoft, color: colors.warning },
  danger: { backgroundColor: colors.dangerSoft, color: colors.danger },
};

export default function Chip({
  children,
  label,
  variant = 'neutral',
  icon,
  selected = false,
  onPress,
  style,
  textStyle,
  accessibilityLabel,
}) {
  const Component = onPress ? Pressable : View;
  const paletteForVariant = selected ? VARIANTS.ink : (VARIANTS[variant] || VARIANTS.neutral);
  const content = label ?? children;
  if (content == null || content === '') {
    throw new Error('Chip requires label or children.');
  }

  const baseAccessibilityProps = {
    accessibilityLabel: accessibilityLabel || (typeof content === 'string' ? content : undefined),
    accessibilityState: { selected },
  };
  const interactiveProps = onPress
    ? {
      ...baseAccessibilityProps,
      accessibilityRole: 'button',
      hitSlop: touch.hitSlop,
      onPress,
    }
    : {
      ...baseAccessibilityProps,
      accessibilityRole: 'text',
    };

  return (
    <Component
      {...interactiveProps}
      style={onPress
        ? ({ pressed }) => [
          styles.base,
          {
            backgroundColor: pressed && !selected
              ? colors.borderSubtle
              : paletteForVariant.backgroundColor,
            opacity: pressed ? 0.78 : 1,
          },
          style,
        ]
        : [
          styles.base,
          { backgroundColor: paletteForVariant.backgroundColor },
          style,
        ]}
    >
      {renderIcon(icon, { color: paletteForVariant.color, size: 14, strokeWidth: 2 })}
      <Text style={[styles.label, { color: paletteForVariant.color }, textStyle]}>
        {content}
      </Text>
    </Component>
  );
}

const styles = StyleSheet.create({
  base: {
    alignItems: 'center',
    alignSelf: 'flex-start',
    borderRadius: radii.full,
    flexDirection: 'row',
    gap: spacing[2],
    minHeight: 28,
    paddingHorizontal: spacing[4],
    paddingVertical: spacing[2],
  },
  label: {
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.xs,
    fontWeight: typography.weight.semibold,
    letterSpacing: typography.tracking.wide,
    lineHeight: Math.round(typography.size.xs * typography.lineHeight.snug),
  },
});
