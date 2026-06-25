import React, { useState, useCallback, useEffect, useRef } from 'react';
import { Keyboard, StyleSheet, TextInput, View } from 'react-native';
import { Mic, Search, Square, X } from 'lucide-react-native';
import TranslationResult from './TranslationResult';
import { Button, Card, IconButton } from './ui';
import {
  analyzeWord,
  markB1Priority,
  priorityFromAnalysis,
  priorityFromSaveResult,
  reviewFlagMessageFromSaveResult,
  saveWord,
} from '../services/translationService';
import useItalianSpeechInput from '../hooks/useItalianSpeechInput';
import { colors, radii, spacing, typography } from '../theme/tokens';
import {
  getVisibleSpeechError,
  reportTranslationError,
  TRANSLATION_B1_MARK_ERROR_MESSAGE,
  TRANSLATION_LOOKUP_ERROR_MESSAGE,
  TRANSLATION_SAVE_ERROR_MESSAGE,
} from '../utils/translationErrors';

export default function DictionaryScreen({ autoListen, onAutoListenConsumed }) {
  const [query, setQuery] = useState('');
  const [result, setResult] = useState(null);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState(null);
  const [isSaved, setIsSaved] = useState(false);
  const [saveMessage, setSaveMessage] = useState('');
  const [srs, setSrs] = useState({ canonicalKey: null, priority: null });
  const [lastQuery, setLastQuery] = useState('');
  const completedSpeechRef = useRef(false);

  const translateText = useCallback(async (text) => {
    if (!text) return;

    Keyboard.dismiss();
    setIsLoading(true);
    setError(null);
    setResult(null);
    setIsSaved(false);
    setSaveMessage('');
    setSrs({ canonicalKey: null, priority: null });
    setLastQuery(text);

    try {
      const data = await analyzeWord(text);
      setResult(data);
      setSrs({ canonicalKey: null, priority: priorityFromAnalysis(data) });
    } catch (e) {
      reportTranslationError(e, 'dictionary_lookup');
      setError(TRANSLATION_LOOKUP_ERROR_MESSAGE);
    } finally {
      setIsLoading(false);
    }
  }, []);

  const completeSpeechQuery = useCallback(
    (text) => {
      const spoken = (text || '').trim();
      if (!spoken || completedSpeechRef.current) return;
      completedSpeechRef.current = true;
      setQuery(spoken);
      translateText(spoken);
    },
    [translateText]
  );

  const speech = useItalianSpeechInput({
    onResult: (text) => setQuery(text),
    onFinal: completeSpeechQuery,
  });

  const { isListening } = speech;

  const handleTranslate = useCallback(() => {
    translateText(query.trim());
  }, [query, translateText]);

  useEffect(() => {
    if (speech.error) {
      reportTranslationError(speech.error, 'dictionary_speech');
      setError(getVisibleSpeechError(speech.error));
    }
  }, [speech.error]);

  const handleMic = useCallback(async () => {
    if (isListening) {
      const latest = speech.stop();
      const text = (latest || speech.getTranscript?.() || query || '').trim();
      completeSpeechQuery(text);
      return;
    }
    setError(null);
    setResult(null);
    setQuery('');
    completedSpeechRef.current = false;
    speech.start();
  }, [isListening, speech, query, completeSpeechQuery]);

  useEffect(() => {
    if (autoListen) {
      onAutoListenConsumed?.();
      speech.start();
    }
  }, [autoListen, onAutoListenConsumed]);

  const handleSave = useCallback(async () => {
    if (!result) return;
    try {
      const saveResult = await saveWord(result, lastQuery);
      setSrs(priorityFromSaveResult(saveResult, result));
      setIsSaved(true);
      setSaveMessage(reviewFlagMessageFromSaveResult(saveResult));
    } catch (e) {
      reportTranslationError(e, 'dictionary_save');
      setError(TRANSLATION_SAVE_ERROR_MESSAGE);
    }
  }, [result, lastQuery]);

  // Tapping a priority saves the word first (if needed) so the server has an SRS
  // entry to mark, then applies the override.
  const handleMarkPriority = useCallback(async (priority) => {
    if (!result) return;
    if (srs.canonicalKey && priority === srs.priority) return;
    const previousPriority = srs.priority;
    setSrs((current) => ({ ...current, priority })); // optimistic
    try {
      let canonicalKey = srs.canonicalKey;
      if (!canonicalKey) {
        const saveResult = await saveWord(result, lastQuery);
        canonicalKey = priorityFromSaveResult(saveResult, result).canonicalKey;
        setIsSaved(true);
      }
      if (!canonicalKey) throw new Error('Missing canonical key after save');
      const marked = await markB1Priority(canonicalKey, priority);
      setSrs({ canonicalKey, priority: marked?.priority || priority });
    } catch (e) {
      reportTranslationError(e, 'dictionary_mark_b1');
      setSrs((current) => ({ ...current, priority: previousPriority })); // revert
      setSaveMessage(TRANSLATION_B1_MARK_ERROR_MESSAGE);
    }
  }, [result, lastQuery, srs.canonicalKey, srs.priority]);

  const handleRetry = useCallback(() => {
    if (lastQuery) {
      setQuery(lastQuery);
      translateText(lastQuery);
    }
  }, [lastQuery, translateText]);

  return (
    <View style={styles.container}>
      <Card variant="overlay" padding="md" style={styles.searchCard}>
        <View style={styles.inputWrapper}>
          <TextInput
            style={[styles.input, isListening && styles.inputListening]}
            value={query}
            onChangeText={setQuery}
            placeholder={isListening ? 'Listening for Italian...' : 'Type an Italian word or phrase...'}
            placeholderTextColor={colors.textSubtle}
            returnKeyType="search"
            onSubmitEditing={handleTranslate}
            autoCorrect={false}
            autoCapitalize="none"
            multiline
            numberOfLines={2}
            editable={!isListening}
            accessibilityLabel="Italian word or phrase"
          />
          {query.length > 0 && !isListening && (
            <IconButton
              icon={X}
              size="sm"
              variant="ghost"
              style={styles.clearButton}
              accessibilityLabel="Clear dictionary query"
              onPress={() => setQuery('')}
            />
          )}
        </View>
        <View style={styles.actionRow}>
          <IconButton
            icon={isListening ? Square : Mic}
            variant={isListening ? 'danger' : 'soft'}
            accessibilityLabel={isListening ? 'Stop listening' : 'Start voice lookup'}
            onPress={handleMic}
          />
          <Button
            title="Translate"
            variant="accent"
            iconLeft={Search}
            disabled={!query.trim() || isLoading || isListening}
            onPress={handleTranslate}
            style={styles.translateButton}
          />
        </View>
      </Card>

      <TranslationResult
        result={result}
        isLoading={isLoading}
        error={error}
        onSave={handleSave}
        isSaved={isSaved}
        saveMessage={saveMessage}
        onRetry={handleRetry}
        canonicalKey={srs.canonicalKey}
        activePriority={srs.priority}
        onMarkPriority={handleMarkPriority}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    gap: spacing[5],
    padding: spacing[5],
  },
  searchCard: {
    gap: spacing[4],
  },
  inputWrapper: {
    position: 'relative',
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
    minHeight: 76,
    paddingHorizontal: spacing[4],
    paddingRight: spacing[10],
    paddingVertical: spacing[4],
    textAlignVertical: 'top',
  },
  inputListening: {
    backgroundColor: colors.dangerSoft,
    borderColor: colors.danger,
  },
  clearButton: {
    position: 'absolute',
    right: spacing[2],
    top: spacing[2],
  },
  actionRow: {
    alignItems: 'center',
    flexDirection: 'row',
    gap: spacing[3],
    justifyContent: 'flex-end',
  },
  translateButton: {
    flex: 1,
  },
});
