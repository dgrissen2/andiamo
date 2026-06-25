import { useState, useEffect, useCallback } from 'react';
import { Alert } from 'react-native';
import bundledLessonsData from '../assets/lessons/lessons.json';
import {
  getMergedLessons,
  getDownloadedIds,
  downloadAudio,
  archiveLesson,
  unarchiveLesson,
  permanentlyDeleteLesson,
  cleanupPartialDownloads,
} from '../services/lessonStorage';
import { getNewLessonIds, markLessonSeen } from './useLessonGenerator';
import { trackLessonDownloaded, trackLessonArchived } from '../services/analytics';

export default function useLessons() {
  const [activeLessons, setActiveLessons] = useState([]);
  const [archivedLessons, setArchivedLessons] = useState([]);
  const [downloadedIds, setDownloadedIds] = useState(new Set());
  const [isLoading, setIsLoading] = useState(true);

  const refresh = useCallback(async () => {
    const { active, archived } = await getMergedLessons(bundledLessonsData);
    const newIds = await getNewLessonIds();
    const newIdSet = new Set(newIds);

    const taggedActive = active.map((l) => ({
      ...l,
      isNew: newIdSet.has(l.id),
    }));

    setActiveLessons(taggedActive);
    setArchivedLessons(archived);
    const ids = await getDownloadedIds([...active, ...archived]);
    setDownloadedIds(ids);
  }, []);

  useEffect(() => {
    async function init() {
      // Show bundled immediately (offline-first)
      const bundled = bundledLessonsData.map((l) => ({ ...l, source: 'bundled' }));
      setActiveLessons(bundled);
      setDownloadedIds(new Set(bundled.map((l) => l.id)));
      setIsLoading(false);

      // Clean up any partial downloads from previous session
      await cleanupPartialDownloads();

      // Then fetch remote in background
      await refresh();
    }
    init();
  }, [refresh]);

  const handleDownload = useCallback(
    async (lesson) => {
      try {
        await downloadAudio(lesson);
        setDownloadedIds((prev) => new Set([...prev, lesson.id]));
        trackLessonDownloaded(lesson.id);
      } catch (err) {
        Alert.alert('Download Failed', err.message);
      }
    },
    []
  );

  const handleArchive = useCallback(
    async (lesson) => {
      await archiveLesson(lesson.id, lesson.source);
      trackLessonArchived(lesson.id);
      await refresh();
    },
    [refresh]
  );

  const handleUnarchive = useCallback(
    async (lesson) => {
      await unarchiveLesson(lesson.id);
      await refresh();
    },
    [refresh]
  );

  const handleDelete = useCallback(
    async (lesson) => {
      await permanentlyDeleteLesson(lesson.id);
      await refresh();
    },
    [refresh]
  );

  const handleMarkSeen = useCallback(
    async (lessonId) => {
      await markLessonSeen(lessonId);
      await refresh();
    },
    [refresh]
  );

  return {
    activeLessons,
    archivedLessons,
    downloadedIds,
    isLoading,
    refresh,
    handleDownload,
    handleArchive,
    handleUnarchive,
    handleDelete,
    handleMarkSeen,
  };
}
