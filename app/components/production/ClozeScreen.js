import React, { useState, useCallback, useRef } from 'react';
import {
  View,
  Text,
  TextInput,
  StyleSheet,
  KeyboardAvoidingView,
  ScrollView,
  Keyboard,
  Platform,
  InputAccessoryView,
} from 'react-native';
import { CheckCircle, Keyboard as KeyboardIcon, PencilLine, SkipForward } from 'lucide-react-native';
import { Button, Card, Chip } from '../ui';
import { colors, radii, spacing, typography } from '../../theme/tokens';
import { evaluateCloze } from '../../utils/localEvaluator';

const INPUT_ACCESSORY_ID = 'production-cloze-input';

export default function ClozeScreen({ drill, attemptNumber, onResult, onRipcord }) {
  const [answer, setAnswer] = useState('');
  const [verdict, setVerdict] = useState(null);
  const startTime = useRef(Date.now());

  const handleSubmit = useCallback(() => {
    const text = answer.trim();
    if (!text) return;
    Keyboard.dismiss();
    const result = evaluateCloze(text, drill.target_word);
    const latencyMs = Date.now() - startTime.current;
    setVerdict({ ...result, userInput: text, latencyMs });
  }, [answer, drill]);

  const handleContinue = useCallback(() => {
    if (!verdict) return;
    onResult?.({
      grade: verdict.grade,
      inputMode: 'text',
      attemptNumber,
      latencyMs: verdict.latencyMs,
      userInput: verdict.userInput,
    });
    setVerdict(null);
    setAnswer('');
    startTime.current = Date.now();
  }, [verdict, attemptNumber, onResult]);

  if (!drill) return null;

  const parts = drill.sentence ? drill.sentence.split('___') : ['', ''];

  return (
    <KeyboardAvoidingView
      style={styles.container}
      behavior={Platform.OS === 'ios' ? 'padding' : undefined}
    >
      <ScrollView
        style={styles.scroll}
        contentContainerStyle={styles.content}
        keyboardShouldPersistTaps="handled"
      >
        <Chip label="Fill in the blank" icon={PencilLine} variant="violet" style={styles.label} />

        <Card variant="overlay" padding="lg" style={styles.card}>
          <Text style={styles.sentence}>
            {parts[0]}
            <Text style={styles.blank}> _____ </Text>
            {parts[1]}
          </Text>
          {drill.prompt && <Text style={styles.hint}>{drill.prompt}</Text>}
        </Card>

        {!verdict && (
          <View style={styles.inputRow}>
            <TextInput
              style={styles.input}
              value={answer}
              onChangeText={setAnswer}
              placeholder="Type the missing word..."
              returnKeyType="done"
              inputAccessoryViewID={Platform.OS === 'ios' ? INPUT_ACCESSORY_ID : undefined}
              onSubmitEditing={handleSubmit}
              autoCorrect={false}
              autoCapitalize="none"
              placeholderTextColor={colors.textSubtle}
              accessibilityLabel="Missing word answer"
            />
            <Button
              title="Check"
              variant="accent"
              iconLeft={CheckCircle}
              disabled={!answer.trim()}
              onPress={handleSubmit}
            />
          </View>
        )}

        {verdict && (
          <Card variant="overlay" padding="md" style={styles.feedback}>
            <Text style={[styles.verdictText, verdict.correct ? styles.correct : styles.incorrect]}>
              {verdict.correct ? 'Correct!' : 'Not quite'}
            </Text>
            <Text style={styles.detail}>You typed: {verdict.userInput}</Text>
            <Text style={styles.detail}>Answer: {drill.target_word}</Text>
            <Button
              title={verdict.grade === 'again' ? 'Try again' : 'Continue'}
              variant="accent"
              onPress={handleContinue}
              style={styles.feedbackAction}
            />
          </Card>
        )}

        <Button
          title="Skip this word"
          variant="ghost"
          iconLeft={SkipForward}
          onPress={onRipcord}
        />
      </ScrollView>
      {Platform.OS === 'ios' && (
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
  container: { flex: 1 },
  scroll: { flex: 1 },
  content: {
    gap: spacing[5],
    padding: spacing[6],
    paddingBottom: spacing[10],
  },
  label: {
    alignSelf: 'center',
  },
  card: {
    gap: spacing[4],
  },
  sentence: {
    color: colors.text,
    fontFamily: typography.fontFamily.serif,
    fontSize: typography.size.xl,
    lineHeight: Math.round(typography.size.xl * typography.lineHeight.normal),
    textAlign: 'center',
  },
  blank: {
    color: colors.accent,
    fontWeight: typography.weight.bold,
  },
  hint: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
    lineHeight: Math.round(typography.size.sm * typography.lineHeight.normal),
    textAlign: 'center',
  },
  inputRow: {
    flexDirection: 'row',
    gap: spacing[3],
  },
  input: {
    backgroundColor: colors.overlay,
    borderColor: colors.borderSubtle,
    borderRadius: radii.md,
    borderWidth: 1,
    color: colors.text,
    flex: 1,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.base,
    minHeight: 44,
    paddingHorizontal: spacing[4],
    paddingVertical: spacing[3],
  },
  feedback: {
    gap: spacing[2],
  },
  verdictText: {
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.xl,
    fontWeight: typography.weight.bold,
    lineHeight: Math.round(typography.size.xl * typography.lineHeight.snug),
    textAlign: 'center',
  },
  correct: {
    color: colors.success,
  },
  incorrect: {
    color: colors.danger,
  },
  detail: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
    lineHeight: Math.round(typography.size.sm * typography.lineHeight.normal),
  },
  feedbackAction: {
    marginTop: spacing[3],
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
