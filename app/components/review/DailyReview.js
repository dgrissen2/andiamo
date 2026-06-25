import React, { useEffect, useState } from 'react';
import {
  View,
  Text,
  ScrollView,
  ActivityIndicator,
  StyleSheet,
} from 'react-native';
import { unifiedCounts } from '../../services/unifiedQueue';
import { getDueReviews } from '../../services/reviewService';
import * as productionService from '../../services/productionService';
import { Button, Card, EmptyState, SectionHeader } from '../ui';
import { colors, shadows, spacing, typography } from '../../theme/tokens';

const DAILY_REVIEW_LOAD_ERROR = 'Could not load review queue. Please try again.';

/**
 * DailyReview (G.3) — top-level unified review screen.
 *
 * Loads recognition_due + production_due, merges via unifiedQueue, and
 * routes each item to the correct sub-screen handler. The actual card
 * rendering is delegated to the existing recognition + production
 * components — DailyReview is the dispatcher.
 */
export default function DailyReview({ onLaunchRecognition, onLaunchProduction, onExit }) {
  const [phase, setPhase] = useState('loading');
  const [counts, setCounts] = useState({ recognition: 0, production: 0, total: 0 });
  const [error, setError] = useState(null);

  useEffect(() => {
    let mounted = true;
    (async () => {
      try {
        const [recRes, prodRes] = await Promise.all([
          getDueReviews(60),
          productionService.getDueWords(60),
        ]);
        if (!mounted) return;
        // /review/due returns {count, words}; production /due returns {due}.
        const rec = Array.isArray(recRes?.words) ? recRes.words : [];
        const prod = Array.isArray(prodRes?.due) ? prodRes.due : [];
        // Note: mergeQueues is available for a future fully-interleaved
        // session; this milestone keeps the launchpad simple — two routes
        // that hand off to the existing standalone flows.
        setCounts(unifiedCounts(rec, prod));
        setPhase('intro');
      } catch (e) {
        if (mounted) {
          console.warn('Failed to load daily review queue', e);
          setError(DAILY_REVIEW_LOAD_ERROR);
          setPhase('error');
        }
      }
    })();
    return () => {
      mounted = false;
    };
  }, []);

  if (phase === 'loading') {
    return (
      <View style={styles.center}>
        <ActivityIndicator size="large" color={colors.accent} />
      </View>
    );
  }

  if (phase === 'error') {
    return (
      <View style={styles.center}>
        <EmptyState title="Review is unavailable" message={error} />
      </View>
    );
  }

  return (
    <ScrollView style={styles.container} contentContainerStyle={styles.content}>
      <SectionHeader
        eyebrow="DAILY REVIEW"
        title="Review queue"
        subtitle={`${counts.total} cards waiting`}
        style={styles.header}
      />

      <View style={styles.statsRow}>
        <Card style={[styles.statBlock, styles.statBlockLeading]} padding="sm">
          <Text style={styles.statNumber}>{counts.recognition}</Text>
          <Text style={styles.statLabel}>Recognition</Text>
        </Card>
        <Card style={styles.statBlock} padding="sm">
          <Text style={styles.statNumber}>{counts.production}</Text>
          <Text style={styles.statLabel}>Production</Text>
        </Card>
      </View>

      <Button
        title="Start recognition session"
        fullWidth
        style={styles.action}
        disabled={counts.recognition === 0}
        onPress={onLaunchRecognition}
      />
      <Button
        title="Start production session"
        fullWidth
        variant="secondary"
        style={styles.action}
        disabled={counts.production === 0}
        onPress={onLaunchProduction}
      />

      {onExit && (
        <Button
          title="Done for now"
          fullWidth
          variant="ghost"
          onPress={onExit}
        />
      )}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    backgroundColor: colors.background,
  },
  content: {
    padding: spacing[6],
    paddingBottom: spacing[9],
  },
  center: {
    alignItems: 'center',
    backgroundColor: colors.background,
    flex: 1,
    justifyContent: 'center',
    padding: spacing[8],
  },
  header: {
    marginBottom: spacing[6],
  },
  statsRow: {
    flexDirection: 'row',
    marginBottom: spacing[6],
  },
  statBlock: {
    alignItems: 'center',
    flex: 1,
    ...shadows.sm,
  },
  statBlockLeading: {
    marginRight: spacing[4],
  },
  statNumber: {
    color: colors.accent,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size['3xl'],
    fontWeight: typography.weight.bold,
    lineHeight: Math.round(typography.size['3xl'] * typography.lineHeight.tight),
  },
  statLabel: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.xs,
    fontWeight: typography.weight.semibold,
    letterSpacing: typography.tracking.wide,
    textTransform: 'uppercase',
  },
  action: {
    marginBottom: spacing[3],
  },
});
