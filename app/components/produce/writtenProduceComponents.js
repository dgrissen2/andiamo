import React, { useCallback, useEffect, useState } from 'react';
import {
  Keyboard,
  ScrollView,
  StyleSheet,
  Switch,
  Text,
  TextInput,
  TouchableOpacity,
  View,
} from 'react-native';
import { ArrowRight, CheckCircle } from 'lucide-react-native';
import { Button, Card } from '../ui';
import { colors, radii, spacing, typography } from '../../theme/tokens';
import { B1_PRIORITY_OPTIONS } from '../../services/reviewFilters';
import {
  MIN_PREPOSITION_SENTENCE_FRACTION,
  normalizeProduceAnswer,
  prepDisplay,
  WRITTEN_PRODUCE_BATCH_SIZES,
  WRITTEN_PRODUCE_TENSES,
} from '../../utils/writtenProduceGenerator';

export function WrittenProduceExerciseCard({ exercise, onResult, onNext, isLast }) {
  const [verbAnswer, setVerbAnswer] = useState('');
  const [selectedPrep, setSelectedPrep] = useState(null);
  const [submitted, setSubmitted] = useState(false);
  const [isCorrect, setIsCorrect] = useState(false);

  useEffect(() => {
    setVerbAnswer('');
    setSelectedPrep(null);
    setSubmitted(false);
    setIsCorrect(false);
  }, [exercise.id]);

  const canSubmit = verbAnswer.trim()
    && (!exercise.hasPrepSlot || selectedPrep !== null)
    && !submitted;

  const handleSubmit = useCallback(() => {
    if (!canSubmit) return;
    Keyboard.dismiss();
    const verbOk = normalizeProduceAnswer(verbAnswer) === normalizeProduceAnswer(exercise.expectedVerb);
    const prepOk = !exercise.hasPrepSlot || selectedPrep === exercise.expectedPrep;
    const correct = verbOk && prepOk;
    setIsCorrect(correct);
    setSubmitted(true);
    onResult(correct);
  }, [canSubmit, exercise, onResult, selectedPrep, verbAnswer]);

  return (
    <ScrollView
      style={styles.container}
      contentContainerStyle={styles.exerciseContent}
      keyboardShouldPersistTaps="handled"
    >
      <Card variant="overlay" padding="lg" style={styles.exerciseCard}>
        <View style={styles.exerciseMetaRow}>
          <Text style={styles.variantPill}>
            {exercise.variantNumber}/{exercise.variantTotal}
          </Text>
          <Text style={styles.tensePill}>{exercise.tense} · {exercise.person}</Text>
        </View>

        <Text style={styles.targetLabel}>English target</Text>
        <Text style={styles.targetText}>{exercise.targetEnglish}</Text>

        <View style={styles.scaffoldRow}>
          {exercise.scaffold.map((part, index) => {
            if (part.type === 'verbBlank') {
              return (
                <TextInput
                  key={`${exercise.id}-verb-${index}`}
                  style={[
                    styles.inlineInput,
                    submitted && (
                      normalizeProduceAnswer(verbAnswer) === normalizeProduceAnswer(exercise.expectedVerb)
                        ? styles.inlineInputCorrect
                        : styles.inlineInputIncorrect
                    ),
                  ]}
                  value={verbAnswer}
                  onChangeText={setVerbAnswer}
                  placeholder="____"
                  autoCapitalize="none"
                  autoCorrect={false}
                  editable={!submitted}
                  placeholderTextColor={colors.textSubtle}
                />
              );
            }
            if (part.type === 'prepBlank') {
              return (
                <View
                  key={`${exercise.id}-prep-${index}`}
                  style={[
                    styles.prepBlank,
                    submitted && (
                      selectedPrep === exercise.expectedPrep
                        ? styles.prepBlankCorrect
                        : styles.prepBlankIncorrect
                    ),
                  ]}
                >
                  <Text style={styles.prepBlankText}>
                    {selectedPrep === null ? '?' : prepDisplay(selectedPrep)}
                  </Text>
                </View>
              );
            }
            return (
              <View key={`${exercise.id}-text-${index}`} style={styles.wordChip}>
                <Text style={styles.wordChipText}>{part.text}</Text>
              </View>
            );
          })}
        </View>

        {exercise.hasPrepSlot && !submitted && (
          <View style={styles.prepOptions}>
            {exercise.prepOptions.map((option) => (
              <TouchableOpacity
                key={option}
                accessibilityRole="button"
                accessibilityLabel={prepDisplay(option)}
                style={[
                  styles.prepOption,
                  selectedPrep === option && styles.prepOptionSelected,
                ]}
                onPress={() => setSelectedPrep(option)}
              >
                <Text
                  style={[
                    styles.prepOptionText,
                    selectedPrep === option && styles.prepOptionTextSelected,
                  ]}
                >
                  {prepDisplay(option)}
                </Text>
              </TouchableOpacity>
            ))}
          </View>
        )}

        {!submitted && (
          <Button
            title="Check"
            variant="accent"
            iconLeft={CheckCircle}
            onPress={handleSubmit}
            disabled={!canSubmit}
            fullWidth
          />
        )}

        {submitted && (
          <View style={styles.feedback}>
            <Text style={[styles.feedbackTitle, isCorrect ? styles.correctText : styles.incorrectText]}>
              {isCorrect ? 'Correct' : 'Review this one'}
            </Text>
            <Text style={styles.answerText}>{exercise.answer}</Text>
            <Text style={styles.detailText}>
              Verb: {exercise.expectedVerb}
              {exercise.hasPrepSlot ? ` · Prep: ${prepDisplay(exercise.expectedPrep)}` : ''}
            </Text>
            <Button
              title={isLast ? 'Results' : 'Next'}
              variant="accent"
              iconRight={ArrowRight}
              onPress={onNext}
              fullWidth
            />
          </View>
        )}
      </Card>
    </ScrollView>
  );
}

