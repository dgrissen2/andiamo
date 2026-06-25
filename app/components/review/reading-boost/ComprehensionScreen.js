import React, { useState } from 'react';
import { Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { ArrowRight, Check, CheckCircle, CircleHelp, X } from 'lucide-react-native';
import { Button, Card, Chip, EmptyState } from '../../ui';
import { colors, radii, spacing, typography } from '../../../theme/tokens';

/**
 * ComprehensionScreen (F.2 / §13.7).
 *
 * Renders multi-choice comprehension questions about the Reading Boost.
 * `questions` shape: [{ q, choices: [str], answer_index: int }]
 */
export default function ComprehensionScreen({ questions, onDone }) {
  const [selections, setSelections] = useState({});
  const [submitted, setSubmitted] = useState(false);

  const handleSelect = (qi, ci) => {
    if (submitted) return;
    setSelections({ ...selections, [qi]: ci });
  };

  const handleSubmit = () => setSubmitted(true);

  if (!questions || questions.length === 0) {
    return (
      <View style={styles.center}>
        <EmptyState
          icon={CircleHelp}
          title="No questions"
          message="No comprehension questions for this passage."
          action={(
            <Button
              title="Continue"
              variant="accent"
              iconRight={ArrowRight}
              onPress={onDone}
              fullWidth
            />
          )}
        />
      </View>
    );
  }

  const allAnswered = questions.every((_, i) => selections[i] !== undefined);

  return (
    <ScrollView style={styles.container} contentContainerStyle={styles.content}>
      <Chip label="Comprehension" icon={CircleHelp} variant="violet" />
      {questions.map((q, qi) => (
        <Card
          key={qi}
          variant="overlay"
          padding="md"
          style={styles.qBlock}
          accessibilityRole="radiogroup"
          accessibilityLabel={q.q}
        >
          <Text style={styles.question}>{q.q}</Text>
          {(q.choices || []).map((c, ci) => {
            const selected = selections[qi] === ci;
            const correct = q.answer_index === ci;
            const showCorrect = submitted && correct;
            const showIncorrect = submitted && selected && !correct;
            return (
              <Pressable
                key={ci}
                accessibilityRole="radio"
                accessibilityLabel={c}
                accessibilityState={{ selected, disabled: submitted }}
                style={[
                  styles.choice,
                  selected && styles.choiceSelected,
                  showCorrect && styles.choiceCorrect,
                  showIncorrect && styles.choiceIncorrect,
                ]}
                onPress={() => handleSelect(qi, ci)}
                disabled={submitted}
              >
                <Text style={styles.choiceText}>{c}</Text>
                {showCorrect ? (
                  <Check color={colors.success} size={18} strokeWidth={2} />
                ) : null}
                {showIncorrect ? (
                  <X color={colors.danger} size={18} strokeWidth={2} />
                ) : null}
              </Pressable>
            );
          })}
        </Card>
      ))}
      {!submitted && (
        <Button
          title="Check answers"
          variant="accent"
          iconLeft={CheckCircle}
          onPress={handleSubmit}
          disabled={!allAnswered}
        />
      )}
      {submitted && (
        <Button
          title="Continue"
          variant="accent"
          iconRight={ArrowRight}
          onPress={onDone}
        />
      )}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
  },
  content: {
    gap: spacing[5],
    padding: spacing[6],
  },
  center: {
    alignItems: 'center',
    flex: 1,
    justifyContent: 'center',
    padding: spacing[8],
  },
  qBlock: {
    gap: spacing[3],
  },
  question: {
    color: colors.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.md,
    fontWeight: typography.weight.semibold,
    lineHeight: Math.round(typography.size.md * typography.lineHeight.normal),
  },
  choice: {
    alignItems: 'center',
    backgroundColor: colors.overlay,
    borderColor: colors.borderSubtle,
    borderRadius: radii.md,
    borderWidth: 1,
    flexDirection: 'row',
    gap: spacing[3],
    justifyContent: 'space-between',
    minHeight: 48,
    paddingHorizontal: spacing[4],
    paddingVertical: spacing[3],
  },
  choiceSelected: {
    backgroundColor: colors.infoSoft,
    borderColor: colors.info,
  },
  choiceCorrect: {
    backgroundColor: colors.successSoft,
    borderColor: colors.success,
  },
  choiceIncorrect: {
    backgroundColor: colors.dangerSoft,
    borderColor: colors.danger,
  },
  choiceText: {
    color: colors.text,
    flex: 1,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.md,
    lineHeight: Math.round(typography.size.md * typography.lineHeight.normal),
  },
});
