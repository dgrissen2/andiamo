import React, { useState } from 'react';
import {
  ActivityIndicator,
  Alert,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from 'react-native';
import {
  Archive,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Download,
  XCircle,
  Play,
  Plus,
  RotateCcw,
  Trash2,
  X,
} from 'lucide-react-native';
import { Button, Card, Chip, EmptyState, IconButton, SectionHeader } from './ui';
import { colors, shadows, spacing, typography } from '../theme/tokens';

function StatusBadge({ lesson, isDownloaded }) {
  return (
    <View style={styles.badgeRow}>
      {lesson.isNew ? <Chip label="New" variant="coral" /> : null}
      {lesson.source === 'bundled' ? (
        <Chip label="Bundled" variant="neutral" />
      ) : isDownloaded ? (
        <Chip label="Downloaded" variant="violet" />
      ) : (
        <Chip label="Download" variant="warning" />
      )}
    </View>
  );
}

function LessonCard({ lesson, isDownloaded, onSelect, onArchive, onDelete, onDownload }) {
  const canPlay = lesson.source === 'bundled' || isDownloaded;
  const isRemoteNotDownloaded = lesson.source === 'remote' && !isDownloaded;
  const ActionIcon = canPlay ? Play : Download;

  function handlePress() {
    if (canPlay) {
      onSelect(lesson);
    } else {
      onDownload(lesson);
    }
  }

  function handleDismiss() {
    if (isRemoteNotDownloaded) {
      Alert.alert('Remove Lesson?', 'This will permanently remove it from your list.', [
        { text: 'Cancel', style: 'cancel' },
        { text: 'Remove', style: 'destructive', onPress: () => onDelete(lesson) },
      ]);
    } else {
      const msg =
        lesson.source === 'remote' && isDownloaded
          ? 'This will delete the downloaded audio. You can restore later from Archived.'
          : 'You can restore this lesson from the Archived section.';
      Alert.alert('Archive Lesson?', msg, [
        { text: 'Cancel', style: 'cancel' },
        { text: 'Archive', style: 'destructive', onPress: () => onArchive(lesson) },
      ]);
    }
  }

  return (
    <Card style={styles.card} padding="none">
      <Pressable
        accessibilityLabel={`${canPlay ? 'Open' : 'Download'} ${lesson.title}`}
        accessibilityRole="button"
        onPress={handlePress}
        style={({ pressed }) => [styles.cardContent, pressed && styles.cardPressed]}
      >
        <View style={styles.cardText}>
          <Text numberOfLines={2} style={styles.lessonTitle}>{lesson.title}</Text>
          <StatusBadge lesson={lesson} isDownloaded={isDownloaded} />
        </View>
        <ActionIcon color={colors.accent} size={20} strokeWidth={2.2} />
      </Pressable>
      <View style={styles.cardAction}>
        <IconButton
          accessibilityLabel={`${isRemoteNotDownloaded ? 'Remove' : 'Archive'} ${lesson.title}`}
          icon={isRemoteNotDownloaded ? X : Archive}
          onPress={handleDismiss}
          size="sm"
          variant="ghost"
        />
      </View>
    </Card>
  );
}

function GenerationBanner({ job, error, isGenerating, onPress }) {
  const status = job?.status || (isGenerating ? 'pending' : null);
  if (!status) return null;

  const isError = status === 'error';
  const isComplete = status === 'complete';
  const isActive = !isError && !isComplete;
  const title = isError
    ? 'Lesson generation failed'
    : isComplete
      ? 'Lesson ready'
      : job?.progressMessage || 'Generating lesson...';
  const subtitle = isError
    ? error || job?.error || 'Tap to see details and try again.'
    : job?.topic
      ? `Topic: ${job.topic}`
      : null;
  const Icon = isError ? XCircle : CheckCircle2;

  return (
    <Pressable
      accessibilityLabel={isError ? 'Open lesson generation error' : 'Open lesson generation status'}
      accessibilityRole="button"
      onPress={onPress}
    >
      <Card
        variant="flat"
        padding="sm"
        style={[
          styles.generationBanner,
          isError && styles.generationBannerError,
          isComplete && styles.generationBannerComplete,
        ]}
      >
        {isActive ? (
          <ActivityIndicator size="small" color={colors.accent} />
        ) : (
          <Icon
            color={isError ? colors.danger : colors.success}
            size={20}
            strokeWidth={2.2}
          />
        )}
        <View style={styles.generationTextBlock}>
          <Text
            style={[
              styles.generationTitle,
              isError && styles.generationTitleError,
              isComplete && styles.generationTitleComplete,
            ]}
          >
            {title}
          </Text>
          {subtitle ? (
            <Text numberOfLines={2} style={styles.generationSubtitle}>
              {subtitle}
            </Text>
          ) : null}
        </View>
      </Card>
    </Pressable>
  );
}

export default function LessonList({
  activeLessons,
  archivedLessons,
  downloadedIds,
  onSelect,
  onArchive,
  onUnarchive,
  onDelete,
  onDownload,
  onNewLesson,
  isLoading,
  isGenerating,
  activeGenerationJob,
  generationError,
}) {
  const [showArchived, setShowArchived] = useState(false);

  return (
    <View style={styles.container}>
      <View style={styles.header}>
        <SectionHeader
          eyebrow="ASCOLTO"
          title="Lessons"
          subtitle={`${activeLessons.length} active / ${archivedLessons.length} archived`}
          action={onNewLesson ? (
            <Button
              title="New lesson"
              iconLeft={Plus}
              onPress={onNewLesson}
              size="sm"
              variant="secondary"
            />
          ) : null}
        />
        {isLoading ? (
          <View style={styles.loadingRow}>
            <ActivityIndicator size="small" color={colors.accent} />
            <Text style={styles.loadingText}>Loading lessons</Text>
          </View>
        ) : null}
        <GenerationBanner
          job={activeGenerationJob}
          error={generationError}
          isGenerating={isGenerating}
          onPress={onNewLesson}
        />
      </View>

      <ScrollView style={styles.list} contentContainerStyle={styles.listContent}>
        {activeLessons.length === 0 ? (
          <EmptyState
            title="No active lessons"
            message={
              archivedLessons.length > 0
                ? 'Open the archive below to restore a lesson.'
                : 'Create a lesson to begin.'
            }
          />
        ) : (
          activeLessons.map((lesson) => (
            <LessonCard
              key={lesson.id}
              lesson={lesson}
              isDownloaded={downloadedIds.has(lesson.id)}
              onSelect={onSelect}
              onArchive={onArchive}
              onDelete={onDelete}
              onDownload={onDownload}
            />
          ))
        )}

        {archivedLessons.length > 0 && (
          <View style={styles.archivedSection}>
            <Pressable
              accessibilityLabel="Toggle archived lessons"
              accessibilityRole="button"
              accessibilityState={{ expanded: showArchived }}
              onPress={() => setShowArchived(!showArchived)}
              style={({ pressed }) => [styles.archivedHeader, pressed && styles.archivedHeaderPressed]}
            >
              {showArchived ? (
                <ChevronDown color={colors.textMuted} size={18} strokeWidth={2.2} />
              ) : (
                <ChevronRight color={colors.textMuted} size={18} strokeWidth={2.2} />
              )}
              <Text style={styles.archivedHeaderText}>Archived</Text>
              <Chip label={String(archivedLessons.length)} variant="neutral" />
            </Pressable>

            {showArchived &&
              archivedLessons.map((lesson) => (
                <Card key={lesson.id} variant="flat" padding="sm" style={styles.archivedCard}>
                  <Text numberOfLines={2} style={styles.archivedTitle}>{lesson.title}</Text>
                  <View style={styles.archivedActions}>
                    <IconButton
                      accessibilityLabel={`Restore ${lesson.title}`}
                      icon={RotateCcw}
                      onPress={() => onUnarchive(lesson)}
                      size="sm"
                      variant="soft"
                    />
                    <IconButton
                      accessibilityLabel={`Delete ${lesson.title}`}
                      icon={Trash2}
                      onPress={() =>
                        Alert.alert(
                          'Delete Permanently?',
                          'This lesson will be removed from your list. This cannot be undone.',
                          [
                            { text: 'Cancel', style: 'cancel' },
                            {
                              text: 'Delete',
                              style: 'destructive',
                              onPress: () => onDelete(lesson),
                            },
                          ]
                        )
                      }
                      size="sm"
                      variant="danger"
                    />
                  </View>
                </Card>
              ))}
          </View>
        )}
      </ScrollView>
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    backgroundColor: colors.background,
    flex: 1,
  },
  header: {
    paddingHorizontal: spacing[6],
    paddingTop: spacing[5],
    paddingBottom: spacing[3],
  },
  loadingRow: {
    alignItems: 'center',
    flexDirection: 'row',
    marginTop: spacing[3],
  },
  loadingText: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
    marginLeft: spacing[2],
  },
  generationBanner: {
    alignItems: 'center',
    flexDirection: 'row',
    marginTop: spacing[4],
  },
  generationBannerError: {
    backgroundColor: colors.dangerSoft,
  },
  generationBannerComplete: {
    backgroundColor: colors.successSoft,
  },
  generationTextBlock: {
    flex: 1,
    marginLeft: spacing[2],
  },
  generationTitle: {
    color: colors.accent,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
    fontWeight: typography.weight.semibold,
  },
  generationTitleError: {
    color: colors.danger,
  },
  generationTitleComplete: {
    color: colors.success,
  },
  generationSubtitle: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.xs,
    lineHeight: Math.round(typography.size.xs * typography.lineHeight.snug),
    marginTop: spacing[1],
  },
  list: {
    flex: 1,
  },
  listContent: {
    paddingHorizontal: spacing[5],
    paddingBottom: spacing[9],
  },
  card: {
    flexDirection: 'row',
    marginBottom: spacing[3],
    overflow: 'hidden',
    ...shadows.sm,
  },
  cardContent: {
    alignItems: 'center',
    flex: 1,
    flexDirection: 'row',
    minHeight: 78,
    paddingHorizontal: spacing[5],
    paddingVertical: spacing[4],
  },
  cardPressed: {
    backgroundColor: colors.accentSoft,
  },
  cardText: {
    flex: 1,
    marginRight: spacing[4],
  },
  lessonTitle: {
    color: colors.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.lg,
    fontWeight: typography.weight.semibold,
    lineHeight: Math.round(typography.size.lg * typography.lineHeight.snug),
    marginBottom: spacing[2],
  },
  badgeRow: {
    alignSelf: 'flex-start',
    flexDirection: 'row',
    flexWrap: 'wrap',
  },
  cardAction: {
    alignItems: 'center',
    borderLeftColor: colors.borderSubtle,
    borderLeftWidth: 1,
    justifyContent: 'center',
    paddingHorizontal: spacing[2],
  },
  archivedSection: {
    marginTop: spacing[5],
  },
  archivedHeader: {
    alignItems: 'center',
    borderRadius: 999,
    flexDirection: 'row',
    marginBottom: spacing[3],
    minHeight: 40,
    paddingHorizontal: spacing[3],
  },
  archivedHeaderPressed: {
    backgroundColor: colors.accentSoft,
  },
  archivedHeaderText: {
    color: colors.textMuted,
    flex: 1,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
    fontWeight: typography.weight.semibold,
    marginLeft: spacing[2],
  },
  archivedCard: {
    alignItems: 'center',
    flexDirection: 'row',
    marginBottom: spacing[2],
  },
  archivedTitle: {
    color: colors.textMuted,
    flex: 1,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
    lineHeight: Math.round(typography.size.sm * typography.lineHeight.snug),
  },
  archivedActions: {
    alignItems: 'center',
    flexDirection: 'row',
    marginLeft: spacing[3],
  },
});
