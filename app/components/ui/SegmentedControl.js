import React from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { colors, radii, shadows, spacing, typography, touch } from '../../theme/tokens';
import { renderIcon } from './iconUtils';

export default function SegmentedControl({
  options,
  value,
  onChange = () => {},
  style,
  segmentStyle,
  labelStyle,
  accessibilityLabel,
  tone = 'light',
}) {
  const isDark = tone === 'dark';
  const hasBadge = (badge) =>
    (typeof badge === 'number' && badge > 0)
      || (typeof badge === 'string' && badge.trim().length > 0);

  return (
    <View
      accessibilityLabel={accessibilityLabel}
      accessibilityRole="tablist"
      style={[styles.container, isDark && styles.containerDark, style]}
    >
      {options.map((option) => {
        const active = option.value === value;
        const label = option.label || option.value;
        return (
          <Pressable
            key={option.value}
            accessibilityRole="tab"
            accessibilityLabel={label}
            accessibilityState={{ selected: active }}
            hitSlop={touch.hitSlop}
            onPress={() => onChange(option.value)}
            style={({ pressed }) => [
              styles.segment,
              active && (isDark ? styles.segmentActiveDark : styles.segmentActive),
              pressed && !active && (isDark ? styles.segmentPressedDark : styles.segmentPressed),
              segmentStyle,
            ]}
          >
            {renderIcon(option.icon, {
              color: active ? colors.text : (isDark ? colors.timer.textMuted : colors.accent),
              size: 16,
              strokeWidth: 2,
            })}
            <Text
              numberOfLines={1}
              style={[
                styles.label,
                active
                  ? styles.labelActive
                  : (isDark ? styles.labelInactiveDark : styles.labelInactive),
                labelStyle,
              ]}
            >
              {label}
            </Text>
            {hasBadge(option.badge) ? (
              <View style={styles.badge}>
                <Text style={styles.badgeText}>{option.badge}</Text>
              </View>
            ) : null}
          </Pressable>
        );
      })}
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    backgroundColor: colors.borderSubtle,
    borderRadius: radii.full,
    borderColor: colors.border,
    borderWidth: StyleSheet.hairlineWidth,
    flexDirection: 'row',
    gap: spacing[1],
    padding: spacing[1],
  },
  containerDark: {
    backgroundColor: colors.timer.surface,
  },
  segment: {
    alignItems: 'center',
    borderRadius: radii.full,
    flex: 1,
    flexDirection: 'row',
    gap: spacing[1],
    justifyContent: 'center',
    minHeight: 38,
    paddingHorizontal: spacing[2],
  },
  segmentActive: {
    borderColor: colors.borderStrong,
    borderWidth: StyleSheet.hairlineWidth,
    backgroundColor: colors.overlay,
    ...shadows.xs,
  },
  segmentActiveDark: {
    backgroundColor: colors.timer.text,
    ...shadows.xs,
  },
  segmentPressed: {
    backgroundColor: colors.borderSubtle,
  },
  segmentPressedDark: {
    backgroundColor: colors.timer.surfaceElevated,
  },
  label: {
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
    fontWeight: typography.weight.semibold,
  },
  labelActive: {
    color: colors.text,
  },
  labelInactive: {
    color: colors.accent,
  },
  labelInactiveDark: {
    color: colors.textInverseMuted,
  },
  badge: {
    alignItems: 'center',
    backgroundColor: colors.danger,
    borderRadius: radii.full,
    justifyContent: 'center',
    minWidth: 34,
    paddingHorizontal: spacing[2],
  },
  badgeText: {
    color: colors.textInverse,
    fontSize: typography.size.xs,
    fontWeight: typography.weight.bold,
  },
});
