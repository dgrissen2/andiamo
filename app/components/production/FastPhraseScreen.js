import React, { useState, useCallback, useEffect, useRef } from 'react';
import { View, Text, StyleSheet } from 'react-native';
import { CheckCircle, Mic, SkipForward, Square, Zap } from 'lucide-react-native';
import { Button, Card, Chip } from '../ui';
import { colors, spacing, typography } from '../../theme/tokens';
import useItalianSpeechInput from '../../hooks/useItalianSpeechInput';
import { evaluateFastPhrase, mapGradeForMode } from '../../utils/localEvaluator';
import { getVisibleSpeechError, reportTranslationError } from '../../utils/translationErrors';

export default function FastPhraseScreen({ drill, attemptNumber, onResult, onRipcord }) {
  const [verdict, setVerdict] = useState(null);
  const [voiceNotice, setVoiceNotice] = useState(null);
  const startTime = useRef(Date.now());
  const completedRef = useRef(false);
  const transcriptRef = useRef('');
  const targetPhrase = drill?.target_phrase || drill?.target || '';

  const speech = useItalianSpeechInput({
    submitOnFinal: false,
    continuous: true,
    restartOnEnd: true,
    iosTaskHint: 'dictation',
    androidLanguageModel: 'free_form',
  });
  const {
    transcript,
    isListening,
    error: speechError,
    start: startSpeech,
    stop: stopSpeech,
    reset: resetSpeech,
    getTranscript,
  } = speech;
  const resetSpeechRef = useRef(resetSpeech);

  useEffect(() => {
    resetSpeechRef.current = resetSpeech;
  }, [resetSpeech]);

  useEffect(() => {
    transcriptRef.current = transcript || '';
  }, [transcript]);

  useEffect(() => {
    if (speechError) {
      reportTranslationError(speechError, 'fast_phrase_speech');
    }
  }, [speechError]);

  useEffect(() => {
    setVerdict(null);
    setVoiceNotice(null);
    completedRef.current = false;
    resetSpeechRef.current?.();
    startTime.current = Date.now();
  }, [attemptNumber, targetPhrase]);

  const completeAttempt = useCallback(
    (transcript) => {
      const spoken = (transcript || '').trim();
      if (!spoken || completedRef.current) return;

      if (!targetPhrase) {
        completedRef.current = true;
        setVoiceNotice('This drill is missing its target phrase. Skip it for now.');
        return;
      }

      completedRef.current = true;
      setVoiceNotice(null);
      const result = evaluateFastPhrase(spoken, targetPhrase);
      const latencyMs = Date.now() - startTime.current;
      setVerdict({ ...result, userInput: spoken, latencyMs });
    },
    [targetPhrase]
  );

  const handleVoicePress = useCallback(async () => {
    if (isListening) {
      const latest = stopSpeech();
      const latestTranscript = (latest || getTranscript?.() || transcriptRef.current || '').trim();
      if (latestTranscript) {
        completeAttempt(latestTranscript);
      } else {
        setVoiceNotice("I didn't catch that. Tap Speak and try again.");
      }
      return;
    }

    completedRef.current = false;
    setVoiceNotice(null);
    resetSpeech();
    startTime.current = Date.now();
    await startSpeech();
  }, [
    isListening,
    stopSpeech,
    getTranscript,
    resetSpeech,
    startSpeech,
    completeAttempt,
  ]);

  const handleContinue = useCallback(() => {
    if (!verdict) return;
    onResult?.({
      grade: mapGradeForMode(verdict.grade, 'voice'),
      inputMode: 'voice',
      attemptNumber,
      latencyMs: verdict.latencyMs,
      utteranceMs: verdict.latencyMs,
      userInput: verdict.userInput,
    });
    setVerdict(null);
    setVoiceNotice(null);
    completedRef.current = false;
    resetSpeech();
    startTime.current = Date.now();
  }, [verdict, attemptNumber, onResult, resetSpeech]);

  if (!drill) return null;

  const visibleSpeechError = speechError ? getVisibleSpeechError(speechError) : null;
  const visibleVoiceNotice = voiceNotice || visibleSpeechError;

  return (
    <View style={styles.container}>
      <Chip label="Fast Phrase" icon={Zap} variant="violet" style={styles.label} />

      <Card variant="overlay" padding="lg" style={styles.card}>
        <Text style={styles.prompt}>{drill.prompt}</Text>
      </Card>

      {!verdict && (
        <Button
          title={isListening ? 'Stop and check' : 'Speak'}
          variant={isListening ? 'danger' : 'accent'}
          size="lg"
          iconLeft={isListening ? Square : Mic}
          onPress={handleVoicePress}
          fullWidth
        />
      )}

      {isListening && (
        <Text style={styles.interim}>
          {transcript || 'Listening... Tap Stop when finished.'}
        </Text>
      )}

      {visibleVoiceNotice && <Text style={styles.error}>{visibleVoiceNotice}</Text>}

      {verdict && (
        <Card variant="overlay" padding="md" style={styles.feedback}>
          <Text style={[styles.verdictText, verdict.correct ? styles.correct : styles.incorrect]}>
            {verdict.correct ? 'Good!' : 'Not quite'}
          </Text>
          <Text style={styles.detail}>You said: {verdict.userInput}</Text>
          <Text style={styles.detail}>Expected: {targetPhrase}</Text>
          <Button
            title="Continue"
            variant="accent"
            iconLeft={CheckCircle}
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
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    gap: spacing[5],
    padding: spacing[6],
  },
  label: {
    alignSelf: 'center',
  },
  card: {
    gap: spacing[4],
  },
  prompt: {
    color: colors.text,
    fontFamily: typography.fontFamily.serif,
    fontSize: typography.size.xl,
    lineHeight: Math.round(typography.size.xl * typography.lineHeight.normal),
    textAlign: 'center',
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
});
