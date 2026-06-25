import React from 'react';
import { Pressable, StyleSheet } from 'react-native';
import { colors, palette, radii, spacing, touch } from '../../theme/tokens';
import { renderIcon } from './iconUtils';

const VARIANTS = {
  ghost: { backgroundColor: 'transparent', pressedBackgroundColor: colors.accentSoft, color: colors.text },
  soft: { backgroundColor: colors.surface, pressedBackgroundColor: colors.accentSoft, color: colors.text },
  solid: { backgroundColor: colors.inverse, pressedBackgroundColor: palette.ink900, color: colors.textInverse },
  danger: { backgroundColor: colors.danger, pressedBackgroundColor: colors.dangerPressed, color: colors.textInverse },
};

const SIZES = {
  sm: { box: 36, icon: 17 },
  md: { box: 44, icon: 20 },
  lg: { box: 52, icon: 24 },
};

export default function IconButton({
  icon,
  variant = 'ghost',
  size = 'md',
  disabled = false,
  accessibilityLabel,
  accessibilityState,
  style,
  ...pressableProps
}) {
  if (!accessibilityLabel) {
    throw new Error('IconButton requires accessibilityLabel.');
  }

  const variantColors = VARIANTS[variant] || VARIANTS.ghost;
  const metrics = SIZES[size] || SIZES.md;
  const mergedAccessibilityState = {
    ...accessibilityState,
    disabled,
  };

  return (
    <Pressable
      {...pressableProps}
      accessibilityRole="button"
      accessibilityLabel={accessibilityLabel}
      accessibilityState={mergedAccessibilityState}
      disabled={disabled}
      hitSlop={touch.hitSlop}
      style={({ pressed }) => [
        styles.base,
        {
          width: metrics.box,
          height: metrics.box,
          backgroundColor: pressed ? variantColors.pressedBackgroundColor : variantColors.backgroundColor,
          opacity: disabled ? 0.48 : 1,
        },
        style,
      ]}
    >
      {renderIcon(icon, { color: variantColors.color, size: metrics.icon, strokeWidth: 2 })}
    </Pressable>
  );
}

const styles = StyleSheet.create({
  base: {
    alignItems: 'center',
    borderRadius: radii.full,
    justifyContent: 'center',
    padding: spacing[2],
  },
});
