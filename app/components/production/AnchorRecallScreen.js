import React, { useState, useCallback, useEffect, useMemo, useRef } from 'react';
import {
  View,
  Text,
  TextInput,
  StyleSheet,
  ActivityIndicator,
  KeyboardAvoidingView,
  ScrollView,
  Keyboard,
  Platform,
  InputAccessoryView,
} from 'react-native';
import {
  CheckCircle,
  Keyboard as KeyboardIcon,
  Mic,
  PencilLine,
  RotateCcw,
  Send,
  SkipForward,
  Square,
} from 'lucide-react-native';
import { Button, Card, Chip } from '../ui';
import { colors, radii, spacing, typography } from '../../theme/tokens';
import useItalianSpeechInput from '../../hooks/useItalianSpeechInput';
import * as productionService from '../../services/productionService';
import { freshAttemptId, freshEvaluationId } from '../../utils/idempotency';
import {
  getFallbackNotice,
  FALLBACK_REASON_NETWORK,
  FALLBACK_REASON_EVAL_ERROR,
} from '../../services/llmCostNotice';
import { mapGradeForMode } from '../../utils/localEvaluator';
import { getVisibleSpeechError, reportTranslationError } from '../../utils/translationErrors';

const INPUT_ACCESSORY_ID = 'production-anchor-recall-input';
const EMPTY_ARRAY = Object.freeze([]);
const VALID_EVAL_GRADES = new Set(['correct', 'needs_work', 'again', 'fast', 'good', 'slow']);

