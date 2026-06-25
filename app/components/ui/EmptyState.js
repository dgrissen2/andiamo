import React from 'react';
import { CircleDashed } from 'lucide-react-native';
import { StyleSheet, Text, View } from 'react-native';
import { colors, radii, spacing, typography } from '../../theme/tokens';
import { renderIcon } from './iconUtils';

export default function EmptyState({
  icon = CircleDashed,
  title,
  message,
  action,
  compact = false,
  style,
}) {
  return (
    <View style={[styles.container, compact && styles.compact, style]}>
      <View style={styles.iconSlot}>
        {renderIcon(icon, { color: colors.textMuted, size: compact ? 22 : 28, strokeWidth: 2 })}
      </View>
      <View style={[styles.copy, compact && styles.copyCompact]}>
        <Text style={styles.title}>{title}</Text>
        {message ? <Text style={styles.message}>{message}</Text> : null}
      </View>
      {action ? <View style={styles.action}>{action}</View> : null}
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    alignItems: 'center',
    backgroundColor: colors.surface,
    borderColor: colors.borderSubtle,
    borderRadius: radii.lg,
    borderWidth: 1,
    gap: spacing[4],
    padding: spacing[7],
  },
  compact: {
    alignItems: 'flex-start',
    flexDirection: 'row',
    padding: spacing[5],
  },
  iconSlot: {
    alignItems: 'center',
    backgroundColor: colors.accentSoft,
    borderRadius: radii.full,
    height: 48,
    justifyContent: 'center',
    width: 48,
  },
  copy: {
    alignItems: 'center',
    gap: spacing[2],
  },
  copyCompact: {
    alignItems: 'flex-start',
    flex: 1,
  },
  title: {
    color: colors.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.lg,
    fontWeight: typography.weight.bold,
    textAlign: 'center',
  },
  message: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
    lineHeight: Math.round(typography.size.sm * typography.lineHeight.normal),
    textAlign: 'center',
  },
  action: {
    alignSelf: 'stretch',
  },
});
