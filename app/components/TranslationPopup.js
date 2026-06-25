import React, { useState, useEffect, useCallback } from 'react';
import { Modal, StyleSheet, Text, View } from 'react-native';
import { X } from 'lucide-react-native';
import TranslationResult from './TranslationResult';
import { IconButton } from './ui';
import {
  analyzeWord,
  markB1Priority,
  priorityFromAnalysis,
  priorityFromSaveResult,
  reviewFlagMessageFromSaveResult,
  saveWord,
} from '../services/translationService';
import { colors, radii, shadows, spacing, typography } from '../theme/tokens';
import {
  reportTranslationError,
  TRANSLATION_B1_MARK_ERROR_MESSAGE,
  TRANSLATION_LOOKUP_ERROR_MESSAGE,
  TRANSLATION_SAVE_ERROR_MESSAGE,
} from '../utils/translationErrors';

export default function TranslationPopup({ word, visible, onClose }) {
  const [result, setResult] = useState(null);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState(null);
  const [isSaved, setIsSaved] = useState(false);
  const [srs, setSrs] = useState({ canonicalKey: null, priority: null });
  const [priorityMessage, setPriorityMessage] = useState(null);

  useEffect(() => {
    if (!visible || !word) return;
    setResult(null);
    setError(null);
    setIsSaved(false);
    setSrs({ canonicalKey: null, priority: null });
    setPriorityMessage(null);
    setIsLoading(true);

    analyzeWord(word)
      .then((data) => {
        setResult(data);
        setSrs({ canonicalKey: null, priority: priorityFromAnalysis(data) });
      })
      .catch((e) => {
        reportTranslationError(e, 'translation_popup_lookup');
        setError(TRANSLATION_LOOKUP_ERROR_MESSAGE);
      })
      .finally(() => setIsLoading(false));
  }, [word, visible]);

  const handleSave = useCallback(async () => {
    if (!result) return;
    try {
      const saveResult = await saveWord(result, word);
      setSrs(priorityFromSaveResult(saveResult, result));
      setIsSaved(true);
      setPriorityMessage(reviewFlagMessageFromSaveResult(saveResult));
    } catch (e) {
      reportTranslationError(e, 'translation_popup_save');
      setError(TRANSLATION_SAVE_ERROR_MESSAGE);
    }
  }, [result, word]);

  // Tapping a priority on the lookup view saves the word first (if needed) so the
  // server has an SRS entry to mark, then applies the override.
  const handleMarkPriority = useCallback(async (priority) => {
    if (!result) return;
    if (srs.canonicalKey && priority === srs.priority) return;
    const previousPriority = srs.priority;
    setPriorityMessage(null);
    setSrs((current) => ({ ...current, priority })); // optimistic
    try {
      let canonicalKey = srs.canonicalKey;
      if (!canonicalKey) {
        const saveResult = await saveWord(result, word);
        canonicalKey = priorityFromSaveResult(saveResult, result).canonicalKey;
        setPriorityMessage(reviewFlagMessageFromSaveResult(saveResult));
        setIsSaved(true);
      }
      if (!canonicalKey) throw new Error('Missing canonical key after save');
      const marked = await markB1Priority(canonicalKey, priority);
      setSrs({ canonicalKey, priority: marked?.priority || priority });
    } catch (e) {
      reportTranslationError(e, 'translation_popup_mark_b1');
      setSrs((current) => ({ ...current, priority: previousPriority })); // revert
      setPriorityMessage(TRANSLATION_B1_MARK_ERROR_MESSAGE);
    }
  }, [result, word, srs.canonicalKey, srs.priority]);

  const handleRetry = useCallback(() => {
    if (!word) return;
    setError(null);
    setIsSaved(false);
    setSrs({ canonicalKey: null, priority: null });
    setPriorityMessage(null);
    setIsLoading(true);
    analyzeWord(word)
      .then((data) => {
        setResult(data);
        setSrs({ canonicalKey: null, priority: priorityFromAnalysis(data) });
      })
      .catch((e) => {
        reportTranslationError(e, 'translation_popup_lookup_retry');
        setError(TRANSLATION_LOOKUP_ERROR_MESSAGE);
      })
      .finally(() => setIsLoading(false));
  }, [word]);

  return (
    <Modal visible={visible} transparent animationType="slide">
      <View style={styles.overlay}>
        <View style={styles.popup}>
          <View style={styles.header}>
            <Text style={styles.headerWord}>{word}</Text>
            <IconButton
              icon={X}
              size="sm"
              variant="soft"
              accessibilityLabel="Close translation"
              onPress={onClose}
            />
          </View>
          <TranslationResult
            result={result}
            isLoading={isLoading}
            error={error}
            onSave={handleSave}
            isSaved={isSaved}
            onRetry={handleRetry}
            canonicalKey={srs.canonicalKey}
            activePriority={srs.priority}
            onMarkPriority={handleMarkPriority}
            saveMessage={priorityMessage}
          />
        </View>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  overlay: {
    backgroundColor: colors.scrim,
    flex: 1,
    justifyContent: 'flex-end',
  },
  popup: {
    ...shadows.lg,
    backgroundColor: colors.background,
    borderColor: colors.borderSubtle,
    borderTopLeftRadius: radii.xl,
    borderTopRightRadius: radii.xl,
    borderWidth: 1,
    gap: spacing[4],
    maxHeight: '70%',
    padding: spacing[5],
  },
  header: {
    alignItems: 'center',
    flexDirection: 'row',
    justifyContent: 'space-between',
    gap: spacing[4],
  },
  headerWord: {
    color: colors.text,
    flex: 1,
    fontFamily: typography.fontFamily.serif,
    fontSize: typography.size.xl,
    fontWeight: typography.weight.bold,
    fontStyle: 'italic',
    lineHeight: Math.round(typography.size.xl * typography.lineHeight.snug),
  },
});
