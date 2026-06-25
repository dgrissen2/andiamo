import React, { useState, useCallback, useRef, useEffect } from 'react';
import {
  View,
  Text,
  TextInput,
  StyleSheet,
  ScrollView,
  ActivityIndicator,
  KeyboardAvoidingView,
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
  XCircle,
} from 'lucide-react-native';
import { Button, Card, Chip } from '../ui';
import { colors, radii, spacing, typography } from '../../theme/tokens';
import useItalianSpeechInput from '../../hooks/useItalianSpeechInput';
import * as productionService from '../../services/productionService';
import { freshAttemptId, freshEvaluationId } from '../../utils/idempotency';
import { fallbackPromptId, productionPromptKey } from '../../utils/productionPrompts';
import {
  getFallbackNotice,
  FALLBACK_REASON_NETWORK,
  FALLBACK_REASON_EVAL_ERROR,
} from '../../services/llmCostNotice';
import { getVisibleSpeechError, reportTranslationError } from '../../utils/translationErrors';

const INPUT_ACCESSORY_ID = 'production-flexible-drill-input';

/**
 * Shared screen for flexible LLM-evaluated drills (paraphrase / role-card /
 * variation / scenario). Calls /review/production/evaluate and renders §12.5
 * feedback, or self-grade UI on 402/502/network fallback.
 */