export default function AnchorRecallScreen({
  card,
  inputMode,
  activeTenses: activeTensesProp,
  promptId,
  attemptNumber,
  onResult,
  onRipcord,
}) {
  const [textInput, setTextInput] = useState('');
  const [phase, setPhase] = useState('input');
  const [evalResult, setEvalResult] = useState(null);
  const [fallback, setFallback] = useState(null);
  const [voiceNotice, setVoiceNotice] = useState(null);
  const startTime = useRef(Date.now());
  const completedRef = useRef(false);
  const submittingRef = useRef(false);
  const requestVersionRef = useRef(0);
  const lastTranscriptRef = useRef('');

  const cue = card?.anchor_sentence_en || card?.translation || '';
  const targetIt = card?.anchor_sentence || '';
  const cardKey = card?.key || card?.canonical_key;
  const resolvedPromptId = promptId || `anchor_recall_${cardKey || 'unknown'}`;
  const activeTenses = activeTensesProp || EMPTY_ARRAY;
  const taggedWords = useMemo(() => (cardKey ? [cardKey] : EMPTY_ARRAY), [cardKey]);

  const speech = useItalianSpeechInput({
    onResult: (text) => {
      lastTranscriptRef.current = text || '';
    },
    submitOnFinal: false,
    continuous: true,
    restartOnEnd: true,
    iosTaskHint: 'dictation',
    androidLanguageModel: 'free_form',
  });
  const {
    transcript: speechTranscript,
    isListening,
    error: speechError,
    start: startSpeech,
    stop: stopSpeech,
    reset: resetSpeech,
    getTranscript,
  } = speech;
  const resetSpeechRef = useRef(resetSpeech);
  const stopSpeechRef = useRef(stopSpeech);

  useEffect(() => {
    resetSpeechRef.current = resetSpeech;
    stopSpeechRef.current = stopSpeech;
  }, [resetSpeech, stopSpeech]);

  useEffect(() => {
    if (speechError) {
      reportTranslationError(speechError, 'anchor_recall_speech');
    }
  }, [speechError]);

  const handleTextChange = useCallback(
    (value) => {
      setTextInput(value);
      if (voiceNotice) setVoiceNotice(null);
    },
    [voiceNotice]
  );

  const resetAttempt = useCallback(() => {
    completedRef.current = false;
    submittingRef.current = false;
    setVoiceNotice(null);
    setEvalResult(null);
    setFallback(null);
    setPhase('input');
    setTextInput('');
    resetSpeechRef.current?.();
    lastTranscriptRef.current = '';
    startTime.current = Date.now();
  }, []);

  useEffect(() => {
    requestVersionRef.current += 1;
    resetAttempt();
  }, [cardKey, targetIt, attemptNumber, resetAttempt]);

  useEffect(() => () => {
    requestVersionRef.current += 1;
    submittingRef.current = false;
    stopSpeechRef.current?.();
    resetSpeechRef.current?.();
  }, []);

  const submitAnswer = useCallback(
    async (rawAnswer) => {
      const answer = (rawAnswer || '').trim();
      if (!answer || submittingRef.current) return;

      if (!targetIt || !cardKey || !cue) {
        const missing = !targetIt ? 'Italian answer' : !cardKey ? 'word key' : 'English cue';
        completedRef.current = false;
        setVoiceNotice(`This card is missing its ${missing}. Skip it for now.`);
        return;
      }

      const requestVersion = requestVersionRef.current;
      let latencyMs = Date.now() - startTime.current;

      try {
        submittingRef.current = true;
        Keyboard.dismiss();
        setPhase('submitting');
        setVoiceNotice(null);
        setEvalResult(null);
        setFallback(null);
        latencyMs = Date.now() - startTime.current;
        const result = await productionService.evaluate({
          key: cardKey,
          promptId: resolvedPromptId,
          attemptNumber,
          attemptId: freshAttemptId(),
          evaluationId: freshEvaluationId(),
          inputMode,
          userAnswer: answer,
          promptText: cue,
          targetIt,
          activeTenses,
          taggedWords,
        });

        if (requestVersion !== requestVersionRef.current) {
          return;
        }
        submittingRef.current = false;

        if (result?.fallback === 'self_grade') {
          const reasonKey = result.reason || FALLBACK_REASON_NETWORK;
          setFallback({
            reason: reasonKey,
            notice: _fallbackNotice(reasonKey),
            latencyMs,
            userInput: answer,
          });
          setPhase('self_grade');
          return;
        }

        if (!VALID_EVAL_GRADES.has(result?.grade)) {
          setFallback({
            reason: FALLBACK_REASON_EVAL_ERROR,
            notice: _fallbackNotice(FALLBACK_REASON_EVAL_ERROR),
            latencyMs,
            userInput: answer,
            error: `Unexpected evaluator grade: ${String(result?.grade)}`,
          });
          setPhase('self_grade');
          return;
        }

        setEvalResult({ ...result, latencyMs, userInput: answer });
        setPhase('feedback');
      } catch (error) {
        if (requestVersion !== requestVersionRef.current) {
          return;
        }
        submittingRef.current = false;
        const message = error?.message || String(error || 'Unknown evaluator error');
        console.warn('[AnchorRecallScreen] Production evaluation failed:', message);
        setFallback({
          reason: FALLBACK_REASON_EVAL_ERROR,
          notice: _fallbackNotice(FALLBACK_REASON_EVAL_ERROR),
          latencyMs,
          userInput: answer,
          error: message,
        });
        setPhase('self_grade');
      }
    },
    [
      activeTenses,
      attemptNumber,
      cardKey,
      cue,
      inputMode,
      resolvedPromptId,
      taggedWords,
      targetIt,
    ]
  );

  const handleVoicePress = useCallback(async () => {
    if (isListening) {
      const latest = stopSpeech();
      const transcript = (
        latest ||
        getTranscript?.() ||
        lastTranscriptRef.current ||
        speechTranscript ||
        ''
      ).trim();
      if (transcript) {
        if (completedRef.current) {
          setVoiceNotice('Already checking this answer.');
          return;
        }
        completedRef.current = true;
        await submitAnswer(transcript);
        completedRef.current = false;
      } else {
        setVoiceNotice("I didn't catch that. Tap Speak and try again.");
      }
      return;
    }

    completedRef.current = false;
    lastTranscriptRef.current = '';
    setEvalResult(null);
    setFallback(null);
    setPhase('input');
    setVoiceNotice(null);
    resetSpeech();
    startTime.current = Date.now();
    try {
      await startSpeech();
    } catch (error) {
      reportTranslationError(error, 'anchor_recall_speech_start');
      setVoiceNotice(getVisibleSpeechError(error));
    }
  }, [
    getTranscript,
    isListening,
    resetSpeech,
    speechTranscript,
    startSpeech,
    stopSpeech,
    submitAnswer,
  ]);

  const handleTextSubmit = useCallback(async () => {
    const text = textInput.trim();
    if (!text) return;
    await submitAnswer(text);
  }, [submitAnswer, textInput]);

  const handleLLMAction = useCallback((retryRequested) => {
    if (!evalResult) return;
    onResult?.({
      grade: mapGradeForMode(evalResult.grade, inputMode),
      inputMode,
      attemptNumber,
      latencyMs: evalResult.latencyMs,
      userInput: evalResult.userInput,
      evaluationSource: 'llm',
      evaluationId: evalResult.evaluation_id || evalResult.evaluationId,
      promptId: resolvedPromptId,
      retryRequested,
    });
    resetAttempt();
  }, [attemptNumber, evalResult, inputMode, onResult, resetAttempt, resolvedPromptId]);

  const handleSelfGrade = useCallback(
    (grade) => {
      if (!fallback) return;
      onResult?.({
        grade: mapGradeForMode(grade, inputMode),
        inputMode,
        attemptNumber,
        latencyMs: fallback.latencyMs,
        userInput: fallback.userInput,
        evaluationSource: 'self_grade',
        promptId: resolvedPromptId,
        retryRequested: grade === 'again',
      });
      resetAttempt();
    },
    [attemptNumber, fallback, inputMode, onResult, resetAttempt, resolvedPromptId]
  );

  if (!card) return null;

  const hasSentenceCue = Boolean(card.anchor_sentence_en);
  const actorLabel = inputMode === 'voice' ? 'You said' : 'You wrote';
  const canRetry = evalResult && ['again', 'needs_work', 'slow'].includes(evalResult.grade);
  const canContinue = evalResult && evalResult.grade !== 'again';
  const visibleSpeechError = speechError ? getVisibleSpeechError(speechError) : null;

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
        <Chip label="Sentence Recall" icon={PencilLine} variant="violet" style={styles.label} />

        <Card variant="overlay" padding="lg" style={styles.card}>
          <Text style={styles.prompt}>
            {hasSentenceCue ? 'Say this sentence in Italian:' : 'Say this in Italian:'}
          </Text>
          <Text style={styles.translation}>{cue}</Text>
        </Card>

        {phase === 'input' && inputMode === 'voice' && (
          <Button
            title={isListening ? 'Stop and check' : 'Speak'}
            variant={isListening ? 'danger' : 'accent'}
            size="lg"
            iconLeft={isListening ? Square : Mic}
            onPress={handleVoicePress}
            fullWidth
          />
        )}

        {phase === 'input' && inputMode === 'text' && (
          <View style={styles.textRow}>
            <TextInput
              style={styles.input}
              value={textInput}
              onChangeText={handleTextChange}
              placeholder="Type in Italian..."
              returnKeyType="done"
              inputAccessoryViewID={Platform.OS === 'ios' ? INPUT_ACCESSORY_ID : undefined}
              onSubmitEditing={handleTextSubmit}
              autoCorrect={false}
              autoCapitalize="none"
              placeholderTextColor={colors.textSubtle}
              accessibilityLabel="Sentence recall answer"
            />
            <Button
              title="Check"
              variant="accent"
              iconLeft={Send}
              disabled={!textInput.trim()}
              onPress={handleTextSubmit}
            />
          </View>
        )}

        {phase === 'input' && isListening && (
          <Text style={styles.interim}>
            {speechTranscript || 'Listening... Tap Stop when finished.'}
          </Text>
        )}

        {visibleSpeechError && <Text style={styles.error}>{visibleSpeechError}</Text>}
        {voiceNotice && <Text style={styles.error}>{voiceNotice}</Text>}

        {phase === 'submitting' && (
          <Card variant="overlay" padding="md" style={styles.center}>
            <ActivityIndicator size="large" color={colors.accent} />
            <Text style={styles.submittingText}>Evaluating...</Text>
          </Card>
        )}

        {phase === 'feedback' && evalResult && (
          <Card variant="overlay" padding="md" style={styles.feedback}>
            <Text style={[styles.verdictText, _gradeStyle(evalResult.grade)]}>
              {_gradeLabel(evalResult.grade)}
            </Text>
            <Text style={styles.detail}>{actorLabel}: {evalResult.userInput}</Text>
            {evalResult.feedback && (
              <Text style={styles.feedbackText}>{evalResult.feedback}</Text>
            )}
            {evalResult.corrected_target ? (
              <Text style={styles.detail}>Corrected version: {evalResult.corrected_target}</Text>
            ) : (
              <Text style={styles.expected}>Sample answer: {targetIt}</Text>
            )}
            <View style={styles.actionRow}>
              {canRetry && (
                <Button
                  title="Try again"
                  variant="secondary"
                  iconLeft={RotateCcw}
                  onPress={() => handleLLMAction(true)}
                  style={styles.actionButton}
                />
              )}
              {canContinue && (
                <Button
                  title="Continue"
                  variant="accent"
                  iconLeft={CheckCircle}
                  onPress={() => handleLLMAction(false)}
                  style={styles.actionButton}
                />
              )}
            </View>
          </Card>
        )}

        {phase === 'self_grade' && fallback && (
          <Card variant="overlay" padding="md" style={styles.feedback}>
            <Text style={styles.noticeTitle}>{fallback.notice.title}</Text>
            <Text style={styles.noticeBody}>{fallback.notice.body}</Text>
            <Text style={styles.detail}>{actorLabel}: {fallback.userInput}</Text>
            <Text style={styles.expected}>Sample answer: {targetIt}</Text>
            <Text style={styles.detail}>
              The sample is one reference answer. Mark Correct if your answer fits the cue.
            </Text>
            <View style={styles.gradeRow}>
              <Button
                title="Wrong"
                variant="danger"
                onPress={() => handleSelfGrade('again')}
                style={styles.gradeButton}
              />
              <Button
                title="Needs work"
                variant="secondary"
                onPress={() => handleSelfGrade('needs_work')}
                style={styles.gradeButton}
              />
              <Button
                title="Correct"
                variant="accent"
                onPress={() => handleSelfGrade('correct')}
                style={styles.gradeButton}
              />
            </View>
          </Card>
        )}

        <Button
          title="Skip this word"
          variant="ghost"
          iconLeft={SkipForward}
          onPress={onRipcord}
        />
      </ScrollView>
      {Platform.OS === 'ios' && inputMode === 'text' && (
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

function _gradeLabel(grade) {
  switch (grade) {
    case 'correct':
      return 'Correct!';
    case 'needs_work':
      return 'Almost there';
    case 'again':
      return 'Try again';
    case 'fast':
      return 'Fluent';
    case 'good':
      return 'Good';
    case 'slow':
      return 'Slow but right';
    default:
      return grade || '';
  }
}

function _fallbackNotice(reason) {
  const notice = getFallbackNotice(reason);
  if (notice?.title && notice?.body) return notice;
  return {
    title: 'Self-grade',
    body: 'Please grade yourself.',
  };
}

function _gradeStyle(grade) {
  if (grade === 'correct' || grade === 'fast' || grade === 'good') return styles.correct;
  if (grade === 'again') return styles.incorrect;
  return styles.needsWork;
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
    gap: spacing[3],
  },
  prompt: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
    lineHeight: Math.round(typography.size.sm * typography.lineHeight.normal),
    textAlign: 'center',
  },
  translation: {
    color: colors.text,
    fontFamily: typography.fontFamily.serif,
    fontSize: typography.size.xl,
    fontWeight: typography.weight.semibold,
    lineHeight: Math.round(typography.size.xl * typography.lineHeight.normal),
    textAlign: 'center',
  },
  textRow: {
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
  interim: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.base,
    lineHeight: Math.round(typography.size.base * typography.lineHeight.normal),
    textAlign: 'center',
  },
  error: {
    color: colors.danger,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
    lineHeight: Math.round(typography.size.sm * typography.lineHeight.normal),
    textAlign: 'center',
  },
  center: {
    alignItems: 'center',
    gap: spacing[3],
  },
  submittingText: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
  },
  feedback: {
    gap: spacing[3],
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
  needsWork: {
    color: colors.warning,
  },
  detail: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
    lineHeight: Math.round(typography.size.sm * typography.lineHeight.normal),
  },
  expected: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
    fontStyle: 'italic',
    lineHeight: Math.round(typography.size.sm * typography.lineHeight.normal),
  },
  feedbackText: {
    color: colors.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
    fontStyle: 'italic',
    lineHeight: Math.round(typography.size.sm * typography.lineHeight.normal),
  },
  noticeTitle: {
    color: colors.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.base,
    fontWeight: typography.weight.bold,
    lineHeight: Math.round(typography.size.base * typography.lineHeight.snug),
  },
  noticeBody: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
    lineHeight: Math.round(typography.size.sm * typography.lineHeight.normal),
  },
  actionRow: {
    flexDirection: 'row',
    gap: spacing[3],
    marginTop: spacing[2],
  },
  actionButton: {
    flex: 1,
  },
  gradeRow: {
    flexDirection: 'row',
    gap: spacing[2],
    marginTop: spacing[2],
  },
  gradeButton: {
    flex: 1,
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
