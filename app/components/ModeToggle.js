import React from 'react';
import { StyleSheet } from 'react-native';
import { SegmentedControl } from './ui';
import { spacing } from '../theme/tokens';

const MODES = [
  { key: 'lessons', label: 'Lessons' },
  { key: 'dictionary', label: 'Dict' },
  { key: 'review', label: 'Review' },
  { key: 'timer', label: 'Timer' },
];

function badgeForCount(count) {
  if (count > 99) return '99+';
  return count > 0 ? count : undefined;
}

export default function ModeToggle({ mode, onModeChange, badgeCounts = {}, style }) {
  const isDark = mode === 'timer';
  const options = MODES.map((m) => ({
    value: m.key,
    label: m.label,
    badge: badgeForCount(badgeCounts[m.key]),
  }));

  return (
    <SegmentedControl
      accessibilityLabel="Main app mode"
      value={mode}
      onChange={onModeChange}
      options={options}
      style={[styles.container, style]}
      tone={isDark ? 'dark' : 'light'}
    />
  );
}

const styles = StyleSheet.create({
  container: {
    marginHorizontal: spacing[5],
    marginVertical: spacing[3],
  },
});
