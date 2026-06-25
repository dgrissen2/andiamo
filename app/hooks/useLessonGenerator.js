/**
 * Background polling hook for lesson generation.
 *
 * Survives screen transitions (lives in App.js).
 * Persists active job ID in AsyncStorage so polling resumes after app restart.
 */

import { useState, useEffect, useCallback, useRef } from 'react';
import AsyncStorage from '@react-native-async-storage/async-storage';
import * as Notifications from 'expo-notifications';
import { checkJobStatus } from '../services/lessonGenerator';
import { downloadAudio } from '../services/lessonStorage';
import {
  logWarning,
  trackLessonGenerationCompleted,
  trackLessonGenerationFailed,
} from '../services/analytics';

const ACTIVE_JOB_KEY = 'active_generation_job';
const NEW_LESSON_IDS_KEY = 'new_lesson_ids';
const POLL_INTERVAL_MS = 3000;
const MAX_POLL_ATTEMPTS = 200; // ~10 minutes at 3s intervals
const LESSON_GENERATION_ERROR = 'Lesson generation failed. Please try again.';

export default function useLessonGenerator({ onComplete }) {
  const [activeJob, setActiveJob] = useState(null); // {jobId, topic, kind, status, progressMessage}
  const [error, setError] = useState(null);
  const activeJobRef = useRef(null);
  const pollRef = useRef(null);
  const mountedRef = useRef(true);

  // Restore active job on mount
  useEffect(() => {
    mountedRef.current = true;
    restoreActiveJob();
    return () => {
      mountedRef.current = false;
      if (pollRef.current) clearInterval(pollRef.current);
    };
  }, []);

  async function restoreActiveJob() {
    try {
      const raw = await AsyncStorage.getItem(ACTIVE_JOB_KEY);
      if (!raw) return;
      const job = JSON.parse(raw);
      if (job.status === 'complete' || job.status === 'error') return;
      const restoredJob = { kind: 'generate', ...job };
      activeJobRef.current = restoredJob;
      setActiveJob(restoredJob);
      startPolling(restoredJob.jobId, restoredJob.kind);
    } catch {
      // ignore restore errors
    }
  }

  const startGeneration = useCallback(async (jobId, topic, kind = 'generate') => {
    const job = { jobId, topic, kind, status: 'pending', progressMessage: 'Job queued...' };
    activeJobRef.current = job;
    setActiveJob(job);
    setError(null);
    await AsyncStorage.setItem(ACTIVE_JOB_KEY, JSON.stringify(job));
    startPolling(jobId, kind);
  }, []);

  function startPolling(jobId, kind = 'generate') {
    if (pollRef.current) clearInterval(pollRef.current);
    let attempts = 0;

    pollRef.current = setInterval(async () => {
      if (!mountedRef.current) return;
      attempts++;

      if (attempts > MAX_POLL_ATTEMPTS) {
        clearInterval(pollRef.current);
        pollRef.current = null;
        const timedOutJob = activeJobRef.current
          ? { ...activeJobRef.current, status: 'error' }
          : null;
        setError('Generation timed out. Please try again.');
        activeJobRef.current = timedOutJob;
        setActiveJob(timedOutJob);
        await AsyncStorage.removeItem(ACTIVE_JOB_KEY);
        return;
      }

      try {
        const result = await checkJobStatus(jobId, kind);

        if (!mountedRef.current) return;

        const previousJob = activeJobRef.current;
        const updatedJob = {
          jobId,
          topic: result.topic || previousJob?.topic || '',
          kind: previousJob?.kind || kind,
          status: result.status,
          progressMessage: result.progress_message || '',
          lessonId: result.lesson_id,
          error: result.error,
        };

        activeJobRef.current = updatedJob;
        setActiveJob(updatedJob);
        await AsyncStorage.setItem(ACTIVE_JOB_KEY, JSON.stringify(updatedJob));

        if (result.status === 'complete') {
          clearInterval(pollRef.current);
          pollRef.current = null;

          // Mark as new lesson
          if (result.lesson_id) {
            await addNewLessonId(result.lesson_id);
            // Auto-download audio
            try {
              await downloadAudio(result.lesson_id);
            } catch {
              logWarning('Auto-download failed for lesson ' + result.lesson_id);
            }
          }

          // Push notification
          await Notifications.scheduleNotificationAsync({
            content: {
              title: 'Lesson Ready!',
              body: 'Your new Italian lesson is ready to play.',
            },
            trigger: null,
          });

          await AsyncStorage.removeItem(ACTIVE_JOB_KEY);
          trackLessonGenerationCompleted(updatedJob.topic, result.lesson_id);
          if (onComplete) onComplete();
        }

        if (result.status === 'error') {
          clearInterval(pollRef.current);
          pollRef.current = null;
          setError(LESSON_GENERATION_ERROR);
          await AsyncStorage.removeItem(ACTIVE_JOB_KEY);
          trackLessonGenerationFailed(updatedJob.topic, result.error || 'Unknown');
        }
      } catch (err) {
        // Network error during poll - keep polling, don't fail
        logWarning('Poll error: ' + err.message);
      }
    }, POLL_INTERVAL_MS);
  }

  const clearJob = useCallback(async () => {
    if (pollRef.current) {
      clearInterval(pollRef.current);
      pollRef.current = null;
    }
    activeJobRef.current = null;
    setActiveJob(null);
    setError(null);
    await AsyncStorage.removeItem(ACTIVE_JOB_KEY);
  }, []);

  return {
    activeJob,
    error,
    startGeneration,
    clearJob,
    isGenerating: activeJob && activeJob.status !== 'complete' && activeJob.status !== 'error',
  };
}

// Track which lessons are "new" (generated this session)
async function addNewLessonId(lessonId) {
  try {
    const raw = await AsyncStorage.getItem(NEW_LESSON_IDS_KEY);
    const ids = raw ? JSON.parse(raw) : [];
    if (!ids.includes(lessonId)) {
      ids.push(lessonId);
      await AsyncStorage.setItem(NEW_LESSON_IDS_KEY, JSON.stringify(ids));
    }
  } catch {
    // ignore
  }
}

export async function getNewLessonIds() {
  try {
    const raw = await AsyncStorage.getItem(NEW_LESSON_IDS_KEY);
    return raw ? JSON.parse(raw) : [];
  } catch {
    return [];
  }
}

export async function markLessonSeen(lessonId) {
  try {
    const raw = await AsyncStorage.getItem(NEW_LESSON_IDS_KEY);
    const ids = raw ? JSON.parse(raw) : [];
    const filtered = ids.filter((id) => id !== lessonId);
    await AsyncStorage.setItem(NEW_LESSON_IDS_KEY, JSON.stringify(filtered));
  } catch {
    // ignore
  }
}
