import React from 'react';
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from 'react-native';
import { colors, palette, radii, spacing, typography, touch } from '../../theme/tokens';
import { renderIcon } from './iconUtils';

const VARIANTS = {
  primary: {
    backgroundColor: colors.inverse,
    borderColor: colors.inverse,
    color: colors.textInverse,
    pressedBackgroundColor: palette.ink900,
  },
  accent: {
    backgroundColor: colors.accent,
    borderColor: colors.accent,
    color: colors.textInverse,
    pressedBackgroundColor: colors.accentHover,
  },
  secondary: {
    backgroundColor: colors.surface,
    borderColor: colors.border,
    color: colors.text,
    pressedBackgroundColor: colors.accentSoft,
  },
  ghost: {
    backgroundColor: 'transparent',
    borderColor: 'transparent',
    color: colors.text,
    pressedBackgroundColor: colors.accentSoft,
  },
  danger: {
    backgroundColor: colors.danger,
    borderColor: colors.danger,
    color: colors.textInverse,
    pressedBackgroundColor: colors.dangerPressed,
  },
};

const SIZES = {
  sm: { minHeight: 36, paddingHorizontal: spacing[4], fontSize: typography.size.sm, icon: 16 },
  md: { minHeight: 44, paddingHorizontal: spacing[5], fontSize: typography.size.base, icon: 18 },
  lg: { minHeight: 52, paddingHorizontal: spacing[6], fontSize: typography.size.md, icon: 20 },
};

export default function Button({
  children,
  title,
  variant = 'primary',
  size = 'md',
  iconLeft,
  iconRight,
  iconColor,
  disabled = false,
  loading = false,
  fullWidth = false,
  style,
  textStyle,
  accessibilityLabel,
  accessibilityState,
  ...pressableProps
}) {
  const variantColors = VARIANTS[variant] || VARIANTS.primary;
  const metrics = SIZES[size] || SIZES.md;
  const isDisabled = disabled || loading;
  const label = title ?? children;
  const resolvedIconColor = iconColor || variantColors.color;
  const hasTextLabel = typeof label === 'string' || typeof label === 'number';
  if (!loading && (label == null || label === '')) {
    throw new Error('Button requires title or children.');
  }
  if (!loading && !hasTextLabel) {
    throw new Error('Button title or children must be text.');
  }
  const derivedAccessibilityLabel = hasTextLabel ? String(label) : undefined;

  const mergedAccessibilityState = {
    ...accessibilityState,
    disabled: isDisabled,
    busy: loading,
  };

  return (
    <Pressable
      {...pressableProps}
      accessibilityRole="button"
      accessibilityLabel={accessibilityLabel || derivedAccessibilityLabel || (loading ? 'Loading' : undefined)}
      accessibilityState={mergedAccessibilityState}
      disabled={isDisabled}
      hitSlop={touch.hitSlop}
      style={({ pressed }) => [
        styles.base,
        {
          minHeight: metrics.minHeight,
          paddingHorizontal: metrics.paddingHorizontal,
          backgroundColor: pressed ? variantColors.pressedBackgroundColor : variantColors.backgroundColor,
          borderColor: variantColors.borderColor,
          opacity: isDisabled ? 0.48 : 1,
        },
        fullWidth && styles.fullWidth,
        style,
      ]}
    >
      {loading ? (
        <ActivityIndicator color={variantColors.color} size="small" />
      ) : (
        <View style={styles.content}>
          {renderIcon(iconLeft, { color: resolvedIconColor, size: metrics.icon, strokeWidth: 2 })}
          <Text
            style={[
              styles.label,
              {
                color: variantColors.color,
                fontSize: metrics.fontSize,
                lineHeight: Math.round(metrics.fontSize * typography.lineHeight.snug),
              },
              textStyle,
            ]}
          >
            {label}
          </Text>
          {renderIcon(iconRight, { color: resolvedIconColor, size: metrics.icon, strokeWidth: 2 })}
        </View>
      )}
    </Pressable>
  );
}

const styles = StyleSheet.create({
  base: {
    alignItems: 'center',
    justifyContent: 'center',
    borderRadius: radii.md,
    borderWidth: 1,
  },
  fullWidth: {
    alignSelf: 'stretch',
  },
  content: {
    alignItems: 'center',
    flexDirection: 'row',
    gap: spacing[3],
    justifyContent: 'center',
  },
  label: {
    fontFamily: typography.fontFamily.sans,
    fontWeight: typography.weight.semibold,
  },
});
