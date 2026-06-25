import React, { useEffect, useState } from 'react';
import {
  ActivityIndicator,
  ScrollView,
  StyleSheet,
  Switch,
  Text,
  TouchableOpacity,
  View,
} from 'react-native';
import { getSrsTags, getSrsWords } from '../../services/reviewService';
import { B1_PRIORITY_OPTIONS } from '../../services/reviewFilters';
import {
  ALL_TENSES,
  MAX_REVIEW_BATCH_SIZE,
  MIN_REVIEW_BATCH_SIZE,
  REVIEW_BATCH_SIZE_STEP,
  minNewForBatchSize,
  useReviewSettings,
} from '../../contexts/ReviewSettingsContext';
import { Button, Card } from '../ui';
import { colors, spacing, typography } from '../../theme/tokens';

const REVIEW_COLORS = {
  new: colors.accent,
  review: colors.success,
  neutral: colors.textMuted,
};
const NORMAL_LINE_HEIGHT = typeof typography.lineHeight?.normal === 'number'
  ? typography.lineHeight.normal
  : 1.5;
const TAG_HELP_FONT_SIZE = typeof typography.size?.xs === 'number'
  ? typography.size.xs
  : 11;

function daysAgoLabel(isoDate) {
  if (!isoDate) return null;
  const timestamp = new Date(isoDate).getTime();
  if (!Number.isFinite(timestamp)) return null;
  const diff = Math.floor((Date.now() - timestamp) / 86400000);
  if (diff <= 0) return 'today';
  return `${diff}d`;
}

function WordListView({ category, label, color, onBack, b1Priorities }) {
  const [words, setWords] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  useEffect(() => {
    setLoading(true);
    setError(null);
    getSrsWords(category, b1Priorities)
      .then(data => setWords(data.words || []))
      .catch((e) => {
        console.warn('Failed to load review words', e);
        setWords([]);
        setError('Could not load words. Please try again.');
      })
      .finally(() => setLoading(false));
  }, [category, b1Priorities]);

  return (
    <View style={styles.settingsPanelFrame}>
      <Card variant="overlay" padding="lg" style={styles.settingsPanel}>
        <Button
          title="Back"
          variant="ghost"
          size="sm"
          onPress={onBack}
          style={styles.wordListBack}
          textStyle={styles.wordListBackText}
        />
        <Text style={[styles.settingsTitle, { color }]}>{label} ({words.length})</Text>
        {loading ? (
          <ActivityIndicator color={colors.accent} style={styles.wordListSpinner} />
        ) : error ? (
          <Text style={styles.wordListEmpty}>{error}</Text>
        ) : words.length === 0 ? (
          <Text style={styles.wordListEmpty}>No words in this category</Text>
        ) : (
          <ScrollView style={styles.wordListScroll}>
            {words.map(w => {
              const age = daysAgoLabel(
                category === 'due' ? w.next_review_at : w.first_seen_at
              );
              const ageLabel = category === 'due'
                ? (age ? `overdue ${age}` : 'overdue')
                : (age ? `added ${age}` : 'added');
              return (
                <View key={w.canonical_key} style={styles.wordListItem}>
                  <View style={styles.wordListHeader}>
                    <Text style={styles.wordListKey}>{w.canonical_key}</Text>
                    <Text style={styles.wordListAge}>{ageLabel}</Text>
                  </View>
                  <Text style={styles.wordListTranslation}>{w.translation}</Text>
                </View>
              );
            })}
          </ScrollView>
        )}
      </Card>
    </View>
  );
}

