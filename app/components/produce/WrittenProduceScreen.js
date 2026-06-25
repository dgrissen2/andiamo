import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  ActivityIndicator,
  KeyboardAvoidingView,
  Platform,
  Text,
  View,
} from 'react-native';
import { RefreshCw, Settings } from 'lucide-react-native';
import { Button, EmptyState } from '../ui';
import { colors } from '../../theme/tokens';
import {
  availableProduceCategories,
  buildWrittenProduceExercises,
} from '../../utils/writtenProduceGenerator';
import {
  WrittenProduceExerciseCard,
  WrittenProduceSettingsPanel,
  styles,
} from './writtenProduceComponents';
import {
  loadWrittenProduceSettings,
  saveWrittenProduceSettings,
} from '../../services/writtenProduceSettings';
import { getWrittenProduceWordPool } from '../../services/writtenProduceService';

const LOAD_ERROR = 'Could not load reviewed words. Please try again.';
const SAVE_ERROR = 'Could not save Produce settings. Please try again.';

export default function WrittenProduceScreen() {
  const [settings, setSettings] = useState(null);
  const [wordPool, setWordPool] = useState([]);
  const [exercises, setExercises] = useState([]);
  const [diagnostics, setDiagnostics] = useState(null);
  const [currentIndex, setCurrentIndex] = useState(0);
  const [score, setScore] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [showSettings, setShowSettings] = useState(false);

  const categories = useMemo(() => availableProduceCategories(wordPool), [wordPool]);

  const rebuild = useCallback((nextSettings, nextWordPool = wordPool) => {
    const result = buildWrittenProduceExercises(nextWordPool, nextSettings);
    setExercises(result.exercises);
    setDiagnostics(result.diagnostics);
    setCurrentIndex(0);
    setScore(0);
  }, [wordPool]);

  const load = useCallback(async () => {
    try {
      setLoading(true);
      setError(null);
      const [savedSettings, words] = await Promise.all([
        loadWrittenProduceSettings(),
        getWrittenProduceWordPool(),
      ]);
      setSettings(savedSettings);
      setWordPool(words);
      const result = buildWrittenProduceExercises(words, savedSettings);
      setExercises(result.exercises);
      setDiagnostics(result.diagnostics);
      setCurrentIndex(0);
      setScore(0);
    } catch (e) {
      console.warn('Failed to load written produce practice', e);
      setError(LOAD_ERROR);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const saveSettings = useCallback(async (nextSettings) => {
    try {
      const saved = await saveWrittenProduceSettings(nextSettings);
      setSettings(saved);
      rebuild(saved);
      setShowSettings(false);
    } catch (e) {
      console.warn('Failed to save written produce settings', e);
      setError(SAVE_ERROR);
      setShowSettings(false);
    }
  }, [rebuild]);

  const handleResult = useCallback((correct) => {
    if (correct) setScore((value) => value + 1);
  }, []);

  const handleNext = useCallback(() => {
    setCurrentIndex((index) => index + 1);
  }, []);

  if (loading || !settings) {
    return (
      <View style={styles.centered}>
        <ActivityIndicator size="large" color={colors.accent} />
        <Text style={styles.loadingText}>Loading Produce...</Text>
      </View>
    );
  }

  if (showSettings) {
    return (
      <WrittenProduceSettingsPanel
        settings={settings}
        categories={categories}
        onSave={saveSettings}
        onCancel={() => setShowSettings(false)}
      />
    );
  }

  if (error) {
    return (
      <View style={styles.centered}>
        <EmptyState
          title="Produce is unavailable"
          message={error}
          action={<Button title="Retry" variant="accent" iconLeft={RefreshCw} onPress={load} />}
        />
      </View>
    );
  }

  if (exercises.length === 0) {
    return (
      <View style={styles.centered}>
        <EmptyState
          title="No reviewed verbs ready"
          message="Produce only uses words you have reviewed before."
          action={(
            <View style={styles.emptyActions}>
              <Button title="Settings" variant="secondary" iconLeft={Settings} onPress={() => setShowSettings(true)} fullWidth />
              <Button title="Refresh" variant="accent" iconLeft={RefreshCw} onPress={load} fullWidth />
            </View>
          )}
        />
      </View>
    );
  }

  if (currentIndex >= exercises.length) {
    return (
      <View style={styles.centered}>
        <EmptyState
          title={`${score}/${exercises.length}`}
          message="sentences completed"
          action={(
            <View style={styles.emptyActions}>
              <Button title="New set" variant="accent" iconLeft={RefreshCw} onPress={() => rebuild(settings)} fullWidth />
              <Button title="Settings" variant="secondary" iconLeft={Settings} onPress={() => setShowSettings(true)} fullWidth />
            </View>
          )}
        />
      </View>
    );
  }

  const exercise = exercises[currentIndex];

  return (
    <KeyboardAvoidingView
      style={styles.container}
      behavior={Platform.OS === 'ios' ? 'padding' : undefined}
    >
      <View style={styles.header}>
        <View>
          <Text style={styles.kicker}>Produce</Text>
          <Text style={styles.progress}>
            {currentIndex + 1}/{exercises.length}
          </Text>
        </View>
        <Button
          title="Settings"
          variant="secondary"
          size="sm"
          iconLeft={Settings}
          onPress={() => setShowSettings(true)}
        />
      </View>

      {diagnostics && (
        <Text style={styles.coverageText}>
          {diagnostics.selectedWordCount} words · {diagnostics.prepositionSentenceCount} preposition sentences
        </Text>
      )}

      <WrittenProduceExerciseCard
        exercise={exercise}
        onResult={handleResult}
        onNext={handleNext}
        isLast={currentIndex + 1 >= exercises.length}
      />
    </KeyboardAvoidingView>
  );
}