export function WrittenProduceSettingsPanel({ settings, categories, onSave, onCancel }) {
  const [draft, setDraft] = useState(settings);

  const toggleTense = useCallback((tense) => {
    setDraft((current) => {
      const hasTense = current.tenses.includes(tense);
      const nextTenses = hasTense
        ? current.tenses.filter((item) => item !== tense)
        : [...current.tenses, tense];
      if (nextTenses.length === 0) return current;
      return { ...current, tenses: nextTenses };
    });
  }, []);

  const toggleCategory = useCallback((category) => {
    setDraft((current) => {
      const currentCategories = current.categories || [];
      const nextCategories = currentCategories.includes(category)
        ? currentCategories.filter((item) => item !== category)
        : [...currentCategories, category];
      return { ...current, categories: nextCategories };
    });
  }, []);

  const toggleB1Priority = useCallback((priority) => {
    setDraft((current) => {
      const currentPriorities = current.b1Priorities || [];
      const nextPriorities = currentPriorities.includes(priority)
        ? currentPriorities.filter((item) => item !== priority)
        : [...currentPriorities, priority];
      if (nextPriorities.length === 0) return current;
      return { ...current, b1Priorities: nextPriorities };
    });
  }, []);

  return (
    <ScrollView contentContainerStyle={styles.settingsContent}>
      <Card variant="overlay" padding="lg" style={styles.settingsPanel}>
        <Text style={styles.settingsTitle}>Produce Settings</Text>

        <View style={styles.settingsBlock}>
          <Text style={styles.settingsHeading}>Words per set</Text>
          <View style={styles.choiceRow}>
            {WRITTEN_PRODUCE_BATCH_SIZES.map((size) => (
              <TouchableOpacity
                key={size}
                accessibilityRole="button"
                accessibilityLabel={`${size} words`}
                style={[
                  styles.batchChoice,
                  draft.batchSize === size && styles.batchChoiceSelected,
                ]}
                onPress={() => setDraft((current) => ({ ...current, batchSize: size }))}
              >
                <Text
                  style={[
                    styles.batchChoiceText,
                    draft.batchSize === size && styles.batchChoiceTextSelected,
                  ]}
                >
                  {size}
                </Text>
              </TouchableOpacity>
            ))}
          </View>
          <Text style={styles.settingsNote}>
            Each word creates three consecutive sentences. At least {Math.round(MIN_PREPOSITION_SENTENCE_FRACTION * 100)}% use preposition slots when enough reviewed verbs match the source list.
          </Text>
        </View>

        <View style={styles.settingsBlock}>
          <Text style={styles.settingsHeading}>B1 priority</Text>
          <View style={styles.chipGrid}>
            {B1_PRIORITY_OPTIONS.map((priority) => {
              const selected = (draft.b1Priorities || []).includes(priority);
              return (
                <TouchableOpacity
                  key={priority}
                  accessibilityRole="button"
                  accessibilityLabel={priority}
                  accessibilityState={{ selected }}
                  style={[
                    styles.filterChip,
                    selected && styles.filterChipSelected,
                  ]}
                  onPress={() => toggleB1Priority(priority)}
                >
                  <Text
                    style={[
                      styles.filterChipText,
                      selected && styles.filterChipTextSelected,
                    ]}
                  >
                    {priority}
                  </Text>
                </TouchableOpacity>
              );
            })}
          </View>
        </View>

        <View style={styles.settingsBlock}>
          <Text style={styles.settingsHeading}>Vocab categories</Text>
          <View style={styles.settingsRow}>
            <Text style={styles.settingsLabel}>All reviewed categories</Text>
            <Switch
              value={(draft.categories || []).length === 0}
              onValueChange={() => setDraft((current) => ({ ...current, categories: [] }))}
              trackColor={{ false: colors.border, true: colors.accent }}
            />
          </View>
          {categories.map((category) => (
            <View key={category.key} style={styles.settingsRow}>
              <Text style={styles.settingsLabel}>
                {category.label} ({category.count})
              </Text>
              <Switch
                value={(draft.categories || []).includes(category.key)}
                onValueChange={() => toggleCategory(category.key)}
                trackColor={{ false: colors.border, true: colors.accent }}
              />
            </View>
          ))}
        </View>

        <View style={styles.settingsBlock}>
          <Text style={styles.settingsHeading}>Tenses</Text>
          <View style={styles.chipGrid}>
            {WRITTEN_PRODUCE_TENSES.map((tense) => {
              const selected = draft.tenses.includes(tense);
              return (
                <TouchableOpacity
                  key={tense}
                  accessibilityRole="button"
                  accessibilityLabel={tense}
                  accessibilityState={{ selected }}
                  style={[
                    styles.filterChip,
                    selected && styles.filterChipSelected,
                  ]}
                  onPress={() => toggleTense(tense)}
                >
                  <Text
                    style={[
                      styles.filterChipText,
                      selected && styles.filterChipTextSelected,
                    ]}
                  >
                    {tense}
                  </Text>
                </TouchableOpacity>
              );
            })}
          </View>
        </View>

        <View style={styles.settingsActions}>
          <Button title="Cancel" variant="secondary" onPress={onCancel} style={styles.settingsAction} />
          <Button title="Done" variant="accent" onPress={() => onSave(draft)} style={styles.settingsAction} />
        </View>
      </Card>
    </ScrollView>
  );
}

