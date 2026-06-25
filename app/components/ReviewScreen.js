import React, { useState, useEffect, useCallback } from 'react';
import {
  Alert,
  View,
  Text,
  ActivityIndicator,
} from 'react-native';
import {
  getDueReviews,
  getReviewExercises,
} from '../services/reviewService';
import {
  filterWordsByB1Priorities,
  getWordB1Priority,
} from '../services/reviewFilters';
import { minNewForBatchSize, useReviewSettings } from '../contexts/ReviewSettingsContext';
import { Button, EmptyState } from './ui';
import {
  ExerciseDiagnosticsPanel,
  buildExerciseDiagnostics,
  logReviewExerciseStep,
} from './review/exerciseDiagnostics';
import { ExercisePhase, FlashcardPhase } from './review/reviewPhases';
import { styles } from './review/reviewStyles';
import { colors } from '../theme/tokens';

const REVIEW_LOAD_ERROR = 'Could not refresh reviews. Please try again.';

function reviewWordKeys(words = []) {
  return words.map((word) => word?.canonical_key).filter(Boolean);
}

// ─── Main ReviewScreen ───

export default function ReviewScreen({ onReviewComplete, isVisible }) {
  const [phase, setPhase] = useState('loading'); // loading, cards, exercises, done
  const [words, setWords] = useState([]);
  const [reviewedKeys, setReviewedKeys] = useState([]);
  const [exercises, setExercises] = useState([]);
  const [exerciseDiagnostics, setExerciseDiagnostics] = useState(null);
  const [error, setError] = useState(null);
  const [sessionVersion, setSessionVersion] = useState(0);
  const {
    settingsReady,
    tenses,
    refs: {
      tensesRef,
      forceNewTagsRef,
      b1PrioritiesRef,
      reviewBatchSizeRef,
    },
    closeSettings,
    refreshStats,
    registerReviewQueueHandlers,
  } = useReviewSettings();

  const applyDueWords = useCallback((raw) => {
    logReviewExerciseStep('due_words_apply', {
      count: raw.length,
      canonical_keys: reviewWordKeys(raw),
      b1_priorities: raw.map((word) => ({
        canonical_key: word?.canonical_key,
        b1_priority: getWordB1Priority(word),
      })),
    });
    if (raw.length === 0) {
      setWords([]);
      setReviewedKeys([]);
      setExercises([]);
      setExerciseDiagnostics(null);
      setSessionVersion((version) => version + 1);
      setPhase('cards');
      return;
    }

    const augmented = raw.map((w) => ({ ...w, _reverse: false }));

    setWords(augmented);
    setReviewedKeys(raw.map((w) => w.canonical_key));
    setExercises([]);
    setExerciseDiagnostics(null);
    setSessionVersion((version) => version + 1);
    setPhase('cards');
  }, []);

  const fetchDue = useCallback(async ({ preserveCurrentSession = false } = {}) => {
    if (!settingsReady) return false;
    if (!preserveCurrentSession) {
      setPhase('loading');
      setError(null);
      setWords([]);
      setReviewedKeys([]);
      setExercises([]);
      setExerciseDiagnostics(null);
    }

    try {
      logReviewExerciseStep('due_words_request_start', {
        limit: reviewBatchSizeRef.current,
        min_new: minNewForBatchSize(reviewBatchSizeRef.current),
        force_new_tags: forceNewTagsRef.current,
        b1_priorities: b1PrioritiesRef.current,
        tenses: tensesRef.current,
      });
      const data = await getDueReviews(
        reviewBatchSizeRef.current,
        forceNewTagsRef.current,
        b1PrioritiesRef.current,
        { minNew: minNewForBatchSize(reviewBatchSizeRef.current) }
      );
      logReviewExerciseStep('due_words_response', {
        count: (data.words || []).length,
        server_count: data.count,
        canonical_keys: reviewWordKeys(data.words || []),
      });
      applyDueWords(data.words || []);
      return true;
    } catch (e) {
      logReviewExerciseStep('due_words_error', {
        error: String(e?.message || e),
      });
      console.warn('Failed to load reviews', e);
      if (preserveCurrentSession) {
        Alert.alert('Refetch failed', REVIEW_LOAD_ERROR);
        return false;
      }
      setError(REVIEW_LOAD_ERROR);
      setPhase('cards');
      return false;
    }
  }, [applyDueWords, settingsReady, reviewBatchSizeRef, forceNewTagsRef, b1PrioritiesRef, tensesRef]);

  const fetchStats = refreshStats;

  const refreshReviewQueue = useCallback(() => {
    closeSettings();
    fetchDue().then((success) => {
      if (!success) return;
      fetchStats();
    });
  }, [closeSettings, fetchDue, fetchStats]);

  const promptReviewQueueRefresh = useCallback((reason, onKeepCurrent = null) => {
    Alert.alert(
      'Refresh review queue?',
      `${reason} Refresh now to rebuild Recognize with the current filters and tenses, clearing any cards or exercises already loaded.`,
      [
        {
          text: 'Keep current queue',
          style: 'cancel',
          onPress: onKeepCurrent || undefined,
        },
        {
          text: 'Refresh now',
          onPress: refreshReviewQueue,
        },
      ],
      { onDismiss: onKeepCurrent || undefined },
    );
  }, [refreshReviewQueue]);

  const refetchCurrentQueue = useCallback(() => {
    return fetchDue({ preserveCurrentSession: true }).then((success) => {
      if (!success) return false;
      closeSettings();
      fetchStats();
      return true;
    });
  }, [closeSettings, fetchDue, fetchStats]);

  const applyB1PriorityChange = useCallback((next) => {
    setExercises([]);
    setExerciseDiagnostics(null);
    const filtered = filterWordsByB1Priorities(words, next);
    setWords(filtered);
    setReviewedKeys(filtered.map((word) => word.canonical_key));
    if (filtered.length === 0 && phase !== 'loading') setPhase('cards');
    closeSettings();
    fetchDue().then((success) => {
      if (!success) return;
      fetchStats();
    });
  }, [closeSettings, fetchDue, fetchStats, phase, words]);

  const refreshAfterSettingsChange = useCallback(() => {
    closeSettings();
    fetchDue().then((success) => {
      if (!success) return;
      fetchStats();
    });
  }, [closeSettings, fetchDue, fetchStats]);

  useEffect(() => {
    return registerReviewQueueHandlers({
      promptReviewQueueRefresh,
      refetchCurrentQueue,
      applyB1PriorityChange,
      refreshAfterSettingsChange,
    });
  }, [
    registerReviewQueueHandlers,
    promptReviewQueueRefresh,
    refetchCurrentQueue,
    applyB1PriorityChange,
    refreshAfterSettingsChange,
  ]);

  useEffect(() => {
    if (!settingsReady) return;
    fetchDue();
    fetchStats();
  }, [settingsReady, fetchDue, fetchStats]);

  // Re-fetch when tab becomes visible and session is done or empty
  useEffect(() => {
    if (settingsReady && isVisible && (phase === 'done' || (phase === 'cards' && words.length === 0))) {
      fetchDue();
      fetchStats();
    }
  }, [isVisible, settingsReady]); // intentionally only depend on visibility/readiness

  const handleCardsFinished = useCallback(async () => {
    setPhase('loading');
    try {
      logReviewExerciseStep('exercise_generation_request_start', {
        reviewed_count: reviewedKeys.length,
        reviewed_keys: reviewedKeys,
        tenses: tensesRef.current,
        b1_priorities: b1PrioritiesRef.current,
      });
      const data = await getReviewExercises(
        reviewedKeys,
        tensesRef.current,
        b1PrioritiesRef.current
      );
      const diagnostics = buildExerciseDiagnostics(data, reviewedKeys);
      logReviewExerciseStep('exercise_generation_response', {
        client_trace_id: data.client_trace_id,
        server_trace_id: data.trace_id,
        requested_count: data.requested_count ?? reviewedKeys.length,
        eligible_count: data.eligible_count,
        generated_count: data.generated_count ?? (data.exercises || []).length,
        skipped_count: (data.skipped || []).length,
        skip_counts: diagnostics.skip_counts,
        generated_keys: diagnostics.generated_keys,
      });
      setExerciseDiagnostics(diagnostics);
      const ex = data.exercises || [];
      if (ex.length === 0) {
        logReviewExerciseStep('exercise_generation_all_skipped', {
          client_trace_id: data.client_trace_id,
          server_trace_id: data.trace_id,
          skipped: data.skipped || [],
        });
        setPhase('done');
        return;
      }
      setExercises(ex);
      setPhase('exercises');
    } catch (e) {
      logReviewExerciseStep('exercise_generation_error', {
        reviewed_count: reviewedKeys.length,
        error: String(e?.message || e),
      });
      setPhase('done');
    }
  }, [reviewedKeys]);

  const handleExercisesFinished = useCallback(() => {
    setPhase('done');
  }, []);

  const handleStartOver = useCallback(() => {
    fetchDue();
  }, [fetchDue]);

  if (phase === 'loading') {
    return (
      <View style={styles.centered}>
        <ActivityIndicator size="large" color={colors.accent} />
        <Text style={styles.loadingText}>Loading...</Text>
      </View>
    );
  }

  if (error) {
    return (
      <View style={styles.centered}>
        <EmptyState
          title="Review is unavailable"
          message={error}
          action={(
            <Button title="Retry" variant="accent" onPress={fetchDue} />
          )}
        />
      </View>
    );
  }

  const skippedExerciseCount = exerciseDiagnostics?.skipped?.length || 0;
  const skippedExerciseSummary = skippedExerciseCount > 0
    ? `${skippedExerciseCount} reviewed word${skippedExerciseCount === 1 ? '' : 's'} could not produce a valid exercise with the current settings.`
    : null;

  if (phase === 'cards' && words.length === 0) {
    return (
      <View style={styles.centered}>
        <EmptyState
          title="All caught up!"
          message="No words due for review right now."
          action={(
            <View style={styles.emptyActions}>
              <Button title="Refresh" variant="accent" fullWidth onPress={fetchDue} />
            </View>
          )}
        />
      </View>
    );
  }

  if (phase === 'cards') {
    return (
      <FlashcardPhase
        key={sessionVersion}
        words={words}
        tenses={tenses}
        onFinished={handleCardsFinished}
        onReviewComplete={onReviewComplete}
      />
    );
  }

  if (phase === 'exercises') {
    return (
      <ExercisePhase
        exercises={exercises}
        diagnostics={exerciseDiagnostics}
        onFinished={handleExercisesFinished}
      />
    );
  }

  // phase === 'done'
  return (
    <View style={styles.centered}>
      <EmptyState
        title="Sessione completata!"
        message="Flashcard e esercizi finiti."
      />
      {skippedExerciseSummary && (
        <Text style={styles.doneSubtitle}>{skippedExerciseSummary}</Text>
      )}
      <ExerciseDiagnosticsPanel diagnostics={exerciseDiagnostics} compact />
      <View style={styles.emptyActions}>
        <Button title="Ricomincia" variant="accent" fullWidth onPress={handleStartOver} />
      </View>
    </View>
  );
}
