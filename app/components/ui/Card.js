import React from 'react';
import { StyleSheet, View } from 'react-native';
import { colors, radii, shadows, spacing } from '../../theme/tokens';

const VARIANTS = {
  elevated: {
    backgroundColor: colors.surface,
    borderColor: 'transparent',
    shadow: shadows.sm,
  },
  flat: {
    backgroundColor: colors.surface,
    borderColor: colors.borderSubtle,
    shadow: shadows.none,
  },
  overlay: {
    backgroundColor: colors.overlay,
    borderColor: colors.borderSubtle,
    shadow: shadows.xs,
  },
  inverse: {
    backgroundColor: colors.inverse,
    borderColor: colors.inverse,
    shadow: shadows.md,
  },
};

export default function Card({
  children,
  variant = 'elevated',
  padding = 'md',
  style,
  ...viewProps
}) {
  const variantColors = VARIANTS[variant] || VARIANTS.elevated;
  const paddingMap = {
    none: 0,
    sm: spacing[4],
    md: spacing[5],
    lg: spacing[6],
  };
  const cardPadding = typeof padding === 'number' ? padding : (paddingMap[padding] ?? paddingMap.md);

  return (
    <View
      {...viewProps}
      style={[
        styles.base,
        variantColors.shadow,
        {
          backgroundColor: variantColors.backgroundColor,
          borderColor: variantColors.borderColor,
          padding: cardPadding,
        },
        style,
      ]}
    >
      {children}
    </View>
  );
}

const styles = StyleSheet.create({
  base: {
    borderRadius: radii.lg,
    borderWidth: 1,
  },
});