export const styles = StyleSheet.create({
  container: {
    flex: 1,
  },
  centered: {
    alignItems: 'center',
    flex: 1,
    justifyContent: 'center',
    padding: spacing[6],
  },
  loadingText: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.base,
    marginTop: spacing[4],
  },
  header: {
    alignItems: 'center',
    flexDirection: 'row',
    justifyContent: 'space-between',
    paddingHorizontal: spacing[5],
    paddingTop: spacing[2],
  },
  kicker: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
    fontWeight: typography.weight.semibold,
    textTransform: 'uppercase',
  },
  progress: {
    color: colors.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.lg,
    fontWeight: typography.weight.bold,
  },
  coverageText: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.xs,
    marginHorizontal: spacing[5],
    marginTop: spacing[2],
  },
  exerciseContent: {
    padding: spacing[5],
    paddingBottom: spacing[10],
  },
  exerciseCard: {
    gap: spacing[5],
  },
  exerciseMetaRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing[2],
    justifyContent: 'center',
  },
  variantPill: {
    backgroundColor: colors.accentSoft,
    borderRadius: radii.full,
    color: colors.accent,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.xs,
    fontWeight: typography.weight.bold,
    paddingHorizontal: spacing[3],
    paddingVertical: spacing[1],
  },
  tensePill: {
    backgroundColor: colors.surface,
    borderRadius: radii.full,
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.xs,
    fontWeight: typography.weight.semibold,
    paddingHorizontal: spacing[3],
    paddingVertical: spacing[1],
  },
  targetLabel: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.xs,
    fontWeight: typography.weight.semibold,
    textAlign: 'center',
    textTransform: 'uppercase',
  },
  targetText: {
    color: colors.text,
    fontFamily: typography.fontFamily.serif,
    fontSize: typography.size.xl,
    lineHeight: Math.round(typography.size.xl * typography.lineHeight.snug),
    textAlign: 'center',
  },
  scaffoldRow: {
    alignItems: 'center',
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing[2],
    justifyContent: 'center',
  },
  wordChip: {
    backgroundColor: colors.surface,
    borderColor: colors.border,
    borderRadius: radii.md,
    borderWidth: 1,
    minHeight: 40,
    paddingHorizontal: spacing[3],
    paddingVertical: spacing[2],
  },
  wordChipText: {
    color: colors.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.base,
  },
  inlineInput: {
    backgroundColor: colors.surface,
    borderColor: colors.accent,
    borderRadius: radii.md,
    borderWidth: 1,
    color: colors.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.base,
    minHeight: 40,
    minWidth: 96,
    paddingHorizontal: spacing[3],
    paddingVertical: spacing[2],
    textAlign: 'center',
  },
  inlineInputCorrect: {
    borderColor: colors.success,
  },
  inlineInputIncorrect: {
    borderColor: colors.danger,
  },
  prepBlank: {
    alignItems: 'center',
    backgroundColor: colors.accentSoft,
    borderColor: colors.accent,
    borderRadius: radii.md,
    borderWidth: 1,
    justifyContent: 'center',
    minHeight: 40,
    minWidth: 56,
    paddingHorizontal: spacing[3],
  },
  prepBlankCorrect: {
    borderColor: colors.success,
  },
  prepBlankIncorrect: {
    borderColor: colors.danger,
  },
  prepBlankText: {
    color: colors.accent,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.base,
    fontWeight: typography.weight.bold,
  },
  prepOptions: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing[2],
    justifyContent: 'center',
  },
  prepOption: {
    backgroundColor: colors.surface,
    borderColor: colors.border,
    borderRadius: radii.full,
    borderWidth: 1,
    paddingHorizontal: spacing[4],
    paddingVertical: spacing[2],
  },
  prepOptionSelected: {
    backgroundColor: colors.accent,
    borderColor: colors.accent,
  },
  prepOptionText: {
    color: colors.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
    fontWeight: typography.weight.semibold,
  },
  prepOptionTextSelected: {
    color: colors.textInverse,
  },
  feedback: {
    gap: spacing[3],
  },
  feedbackTitle: {
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.lg,
    fontWeight: typography.weight.bold,
    textAlign: 'center',
  },
  correctText: {
    color: colors.success,
  },
  incorrectText: {
    color: colors.danger,
  },
  answerText: {
    color: colors.text,
    fontFamily: typography.fontFamily.serif,
    fontSize: typography.size.lg,
    lineHeight: Math.round(typography.size.lg * typography.lineHeight.normal),
    textAlign: 'center',
  },
  detailText: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
    textAlign: 'center',
  },
  emptyActions: {
    gap: spacing[3],
    width: '100%',
  },
  settingsContent: {
    padding: spacing[5],
    paddingBottom: spacing[10],
  },
  settingsPanel: {
    gap: spacing[6],
  },
  settingsTitle: {
    color: colors.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.xl,
    fontWeight: typography.weight.bold,
    textAlign: 'center',
  },
  settingsBlock: {
    gap: spacing[3],
  },
  settingsHeading: {
    color: colors.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.base,
    fontWeight: typography.weight.bold,
  },
  settingsNote: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.xs,
    lineHeight: Math.round(typography.size.xs * typography.lineHeight.normal),
  },
  choiceRow: {
    flexDirection: 'row',
    gap: spacing[3],
  },
  chipGrid: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing[2],
  },
  batchChoice: {
    alignItems: 'center',
    backgroundColor: colors.surface,
    borderColor: colors.border,
    borderRadius: radii.md,
    borderWidth: 1,
    flex: 1,
    minHeight: 44,
    justifyContent: 'center',
  },
  batchChoiceSelected: {
    backgroundColor: colors.accent,
    borderColor: colors.accent,
  },
  batchChoiceText: {
    color: colors.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.base,
    fontWeight: typography.weight.bold,
  },
  batchChoiceTextSelected: {
    color: colors.textInverse,
  },
  settingsRow: {
    alignItems: 'center',
    borderBottomColor: colors.borderSubtle,
    borderBottomWidth: StyleSheet.hairlineWidth,
    flexDirection: 'row',
    justifyContent: 'space-between',
    minHeight: 44,
  },
  settingsLabel: {
    color: colors.text,
    flex: 1,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.base,
    paddingRight: spacing[3],
  },
  filterChip: {
    alignItems: 'center',
    backgroundColor: colors.surface,
    borderColor: colors.border,
    borderRadius: radii.full,
    borderWidth: 1,
    minHeight: 36,
    paddingHorizontal: spacing[3],
    paddingVertical: spacing[2],
  },
  filterChipSelected: {
    backgroundColor: colors.accent,
    borderColor: colors.accent,
  },
  filterChipText: {
    color: colors.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
    fontWeight: typography.weight.semibold,
  },
  filterChipTextSelected: {
    color: colors.textInverse,
  },
  settingsActions: {
    flexDirection: 'row',
    gap: spacing[3],
  },
  settingsAction: {
    flex: 1,
  },
});
