import React, { useState, useEffect } from 'react';
import {
  ActivityIndicator,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from 'react-native';
import { ArrowRight, BookOpen, TriangleAlert } from 'lucide-react-native';
import {
  requestReadingBoost,
  markReadingBoostComplete,
} from '../../../services/readingBoostService';
import * as clustersSeen from '../../../services/clustersSeen';
import { logError } from '../../../services/analytics';
import { Button, Card, Chip, EmptyState } from '../../ui';
import { colors, radii, spacing, typography } from '../../../theme/tokens';
import ComprehensionScreen from './ComprehensionScreen';
import ProductionFollowupScreen from './ProductionFollowupScreen';

const PHASES = {
  LOADING: 'loading',
  READING: 'reading',
  COMPREHENSION: 'comprehension',
  FOLLOWUP: 'followup',
  ERROR: 'error',
};

const READING_BOOST_ERROR_MESSAGE = 'Could not load Reading Boost. Skip this scenario for now.';
const READING_BOOST_TIMEOUT_MESSAGE = 'Reading Boost is taking longer than expected. Skip this scenario for now.';

function reportError(error, context) {
  const normalizedError = error instanceof Error
    ? error
    : new Error(String(error || 'Unknown Reading Boost error'));
  logError(normalizedError, { context });
}

/**
 * ReadingBoostScreen (F.2 / §13.7).
 *
 * Gate before new scenario clusters: shows reading + comprehension +
 * production followup. On completion, marks scenario_cluster_id as seen
 * (clustersSeen.markSeen) and calls onComplete so the parent can route
 * forward to the scenario itself.
 */
export default function ReadingBoostScreen({
  targetWords,
  level = 'B1',
  category,
  activeTenses = [],
  onComplete,
  onSkip,
}) {
  const [phase, setPhase] = useState(PHASES.LOADING);
  const [boost, setBoost] = useState(null);
  const [scenarioClusterId, setScenarioClusterId] = useState(null);
  const [error, setError] = useState(null);
  const safeTargetWords = Array.isArray(targetWords) ? targetWords : [];
  const safeActiveTenses = Array.isArray(activeTenses) ? activeTenses : [];
  const targetWordsKey = safeTargetWords.join('\u0001');
  const activeTensesKey = safeActiveTenses.join('\u0001');

  useEffect(() => {
    let mounted = true;
    const POLL_INTERVAL_MS = 1500;
    const MAX_POLL_ATTEMPTS = 8;
    let timeoutHandle;

    async function fetchOnce(attempt) {
      if (!mounted) return;
      try {
        const result = await requestReadingBoost({
          targetWords: safeTargetWords,
          level,
          category,
          activeTenses: safeActiveTenses,
        });
        if (!mounted) return;
        const clusterId = result.payload?.scenario_cluster_id || null;
        if (clusterId && (await clustersSeen.isSeen(clusterId))) {
          if (!mounted) return;
          onComplete?.({ scenarioClusterId: clusterId, alreadySeen: true });
          return;
        }
        if (result.status === 200 && result.payload?.reading_boost) {
          setBoost(result.payload.reading_boost);
          setScenarioClusterId(clusterId);
          setPhase(PHASES.READING);
          return;
        }
        if (result.status === 202) {
          setScenarioClusterId(clusterId);
          if (attempt + 1 >= MAX_POLL_ATTEMPTS) {
            reportError(new Error('Reading Boost generation timed out'), 'reading_boost_timeout');
            setPhase(PHASES.ERROR);
            setError(READING_BOOST_TIMEOUT_MESSAGE);
            return;
          }
          timeoutHandle = setTimeout(() => fetchOnce(attempt + 1), POLL_INTERVAL_MS);
          return;
        }
        reportError(
          result.payload?.error || `Reading Boost request returned status ${result.status}`,
          'reading_boost_response'
        );
        setPhase(PHASES.ERROR);
        setError(READING_BOOST_ERROR_MESSAGE);
      } catch (e) {
        if (!mounted) return;
        reportError(e, 'reading_boost_request');
        setPhase(PHASES.ERROR);
        setError(READING_BOOST_ERROR_MESSAGE);
      }
    }

    fetchOnce(0);

    return () => {
      mounted = false;
      if (timeoutHandle) clearTimeout(timeoutHandle);
    };
  }, [targetWordsKey, level, category, activeTensesKey, onComplete]);

  const handleReadingDone = () => setPhase(PHASES.COMPREHENSION);
  const handleComprehensionDone = () => setPhase(PHASES.FOLLOWUP);
  const handleFollowupDone = async () => {
    if (scenarioClusterId) {
      await clustersSeen.markSeen(scenarioClusterId);
      // Best-effort gate-F instrumentation; failure does not block the user.
      markReadingBoostComplete(scenarioClusterId).catch(() => {});
    }
    onComplete?.({ scenarioClusterId });
  };

  if (phase === PHASES.LOADING) {
    return (
      <View style={styles.center}>
        <ActivityIndicator size="large" color={colors.accent} />
        <Text style={styles.loadingText}>Preparing your reading…</Text>
      </View>
    );
  }

  if (phase === PHASES.ERROR) {
    return (
      <View style={styles.center}>
        <EmptyState
          icon={TriangleAlert}
          title="Reading Boost unavailable"
          message={error}
          action={(
            <Button
              title="Skip scenario for now"
              variant="secondary"
              onPress={onSkip}
              fullWidth
            />
          )}
        />
      </View>
    );
  }

  if (phase === PHASES.READING) {
    const glossary = boost.gloss || boost.glossary;
    return (
      <ScrollView style={styles.container} contentContainerStyle={styles.content}>
        <Chip label="Reading Boost" icon={BookOpen} variant="violet" />
        <Text style={styles.title}>{boost.title || category}</Text>
        <Card variant="overlay" padding="lg" style={styles.readingCard}>
          <Text style={styles.body}>
            {boost.reading || boost.passage_it || boost.text || ''}
          </Text>
        </Card>
        {Array.isArray(glossary) && glossary.length > 0 ? (
          <View style={styles.glossary}>
            {glossary.map((g, i) => (
              <Text key={i} style={styles.gloss}>
                {g.it} — {g.en}
              </Text>
            ))}
          </View>
        ) : null}
        <Button
          title="Continue"
          variant="accent"
          iconRight={ArrowRight}
          onPress={handleReadingDone}
        />
      </ScrollView>
    );
  }

  if (phase === PHASES.COMPREHENSION) {
    return (
      <ComprehensionScreen
        questions={boost.comprehension || boost.comprehension_questions || []}
        onDone={handleComprehensionDone}
      />
    );
  }

  if (phase === PHASES.FOLLOWUP) {
    return (
      <ProductionFollowupScreen
        prompt={boost.production_followup || boost.production_followups?.[0] || {}}
        onDone={handleFollowupDone}
      />
    );
  }

  return null;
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
  loadingText: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.base,
    marginTop: spacing[4],
  },
  title: {
    color: colors.text,
    fontFamily: typography.fontFamily.serif,
    fontSize: typography.size['2xl'],
    fontWeight: typography.weight.bold,
    lineHeight: Math.round(typography.size['2xl'] * typography.lineHeight.snug),
  },
  readingCard: {
    gap: spacing[4],
  },
  body: {
    color: colors.text,
    fontFamily: typography.fontFamily.serif,
    fontSize: typography.size.lg,
    lineHeight: Math.round(typography.size.lg * typography.lineHeight.relaxed),
  },
  glossary: {
    backgroundColor: colors.accentSoft,
    borderColor: colors.borderSubtle,
    borderRadius: radii.md,
    borderWidth: 1,
    gap: spacing[2],
    padding: spacing[4],
  },
  gloss: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
    fontStyle: 'italic',
    lineHeight: Math.round(typography.size.sm * typography.lineHeight.normal),
  },
});