export default function ReviewSettingsScreen() {
  const {
    tenses,
    forceNewTags,
    includeTags,
    b1Priorities,
    reviewBatchSize,
    stats,
    closeSettings,
    toggleTense,
    toggleTag,
    toggleIncludeTag,
    toggleB1Priority,
    changeReviewBatchSize,
  } = useReviewSettings();
  const [wordListView, setWordListView] = useState(null);
  const [availableTags, setAvailableTags] = useState([]);

  useEffect(() => {
    getSrsTags()
      .then(data => setAvailableTags(data.tags || []))
      .catch((e) => {
        console.warn('Failed to load SRS tags', e);
        setAvailableTags([]);
      });
  }, []);

  if (wordListView) {
    return (
      <WordListView
        category={wordListView.category}
        label={wordListView.label}
        color={wordListView.color}
        b1Priorities={b1Priorities}
        onBack={() => setWordListView(null)}
      />
    );
  }

  return (
    <ScrollView contentContainerStyle={styles.settingsPanelScroll}>
      <Card variant="overlay" padding="lg" style={styles.settingsPanel}>
        <Text style={styles.screenTitle}>Review Settings</Text>
        {stats && (
          <View style={styles.statsBlock}>
            <Text style={styles.settingsTitle}>Review Summary</Text>
            <View style={styles.statsRow}>
              <TouchableOpacity
                style={styles.statItem}
                onPress={() => setWordListView({ category: 'new', label: 'New Words', color: REVIEW_COLORS.new })}
              >
                <Text style={[styles.statNumber, { color: REVIEW_COLORS.new }]}>{stats.never_reviewed || 0}</Text>
                <Text style={styles.statLabel}>New</Text>
              </TouchableOpacity>
              <TouchableOpacity
                style={styles.statItem}
                onPress={() => setWordListView({ category: 'due', label: 'Due Today', color: REVIEW_COLORS.review })}
              >
                <Text style={[styles.statNumber, { color: REVIEW_COLORS.review }]}>{stats.due_now || 0}</Text>
                <Text style={styles.statLabel}>Due Today</Text>
              </TouchableOpacity>
              <TouchableOpacity
                style={styles.statItem}
                onPress={() => setWordListView({ category: 'all', label: 'All Words', color: REVIEW_COLORS.neutral })}
              >
                <Text style={[styles.statNumber, { color: REVIEW_COLORS.neutral }]}>{stats.total_words || 0}</Text>
                <Text style={styles.statLabel}>Total</Text>
              </TouchableOpacity>
            </View>
          </View>
        )}
        {availableTags.length > 0 && (
          <View style={styles.statsBlock}>
            <Text style={styles.settingsTitle}>Refetch by Tag</Text>
            <Text style={styles.tagHelpText}>
              Turn on a tag to optionally rebuild the queue with tagged new words
              and tagged due words first. Reviewed words that are not due stay
              out, and review counts do not change.
            </Text>
            {availableTags.map((tag) => (
              <View key={tag} style={styles.settingsRow}>
                <Text style={styles.settingsLabel}>{tag}</Text>
                <Switch
                  value={forceNewTags.includes(tag)}
                  onValueChange={() => toggleTag(tag)}
                  trackColor={{ false: colors.border, true: colors.accent }}
                />
              </View>
            ))}
          </View>
        )}
        {availableTags.length > 0 && (
          <View style={styles.statsBlock}>
            <Text style={styles.settingsTitle}>Lesson Vocab Tags</Text>
            <Text style={styles.tagHelpText}>
              Turn on a tag to include words carrying it when a new lesson tries
              to use your recent vocabulary. Untagged words are always eligible;
              tagged words are used only if one of their tags is on here.
            </Text>
            {availableTags.map((tag) => (
              <View key={`include-${tag}`} style={styles.settingsRow}>
                <Text style={styles.settingsLabel}>{tag}</Text>
                <Switch
                  value={includeTags.includes(tag)}
                  onValueChange={() => toggleIncludeTag(tag)}
                  trackColor={{ false: colors.border, true: colors.accent }}
                />
              </View>
            ))}
          </View>
        )}
        <View style={styles.statsBlock}>
          <Text style={styles.settingsTitle}>Review Batch</Text>
          <View style={styles.settingsRow}>
            <Text style={styles.settingsLabel}>Cards per set</Text>
            <View style={styles.stepper}>
              <TouchableOpacity
                style={[
                  styles.stepperButton,
                  reviewBatchSize <= MIN_REVIEW_BATCH_SIZE && styles.stepperButtonDisabled,
                ]}
                disabled={reviewBatchSize <= MIN_REVIEW_BATCH_SIZE}
                onPress={() => changeReviewBatchSize(reviewBatchSize - REVIEW_BATCH_SIZE_STEP)}
              >
                <Text style={styles.stepperButtonText}>-</Text>
              </TouchableOpacity>
              <Text style={styles.stepperValue}>{reviewBatchSize}</Text>
              <TouchableOpacity
                style={[
                  styles.stepperButton,
                  reviewBatchSize >= MAX_REVIEW_BATCH_SIZE && styles.stepperButtonDisabled,
                ]}
                disabled={reviewBatchSize >= MAX_REVIEW_BATCH_SIZE}
                onPress={() => changeReviewBatchSize(reviewBatchSize + REVIEW_BATCH_SIZE_STEP)}
              >
                <Text style={styles.stepperButtonText}>+</Text>
              </TouchableOpacity>
            </View>
          </View>
          <Text style={styles.tagHelpText}>
            New floor: {minNewForBatchSize(reviewBatchSize)} when available.
          </Text>
        </View>
        <View style={styles.statsBlock}>
          <Text style={styles.settingsTitle}>B1 Priority</Text>
          <Text style={styles.tagHelpText}>
            Choose which B1 priority bands can appear in review queues.
          </Text>
          {B1_PRIORITY_OPTIONS.map((priority) => (
            <View key={priority} style={styles.settingsRow}>
              <Text style={styles.settingsLabel}>{priority}</Text>
              <Switch
                value={b1Priorities.includes(priority)}
                onValueChange={() => toggleB1Priority(priority)}
                trackColor={{
                  false: colors.border,
                  true: priority === 'B1_NA' ? colors.warning : colors.success,
                }}
              />
            </View>
          ))}
        </View>
        <Text style={styles.settingsTitle}>Preferred Tenses</Text>
        <Text style={styles.tagHelpText}>
          Used as a preference for recognition cards and required for clean verb
          conjugation drills.
        </Text>
        {ALL_TENSES.map((t) => (
          <View key={t} style={styles.settingsRow}>
            <Text style={styles.settingsLabel}>{t}</Text>
            <Switch
              value={tenses.includes(t)}
              onValueChange={() => toggleTense(t)}
              trackColor={{ false: colors.border, true: colors.success }}
            />
          </View>
        ))}
        <Button
          title="Done"
          variant="accent"
          onPress={closeSettings}
          style={styles.settingsClose}
        />
      </Card>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  settingsPanelScroll: {
    backgroundColor: colors.background,
    flexGrow: 1,
    padding: spacing[7],
  },
  settingsPanelFrame: {
    backgroundColor: colors.background,
    flex: 1,
    padding: spacing[7],
  },
  settingsPanel: {
    alignSelf: 'center',
    gap: spacing[5],
    maxWidth: 340,
    width: '100%',
  },
  screenTitle: {
    color: colors.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size['2xl'],
    fontWeight: typography.weight.bold,
    textAlign: 'center',
  },
  tagHelpText: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: TAG_HELP_FONT_SIZE,
    lineHeight: Math.round(TAG_HELP_FONT_SIZE * NORMAL_LINE_HEIGHT),
    marginBottom: spacing[4],
    textAlign: 'center',
  },
  statsBlock: {
    borderBottomColor: colors.borderSubtle,
    borderBottomWidth: 1,
    paddingBottom: spacing[5],
  },
  statsRow: {
    flexDirection: 'row',
    justifyContent: 'space-around',
    marginTop: spacing[4],
  },
  statItem: {
    alignItems: 'center',
  },
  statNumber: {
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size['2xl'],
    fontWeight: typography.weight.bold,
  },
  statLabel: {
    color: colors.textSubtle,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.xs,
    marginTop: spacing[1],
  },
  settingsTitle: {
    color: colors.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.lg,
    fontWeight: typography.weight.bold,
    marginBottom: spacing[5],
    textAlign: 'center',
  },
  settingsRow: {
    alignItems: 'center',
    flexDirection: 'row',
    justifyContent: 'space-between',
    paddingVertical: spacing[3],
  },
  settingsLabel: {
    color: colors.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.md,
  },
  stepper: {
    alignItems: 'center',
    flexDirection: 'row',
    gap: 10,
  },
  stepperButton: {
    alignItems: 'center',
    backgroundColor: colors.accentSoft,
    borderRadius: 8,
    height: 36,
    justifyContent: 'center',
    width: 36,
  },
  stepperButtonDisabled: {
    opacity: 0.35,
  },
  stepperButtonText: {
    color: colors.accent,
    fontSize: 22,
    fontWeight: '700',
    lineHeight: 24,
  },
  stepperValue: {
    color: colors.text,
    fontSize: 17,
    fontWeight: '700',
    minWidth: 28,
    textAlign: 'center',
  },
  settingsClose: {
    marginTop: spacing[4],
  },
  wordListBack: {
    alignSelf: 'flex-start',
    marginBottom: spacing[4],
  },
  wordListBackText: {
    color: colors.accent,
    fontSize: typography.size.base,
    fontWeight: typography.weight.semibold,
  },
  wordListSpinner: {
    marginTop: spacing[6],
  },
  wordListEmpty: {
    color: colors.textSubtle,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.base,
    marginTop: spacing[6],
    textAlign: 'center',
  },
  wordListScroll: {
    marginTop: spacing[3],
    maxHeight: 400,
  },
  wordListItem: {
    borderBottomColor: colors.borderSubtle,
    borderBottomWidth: StyleSheet.hairlineWidth,
    paddingVertical: spacing[4],
  },
  wordListHeader: {
    alignItems: 'center',
    flexDirection: 'row',
    justifyContent: 'space-between',
  },
  wordListKey: {
    color: colors.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.base,
    fontWeight: typography.weight.semibold,
  },
  wordListAge: {
    color: colors.textSubtle,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.xs,
  },
  wordListTranslation: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
    marginTop: spacing[1],
  },
});