export default function FlexibleDrillScreen({
  drillType, // 'paraphrase' | 'role_card' | 'variation'
  card,
  prompt, // { text, target_it, active_tenses, tagged_words }
  promptId,
  inputMode = 'text',
  activeTenses: activeTensesProp,
  attemptNumber,
  onResult,
  onRipcord,
}) {
  const [answer, setAnswer] = useState('');
  const [phase, setPhase] = useState('input'); // input | submitting | feedback | self_grade
  const [evalResult, setEvalResult] = useState(null);
  const [fallback, setFallback] = useState(null); // { reason, notice }
  const [attemptNotice, setAttemptNotice] = useState(null);
  const startTime = useRef(Date.now());
  const answerRef = useRef('');
  const speechTranscriptRef = useRef('');

  // Support both shapes: server v1 uses {prompt_en, target_it}; v2 plan uses {text}.
  const promptText =
    prompt?.text || prompt?.prompt_en || prompt?.prompt || card?.translation || '';
  const targetIt = prompt?.target_it || card?.target_it_example || '';
  const activeTenses = prompt?.active_tenses || activeTensesProp || [];
  const taggedWords = prompt?.tagged_words || prompt?.target_words || [];
  const targetWordHint = taggedWords.filter(Boolean).join(' · ');
  const isVoice = inputMode === 'voice';
  const resolvedPromptId = promptId || fallbackPromptId(drillType, prompt);
  const resolvedPromptKey = productionPromptKey(prompt);

  const speech = useItalianSpeechInput({
    onResult: (text) => {
      const nextAnswer = text || '';
      answerRef.current = nextAnswer;
      setAnswer(nextAnswer);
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
    answerRef.current = answer;
  }, [answer]);

  useEffect(() => {
    speechTranscriptRef.current = speechTranscript || '';
  }, [speechTranscript]);

  useEffect(() => {
    if (speechError) {
      reportTranslationError(speechError, 'flexible_drill_speech');
    }
  }, [speechError]);

  useEffect(() => {
    setAnswer('');
    answerRef.current = '';
    speechTranscriptRef.current = '';
    setEvalResult(null);
    setFallback(null);
    setAttemptNotice(null);
    setPhase('input');
    resetSpeechRef.current?.();
    startTime.current = Date.now();
    return () => {
      stopSpeechRef.current?.();
    };
  }, [attemptNumber, resolvedPromptId]);

  const resetAttempt = useCallback(() => {
    setAnswer('');
    answerRef.current = '';
    speechTranscriptRef.current = '';
    setEvalResult(null);
    setFallback(null);
    setAttemptNotice(null);
    setPhase('input');
    resetSpeech();
    startTime.current = Date.now();
  }, [resetSpeech]);

  const handleSubmit = useCallback(async (answerOverride = null) => {
    const text = String(answerOverride ?? answerRef.current).trim();
    if (!text) return;

    Keyboard.dismiss();
    setPhase('submitting');
    setAttemptNotice(null);
    const latencyMs = Date.now() - startTime.current;

    try {
      const result = await productionService.evaluate({
        key: card?.key || card?.canonical_key,
        promptId: resolvedPromptId,
        attemptNumber,
        attemptId: freshAttemptId(),
        evaluationId: freshEvaluationId(),
        inputMode,
        userAnswer: text,
        promptText,
        targetIt,
        activeTenses,
        taggedWords,
      });

      if (result?.fallback === 'self_grade') {
        const reasonKey = result.reason || FALLBACK_REASON_NETWORK;
        const notice = getFallbackNotice(reasonKey);
        setFallback({ reason: reasonKey, notice, latencyMs, userInput: text });
        setPhase('self_grade');
        return;
      }

      setEvalResult({ ...result, latencyMs, userInput: text });
      setPhase('feedback');
    } catch (e) {
      // Permanent error: fall back to self-grade rather than blocking.
      const notice = getFallbackNotice(FALLBACK_REASON_EVAL_ERROR);
      setFallback({
        reason: FALLBACK_REASON_EVAL_ERROR,
        notice,
        latencyMs,
        userInput: text,
        error: e?.message || String(e),
      });
      setPhase('self_grade');
    }
  }, [
    activeTenses,
    attemptNumber,
    card,
    drillType,
    inputMode,
    prompt,
    promptText,
    resolvedPromptId,
    taggedWords,
    targetIt,
  ]);

  const handleVoicePress = useCallback(async () => {
    if (isListening) {
      const latest = stopSpeech();
      const spokenText = (
        latest ||
        getTranscript?.() ||
        speechTranscriptRef.current ||
        answerRef.current ||
        ''
      ).trim();
      if (!spokenText) {
        setAttemptNotice("I didn't catch that. Tap Speak and try again.");
        return;
      }
      answerRef.current = spokenText;
      setAnswer(spokenText);
      await handleSubmit(spokenText);
      return;
    }

    setAnswer('');
    answerRef.current = '';
    speechTranscriptRef.current = '';
    setEvalResult(null);
    setFallback(null);
    setAttemptNotice(null);
    resetSpeech();
    startTime.current = Date.now();
    await startSpeech();
  }, [
    getTranscript,
    handleSubmit,
    isListening,
    resetSpeech,
    startSpeech,
    stopSpeech,
  ]);

  const handleLLMAction = useCallback((retryRequested) => {
    if (!evalResult) return;
    onResult?.({
      grade: evalResult.grade,
      inputMode,
      attemptNumber,
      latencyMs: evalResult.latencyMs,
      userInput: evalResult.userInput,
      evaluationSource: 'llm',
      evaluationId: evalResult.evaluation_id,
      promptId: resolvedPromptId,
      promptKey: resolvedPromptKey,
      retryRequested,
    });
    resetAttempt();
  }, [
    attemptNumber,
    evalResult,
    inputMode,
    onResult,
    resetAttempt,
    resolvedPromptId,
    resolvedPromptKey,
  ]);

  const handleSelfGrade = useCallback(
    (grade) => {
      if (!fallback) return;
      onResult?.({
        grade,
        inputMode,
        attemptNumber,
        latencyMs: fallback.latencyMs,
        userInput: fallback.userInput,
        evaluationSource: 'self_grade',
        promptId: resolvedPromptId,
        promptKey: resolvedPromptKey,
        retryRequested: grade === 'again',
      });
      resetAttempt();
    },
    [
      attemptNumber,
      fallback,
      inputMode,
      onResult,
      resetAttempt,
      resolvedPromptId,
      resolvedPromptKey,
    ]
  );

  if (!prompt && !card) return null;
  const actorLabel = isVoice ? 'You said' : 'You wrote';
  const canRetry = evalResult && ['again', 'needs_work', 'slow'].includes(evalResult.grade);
  const canContinue = evalResult && evalResult.grade !== 'again';
  const guidanceText = _guidanceText(drillType, isVoice);
  const visibleSpeechError = speechError ? getVisibleSpeechError(speechError) : null;
  const visibleAttemptNotice = attemptNotice || visibleSpeechError;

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
        <Chip label={_drillLabel(drillType)} icon={PencilLine} variant="violet" style={styles.label} />

        <Card variant="overlay" padding="lg" style={styles.card}>
          <Text style={styles.prompt}>{promptText}</Text>
          {phase === 'input' && (
            <Text style={styles.guidance}>
              {guidanceText}
            </Text>
          )}
          {targetWordHint && phase === 'input' && (
            <Text style={styles.hint}>Try to use: {targetWordHint}</Text>
          )}
        </Card>

        {phase === 'input' && !isVoice && (
          <>
            <TextInput
              style={styles.input}
              value={answer}
              onChangeText={setAnswer}
              placeholder="Write your Italian answer..."
              multiline
              returnKeyType="done"
              inputAccessoryViewID={Platform.OS === 'ios' ? INPUT_ACCESSORY_ID : undefined}
              blurOnSubmit={false}
              autoCorrect={false}
              autoCapitalize="sentences"
              placeholderTextColor={colors.textSubtle}
              accessibilityLabel="Flexible drill answer"
            />
            <Button
              title="Submit"
              variant="accent"
              iconLeft={Send}
              disabled={!answer.trim()}
              onPress={() => handleSubmit()}
              fullWidth
            />
          </>
        )}

        {phase === 'input' && isVoice && (
          <>
            <Button
              title={isListening ? 'Stop and check' : 'Speak'}
              variant={isListening ? 'danger' : 'accent'}
              size="lg"
              iconLeft={isListening ? Square : Mic}
              onPress={handleVoicePress}
              fullWidth
            />
            <Text style={styles.interim}>
              {speechTranscript || answer || 'Tap Speak and answer in Italian.'}
            </Text>
            {visibleAttemptNotice && <Text style={styles.error}>{visibleAttemptNotice}</Text>}
          </>
        )}

        {phase === 'submitting' && (
          <Card variant="overlay" padding="lg" style={styles.center}>
            <ActivityIndicator size="large" color={colors.accent} />
            <Text style={styles.submittingText}>Evaluating…</Text>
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
            {evalResult.corrected_target && (
              <Text style={styles.detail}>
                Corrected version: {evalResult.corrected_target}
              </Text>
            )}
            {!evalResult.corrected_target && targetIt && (
              <Text style={styles.detail}>Sample answer: {targetIt}</Text>
            )}
            <View style={styles.actionRow}>
              {canRetry && (
                <Button
                  title="Try again"
                  variant="secondary"
                  iconLeft={RotateCcw}
                  onPress={() => handleLLMAction(true)}
                  style={styles.rowAction}
                />
              )}
              {canContinue && (
                <Button
                  title="Continue"
                  variant="accent"
                  iconLeft={CheckCircle}
                  onPress={() => handleLLMAction(false)}
                  style={styles.rowAction}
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
            {targetIt && <Text style={styles.detail}>Sample answer: {targetIt}</Text>}
            <Text style={styles.detail}>
              The sample is one reference answer. Mark Correct if your answer fits the cue.
            </Text>
            <View style={styles.gradeRow}>
              <Button
                title="Wrong"
                variant="danger"
                size="sm"
                iconLeft={XCircle}
                onPress={() => handleSelfGrade('again')}
                style={styles.gradeButton}
              />
              <Button
                title="Needs work"
                variant="secondary"
                size="sm"
                iconLeft={RotateCcw}
                onPress={() => handleSelfGrade('needs_work')}
                style={styles.gradeButton}
              />
              <Button
                title="Correct"
                variant="accent"
                size="sm"
                iconLeft={CheckCircle}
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

function _drillLabel(drillType) {
  switch (drillType) {
    case 'paraphrase':
      return 'Paraphrase';
    case 'role_card':
      return 'Role Card';
    case 'variation':
      return 'Variation';
    case 'scenario_production':
      return 'Scenario';
    default:
      return drillType?.toUpperCase() || 'Drill';
  }
}

function _guidanceText(drillType, isVoice) {
  const action = isVoice ? 'Say' : 'Write';
  if (drillType === 'variation' || drillType === 'scenario_production') {
    return `${action} the English cue in Italian. Keep the tense, subject, and facts.`;
  }
  return `${action} one natural Italian sentence. Exact wording is not required.`;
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

function _gradeStyle(grade) {
  if (grade === 'correct' || grade === 'fast' || grade === 'good') return styles.correct;
  if (grade === 'again') return styles.incorrect;
  return styles.neutral;
}

const styles = StyleSheet.create({
  container: { flex: 1 },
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
    color: colors.text,
    fontFamily: typography.fontFamily.serif,
    fontSize: typography.size.lg,
    lineHeight: Math.round(typography.size.lg * typography.lineHeight.normal),
    textAlign: 'center',
  },
  guidance: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
    lineHeight: Math.round(typography.size.sm * typography.lineHeight.normal),
    textAlign: 'center',
  },
  hint: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
    lineHeight: Math.round(typography.size.sm * typography.lineHeight.normal),
    textAlign: 'center',
  },
  input: {
    backgroundColor: colors.overlay,
    borderColor: colors.borderSubtle,
    borderRadius: radii.md,
    borderWidth: 1,
    color: colors.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.base,
    minHeight: 112,
    paddingHorizontal: spacing[4],
    paddingVertical: spacing[3],
    textAlignVertical: 'top',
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
    gap: spacing[4],
  },
  submittingText: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
    lineHeight: Math.round(typography.size.sm * typography.lineHeight.normal),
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
  neutral: {
    color: colors.warning,
  },
  detail: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
    lineHeight: Math.round(typography.size.sm * typography.lineHeight.normal),
  },
  feedbackText: {
    color: colors.text,
    fontFamily: typography.fontFamily.serif,
    fontSize: typography.size.base,
    fontStyle: 'italic',
    lineHeight: Math.round(typography.size.base * typography.lineHeight.normal),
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
    marginTop: spacing[3],
  },
  rowAction: {
    flex: 1,
  },
  gradeRow: {
    flexDirection: 'row',
    gap: spacing[2],
    marginTop: spacing[3],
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
