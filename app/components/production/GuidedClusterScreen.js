import React from 'react';
import { ScrollView, StyleSheet, Text, View } from 'react-native';
import { ArrowRight, Layers, SkipForward } from 'lucide-react-native';
import { Button, Chip } from '../ui';
import { colors, spacing, typography } from '../../theme/tokens';

/**
 * GuidedClusterScreen (§11.8, E.5).
 *
 * Renders the cluster intro: category title + word grid + start CTA.
 * Pure presentational — caller wires onStart to begin the cluster session.
 */
export default function GuidedClusterScreen({ cluster, onStart, onSkip }) {
  if (!cluster) return null;
  const words = cluster.words || cluster.target_words?.map((k) => ({ key: k })) || [];

  return (
    <ScrollView style={styles.container} contentContainerStyle={styles.content}>
      <Chip label="Related practice" icon={Layers} variant="violet" />
      <Text style={styles.title}>{_titleCase(cluster.category || 'Practice')}</Text>
      <Text style={styles.subtitle}>
        Practice these {words.length} overdue words together
      </Text>

      <View style={styles.grid}>
        {words.map((w) => (
          <Chip key={w.key} label={w.key} variant="neutral" />
        ))}
      </View>

      <Button
        title="Start practice"
        variant="accent"
        iconRight={ArrowRight}
        onPress={onStart}
        style={styles.actionButton}
      />
      {onSkip && (
        <Button
          title="Skip these words"
          variant="ghost"
          iconLeft={SkipForward}
          onPress={onSkip}
          style={styles.actionButton}
        />
      )}
    </ScrollView>
  );
}

function _titleCase(s) {
  if (!s) return '';
  return s.charAt(0).toUpperCase() + s.slice(1);
}

const styles = StyleSheet.create({
  container: { flex: 1 },
  content: {
    alignItems: 'center',
    gap: spacing[5],
    padding: spacing[6],
  },
  title: {
    color: colors.text,
    fontFamily: typography.fontFamily.serif,
    fontSize: typography.size['3xl'],
    fontWeight: typography.weight.bold,
    lineHeight: Math.round(typography.size['3xl'] * typography.lineHeight.snug),
    textAlign: 'center',
  },
  subtitle: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.md,
    lineHeight: Math.round(typography.size.md * typography.lineHeight.normal),
    textAlign: 'center',
  },
  grid: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing[3],
    justifyContent: 'center',
  },
  actionButton: {
    maxWidth: 320,
    width: '100%',
  },
});
