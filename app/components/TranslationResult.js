import React from 'react';
import { ActivityIndicator, StyleSheet, Text, View } from 'react-native';
import { BookmarkPlus, Check, RotateCw, Sparkles, TriangleAlert } from 'lucide-react-native';
import { Button, Card, Chip } from './ui';
import { colors, radii, spacing, typography } from '../theme/tokens';
import { getVisibleTranslationError } from '../utils/translationErrors';

const B1_PRIORITIES = [
  { value: 'B1_CORE', label: 'Core' },
  { value: 'B1_PLUS', label: 'Plus' },
  { value: 'B1_NA', label: 'N/A' },
];

export default function TranslationResult({
  result,
  isLoading,
  error,
  onSave,
  isSaved,
  saveMessage,
  onRetry,
  canonicalKey,
  activePriority,
  onMarkPriority,
}) {
  if (isLoading) {
    return (
      <Card variant="overlay" padding="lg" style={styles.container}>
        <ActivityIndicator size="large" color={colors.accent} />
        <Text style={styles.loadingText}>Translating...</Text>
      </Card>
    );
  }

  if (error) {
    const visibleError = getVisibleTranslationError(error);
    return (
      <Card variant="overlay" padding="lg" style={styles.container}>
        <View style={styles.stateIcon}>
          <TriangleAlert color={colors.danger} size={22} strokeWidth={2} />
        </View>
        <Text style={styles.errorText}>{visibleError}</Text>
        {onRetry && (
          <Button title="Retry" variant="secondary" iconLeft={RotateCw} onPress={onRetry} />
        )}
      </Card>
    );
  }

  if (!result) return null;

  const verb = result.verb_analysis;

  return (
    <Card variant="overlay" padding="lg" style={styles.container}>
      <Text style={styles.translation}>{result.translation}</Text>

      {result.example_sentence ? (
        <View style={styles.exampleSection}>
          <Text style={styles.sectionLabel}>Example</Text>
          <Text style={styles.exampleItalian}>{result.example_sentence}</Text>
          <Text style={styles.exampleEnglish}>{result.example_translation}</Text>
        </View>
      ) : null}

      {verb?.is_verb ? (
        <View style={styles.verbSection}>
          <View style={styles.verbHeading}>
            <Sparkles color={colors.info} size={16} strokeWidth={2} />
            <Text style={styles.sectionLabel}>Verb Info</Text>
          </View>
          {verb.infinitive ? (
            <Text style={styles.verbDetail}>Infinitive: {verb.infinitive}</Text>
          ) : null}
          {verb.tense_description ? (
            <Text style={styles.verbDetail}>Tense: {verb.tense_description}</Text>
          ) : null}
          {verb.irregular_present ? (
            <Text style={styles.verbDetail}>Irregular present: {verb.irregular_present}</Text>
          ) : null}
          {verb.past_participle ? (
            <Text style={styles.verbDetail}>Past participle: {verb.past_participle}</Text>
          ) : null}
          {verb.passato_prossimo_example ? (
            <Text style={styles.verbDetail}>
              Passato prossimo: {verb.passato_prossimo_example}
              {verb.passato_prossimo_auxiliary ? ` (${verb.passato_prossimo_auxiliary})` : ''}
            </Text>
          ) : null}
        </View>
      ) : null}

      {onSave && (
        isSaved ? (
          <Chip
            label="Saved"
            icon={Check}
            variant="coral"
            style={styles.saveButton}
            accessibilityLabel="Saved to vocabulary"
          />
        ) : (
          <Button
            title="Save to Vocabulary"
            variant="primary"
            size="sm"
            iconLeft={BookmarkPlus}
            onPress={onSave}
            style={styles.saveButton}
          />
        )
      )}
      {onMarkPriority ? (
        <View style={styles.prioritySection}>
          <Text style={styles.sectionLabel}>B1 priority</Text>
          <View style={styles.priorityButtons}>
            {B1_PRIORITIES.map(({ value, label }) => (
              <Button
                key={value}
                title={label}
                variant={activePriority === value ? 'primary' : 'secondary'}
                size="sm"
                onPress={() => onMarkPriority(value)}
                style={styles.priorityButton}
                accessibilityLabel={`Mark as B1 ${label}`}
              />
            ))}
          </View>
        </View>
      ) : null}
      {saveMessage ? (
        <Text style={styles.srsMessage}>{saveMessage}</Text>
      ) : null}
    </Card>
  );
}

const styles = StyleSheet.create({
  container: {
    gap: spacing[4],
  },
  loadingText: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.base,
    marginTop: spacing[2],
    textAlign: 'center',
  },
  stateIcon: {
    alignItems: 'center',
    alignSelf: 'center',
    backgroundColor: colors.dangerSoft,
    borderRadius: radii.full,
    height: 44,
    justifyContent: 'center',
    width: 44,
  },
  errorText: {
    color: colors.danger,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.md,
    lineHeight: Math.round(typography.size.md * typography.lineHeight.normal),
    textAlign: 'center',
  },
  translation: {
    color: colors.text,
    fontFamily: typography.fontFamily.serif,
    fontSize: typography.size['2xl'],
    fontWeight: typography.weight.bold,
    lineHeight: Math.round(typography.size['2xl'] * typography.lineHeight.snug),
  },
  exampleSection: {
    gap: spacing[2],
  },
  sectionLabel: {
    color: colors.textSubtle,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.xs,
    fontWeight: typography.weight.semibold,
    letterSpacing: 0,
    textTransform: 'uppercase',
  },
  exampleItalian: {
    color: colors.text,
    fontFamily: typography.fontFamily.serif,
    fontSize: typography.size.lg,
    fontStyle: 'italic',
    lineHeight: Math.round(typography.size.lg * typography.lineHeight.normal),
  },
  exampleEnglish: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.md,
    lineHeight: Math.round(typography.size.md * typography.lineHeight.normal),
  },
  verbSection: {
    backgroundColor: colors.infoSoft,
    borderColor: colors.borderSubtle,
    borderRadius: radii.md,
    borderWidth: 1,
    gap: spacing[2],
    padding: spacing[4],
  },
  verbHeading: {
    alignItems: 'center',
    flexDirection: 'row',
    gap: spacing[2],
  },
  verbDetail: {
    color: colors.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.md,
    lineHeight: Math.round(typography.size.md * typography.lineHeight.normal),
  },
  saveButton: {
    alignSelf: 'flex-start',
  },
  prioritySection: {
    gap: spacing[2],
  },
  priorityButtons: {
    flexDirection: 'row',
    gap: spacing[2],
  },
  priorityButton: {
    flex: 1,
  },
  srsMessage: {
    color: colors.warning,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
    fontStyle: 'italic',
    lineHeight: Math.round(typography.size.sm * typography.lineHeight.normal),
  },
});
