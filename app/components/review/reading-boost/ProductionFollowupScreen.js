import React, { useState, useCallback, useRef } from 'react';
import {
  View,
  Text,
  ScrollView,
  TextInput,
  StyleSheet,
  KeyboardAvoidingView,
  Keyboard,
  Platform,
  InputAccessoryView,
} from 'react-native';
import { ArrowRight, CheckCircle, Keyboard as KeyboardIcon, PencilLine } from 'lucide-react-native';
import { Button, Card, Chip } from '../../ui';
import { colors, radii, spacing, typography } from '../../../theme/tokens';

const INPUT_ACCESSORY_ID = 'reading-boost-production-followup-input';

/**
 * ProductionFollowupScreen (§19, F.2).
 *
 * Final step of Reading Boost: a production prompt derived from the reading.
 * Self-graded — purpose is reading→production transfer practice, not eval.
 */
export default function ProductionFollowupScreen({ prompt, onDone }) {
  const [answer, setAnswer] = useState('');
  const [submitted, setSubmitted] = useState(false);
  const startTime = useRef(Date.now());

  const promptText = prompt?.prompt_en || prompt?.text || 'Write a short response based on the reading.';
  const targetIt = prompt?.target_it || '';

  const handleSubmit = useCallback(() => {
    if (!answer.trim()) return;
    Keyboard.dismiss();
    setSubmitted(true);
  }, [answer]);

  const handleDone = useCallback(() => {
    onDone?.({
      latencyMs: Date.now() - startTime.current,
      userInput: answer.trim(),
    });
  }, [answer, onDone]);

  return (
    <KeyboardAvoidingView
      style={styles.container}
      behavior={Platform.OS === 'ios' ? 'padding' : undefined}
    >
      <ScrollView
        style={styles.container}
        contentContainerStyle={styles.content}
        keyboardShouldPersistTaps="handled"
      >
        <Chip label="Production followup" icon={PencilLine} variant="violet" />
        <Card variant="overlay" padding="lg" style={styles.card}>
          <Text style={styles.prompt}>{promptText}</Text>
        </Card>
        {!submitted && (
          <>
            <TextInput
              style={styles.input}
              value={answer}
              onChangeText={setAnswer}
              placeholder="Write in Italian..."
              placeholderTextColor={colors.textSubtle}
              multiline
              returnKeyType="done"
              inputAccessoryViewID={Platform.OS === 'ios' ? INPUT_ACCESSORY_ID : undefined}
              autoCorrect={false}
              autoCapitalize="sentences"
              accessibilityLabel="Production followup answer"
            />
            <Button
              title="Submit"
              variant="accent"
              iconLeft={CheckCircle}
              onPress={handleSubmit}
              disabled={!answer.trim()}
            />
          </>
        )}
        {submitted && (
          <Card variant="overlay" padding="md" style={styles.feedback}>
            <Text style={styles.feedbackTitle}>Your answer</Text>
            <Text style={styles.userAnswer}>{answer}</Text>
            {targetIt ? (
              <>
                <Text style={styles.feedbackTitle}>One way to say it</Text>
                <Text style={styles.target}>{targetIt}</Text>
              </>
            ) : null}
            <Button
              title="Continue to scenario"
              variant="accent"
              iconRight={ArrowRight}
              onPress={handleDone}
              style={styles.feedbackAction}
            />
          </Card>
        )}
      </ScrollView>
      {Platform.OS === 'ios' && !submitted && (
        <InputAccessoryView nativeID={INPUT_ACCESSORY_ID}>
          <View style={styles.accessory}>
            <Button
              title="Done"
              variant="ghost"
              size="sm"
              iconLeft={KeyboardIcon}
              onPress={() => Keyboard.dismiss()}
            />
          </View>
        </InputAccessoryView>
      )}
    </KeyboardAvoidingView>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
  },
  content: {
    gap: spacing[5],
    padding: spacing[6],
    paddingBottom: spacing[10],
  },
  card: {
    gap: spacing[3],
  },
  prompt: {
    color: colors.text,
    fontFamily: typography.fontFamily.serif,
    fontSize: typography.size.lg,
    lineHeight: Math.round(typography.size.lg * typography.lineHeight.normal),
  },
  input: {
    backgroundColor: colors.overlay,
    borderColor: colors.borderSubtle,
    borderRadius: radii.md,
    borderWidth: 1,
    color: colors.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.base,
    lineHeight: Math.round(typography.size.base * typography.lineHeight.normal),
    minHeight: 100,
    padding: spacing[4],
    textAlignVertical: 'top',
  },
  feedback: {
    gap: spacing[2],
  },
  feedbackTitle: {
    color: colors.textSubtle,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.xs,
    fontWeight: typography.weight.semibold,
    letterSpacing: 0,
    marginTop: spacing[2],
    textTransform: 'uppercase',
  },
  userAnswer: {
    color: colors.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.base,
    lineHeight: Math.round(typography.size.base * typography.lineHeight.normal),
    marginBottom: spacing[2],
  },
  target: {
    color: colors.info,
    fontFamily: typography.fontFamily.serif,
    fontSize: typography.size.md,
    fontStyle: 'italic',
    lineHeight: Math.round(typography.size.md * typography.lineHeight.normal),
    marginBottom: spacing[3],
  },
  feedbackAction: {
    marginTop: spacing[2],
  },
  accessory: {
    alignItems: 'flex-end',
    backgroundColor: colors.surface,
    borderTopColor: colors.border,
    borderTopWidth: StyleSheet.hairlineWidth,
    paddingHorizontal: spacing[4],
    paddingVertical: spacing[3],
  },
});
