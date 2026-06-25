import React from 'react';
import { StyleSheet, Text, TextInput, View } from 'react-native';
import { colors, radii, spacing, typography } from '../../theme/tokens';

export default function TextField({
  label,
  hint,
  error,
  style,
  inputStyle,
  multiline = false,
  accessibilityLabel,
  accessibilityHint,
  placeholderTextColor,
  ...inputProps
}) {
  const describedBy = error || hint;

  return (
    <View style={[styles.container, style]}>
      {label ? <Text style={styles.label}>{label}</Text> : null}
      <TextInput
        {...inputProps}
        accessibilityLabel={accessibilityLabel || label}
        accessibilityHint={describedBy ?? accessibilityHint}
        multiline={multiline}
        placeholderTextColor={placeholderTextColor ?? colors.textSubtle}
        style={[
          styles.input,
          multiline && styles.multiline,
          error && styles.inputError,
          inputStyle,
        ]}
      />
      {describedBy ? (
        <Text style={[styles.hint, error && styles.error]}>{describedBy}</Text>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    gap: spacing[2],
  },
  label: {
    color: colors.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
    fontWeight: typography.weight.semibold,
  },
  input: {
    backgroundColor: colors.overlay,
    borderColor: colors.borderSubtle,
    borderRadius: radii.md,
    borderWidth: 1,
    color: colors.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.base,
    minHeight: 44,
    paddingHorizontal: spacing[4],
    paddingVertical: spacing[3],
  },
  multiline: {
    minHeight: 112,
    textAlignVertical: 'top',
  },
  inputError: {
    borderColor: colors.danger,
  },
  hint: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.xs,
    lineHeight: 15,
  },
  error: {
    color: colors.danger,
  },
});
