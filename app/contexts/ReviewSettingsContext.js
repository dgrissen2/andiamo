import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import { Alert } from 'react-native';
import AsyncStorage from '@react-native-async-storage/async-storage';
import { getSrsStats } from '../services/reviewService';
import {
  DEFAULT_ACTIVE_B1_PRIORITIES,
  loadActiveB1Priorities,
  saveActiveB1Priorities,
} from '../services/reviewFilters';
import {
  DEFAULT_REVIEW_TENSES,
  REVIEW_TENSES,
} from '../utils/tenseOptions';

export const DEFAULT_TENSES = DEFAULT_REVIEW_TENSES;
export const ALL_TENSES = REVIEW_TENSES;
export const TENSE_STORAGE_KEY = '@review_tenses';
export const FORCE_NEW_TAGS_KEY = '@force_new_tags';
// Global "include tags" for lesson vocab selection: untagged words plus words
// carrying an active include-tag. Distinct from FORCE_NEW_TAGS_KEY (review queue).
export const INCLUDE_TAGS_KEY = '@include_tags';
export const REVIEW_BATCH_SIZE_STORAGE_KEY = '@review_batch_size';
export const DEFAULT_REVIEW_BATCH_SIZE = 20;
export const MIN_REVIEW_BATCH_SIZE = 10;
export const MAX_REVIEW_BATCH_SIZE = 60;
export const REVIEW_BATCH_SIZE_STEP = 10;
export const REVIEW_NEW_WORD_RATIO = 0.25;
export const SETTINGS_SAVE_ERROR = 'Could not save that setting. Please try again.';

const ReviewSettingsContext = createContext(null);

export function normalizeReviewBatchSize(value) {
  const parsed = Number(value);
  if (!Number.isFinite(parsed)) return DEFAULT_REVIEW_BATCH_SIZE;
  const rounded = Math.round(parsed / REVIEW_BATCH_SIZE_STEP) * REVIEW_BATCH_SIZE_STEP;
  return Math.min(MAX_REVIEW_BATCH_SIZE, Math.max(MIN_REVIEW_BATCH_SIZE, rounded));
}

export function minNewForBatchSize(batchSize) {
  return Math.ceil(normalizeReviewBatchSize(batchSize) * REVIEW_NEW_WORD_RATIO);
}

export function ReviewSettingsProvider({ children }) {
  const [settingsReady, setSettingsReady] = useState(false);
  const [isSettingsOpen, setIsSettingsOpen] = useState(false);
  const [tenses, setTenses] = useState(DEFAULT_TENSES);
  const [forceNewTags, setForceNewTags] = useState([]);
  const [includeTags, setIncludeTags] = useState([]);
  const [b1Priorities, setB1Priorities] = useState(DEFAULT_ACTIVE_B1_PRIORITIES);
  const [reviewBatchSize, setReviewBatchSize] = useState(DEFAULT_REVIEW_BATCH_SIZE);
  const [stats, setStats] = useState(null);

  const tensesRef = useRef(DEFAULT_TENSES);
  const forceNewTagsRef = useRef([]);
  const includeTagsRef = useRef([]);
  const b1PrioritiesRef = useRef(DEFAULT_ACTIVE_B1_PRIORITIES);
  const reviewBatchSizeRef = useRef(DEFAULT_REVIEW_BATCH_SIZE);
  const queueHandlersRef = useRef(null);

  useEffect(() => {
    let cancelled = false;
    const safeGetItem = async (key, label) => {
      try {
        return await AsyncStorage.getItem(key);
      } catch (e) {
        console.warn(`Failed to load ${label}`, e);
        return null;
      }
    };
    Promise.all([
      safeGetItem(TENSE_STORAGE_KEY, 'review tenses'),
      safeGetItem(FORCE_NEW_TAGS_KEY, 'force-new review tags'),
      safeGetItem(REVIEW_BATCH_SIZE_STORAGE_KEY, 'review batch size'),
      loadActiveB1Priorities(),
      safeGetItem(INCLUDE_TAGS_KEY, 'include tags'),
    ]).then(([tenseVal, tagVal, batchSizeVal, savedB1Priorities, includeTagsVal]) => {
      if (cancelled) return;
      try {
        if (tenseVal) {
          const saved = JSON.parse(tenseVal);
          if (Array.isArray(saved) && saved.every(t => typeof t === 'string')) {
            const knownTenses = saved.filter(t => ALL_TENSES.includes(t));
            if (knownTenses.length > 0) {
              setTenses(knownTenses);
              tensesRef.current = knownTenses;
            }
          }
        }
      } catch (e) {
        console.warn('Failed to load review tenses', e);
      }
      try {
        if (tagVal) {
          const saved = JSON.parse(tagVal);
          if (Array.isArray(saved) && saved.every(tag => typeof tag === 'string')) {
            setForceNewTags(saved);
            forceNewTagsRef.current = saved;
          }
        }
      } catch (e) {
        console.warn('Failed to load force-new review tags', e);
      }
      try {
        if (includeTagsVal) {
          const saved = JSON.parse(includeTagsVal);
          if (Array.isArray(saved) && saved.every(tag => typeof tag === 'string')) {
            setIncludeTags(saved);
            includeTagsRef.current = saved;
          }
        }
      } catch (e) {
        console.warn('Failed to load include tags', e);
      }
      try {
        if (batchSizeVal) {
          const saved = normalizeReviewBatchSize(JSON.parse(batchSizeVal));
          setReviewBatchSize(saved);
          reviewBatchSizeRef.current = saved;
        }
      } catch (e) {
        console.warn('Failed to load review batch size', e);
      }
      setB1Priorities(savedB1Priorities);
      b1PrioritiesRef.current = savedB1Priorities;
    }).catch((e) => {
      console.warn('Failed to load review settings', e);
    }).finally(() => {
      if (!cancelled) setSettingsReady(true);
    });
    return () => {
      cancelled = true;
    };
  }, []);

  const closeSettings = useCallback(() => {
    setIsSettingsOpen(false);
  }, []);

  const refreshStats = useCallback(() => {
    return getSrsStats(b1PrioritiesRef.current).then(setStats).catch((e) => {
      console.warn('Failed to refresh review stats', e);
    });
  }, []);

  const openSettings = useCallback(() => {
    refreshStats();
    setIsSettingsOpen(true);
  }, [refreshStats]);

  const registerReviewQueueHandlers = useCallback((handlers) => {
    queueHandlersRef.current = handlers;
    return () => {
      if (queueHandlersRef.current === handlers) {
        queueHandlersRef.current = null;
      }
    };
  }, []);

  const toggleTense = useCallback(async (tense) => {
    const current = tensesRef.current;
    const next = current.includes(tense)
      ? current.filter(x => x !== tense)
      : [...current, tense];
    if (next.length === 0) {
      Alert.alert(
        'Keep one tense on',
        'At least one verb tense must stay enabled.'
      );
      return;
    }
    try {
      await AsyncStorage.setItem(TENSE_STORAGE_KEY, JSON.stringify(next));
    } catch (e) {
      console.warn('Failed to save review tenses', e);
      Alert.alert('Setting not saved', SETTINGS_SAVE_ERROR);
      return;
    }
    tensesRef.current = next;
    setTenses(next);
    queueHandlersRef.current?.promptReviewQueueRefresh?.('Verb tense settings changed.');
  }, []);

  const toggleTag = useCallback(async (tag) => {
    const current = forceNewTagsRef.current;
    const isEnabling = !current.includes(tag);
    const next = isEnabling
      ? [...current, tag]
      : current.filter((currentTag) => currentTag !== tag);

    try {
      await AsyncStorage.setItem(FORCE_NEW_TAGS_KEY, JSON.stringify(next));
    } catch (e) {
      console.warn('Failed to save force-new review tags', e);
      Alert.alert('Setting not saved', SETTINGS_SAVE_ERROR);
      return;
    }
    setForceNewTags(next);
    forceNewTagsRef.current = next;

    if (!isEnabling) return;

    Alert.alert(
      'Refetch review words?',
      'Save this tag for future sessions, or refetch now to prioritize tagged new words and tagged due words in the current queue. Reviewed words that are not due will stay out, and review counts will not change.',
      [
        { text: 'Save only', style: 'cancel' },
        {
          text: 'Refetch',
          onPress: () => {
            const refetchCurrentQueue = queueHandlersRef.current?.refetchCurrentQueue;
            if (refetchCurrentQueue) {
              refetchCurrentQueue();
            } else {
              closeSettings();
            }
          },
        },
      ],
    );
  }, [closeSettings]);

  const toggleIncludeTag = useCallback(async (tag) => {
    const current = includeTagsRef.current;
    const next = current.includes(tag)
      ? current.filter((currentTag) => currentTag !== tag)
      : [...current, tag];
    try {
      await AsyncStorage.setItem(INCLUDE_TAGS_KEY, JSON.stringify(next));
    } catch (e) {
      console.warn('Failed to save include tags', e);
      Alert.alert('Setting not saved', SETTINGS_SAVE_ERROR);
      return;
    }
    setIncludeTags(next);
    includeTagsRef.current = next;
  }, []);

  const toggleB1Priority = useCallback(async (priority) => {
    const current = b1PrioritiesRef.current;
    const next = current.includes(priority)
      ? current.filter((currentPriority) => currentPriority !== priority)
      : [...current, priority];
    if (next.length === 0) {
      Alert.alert(
        'Keep one B1 band on',
        'At least one B1 priority band must stay enabled.'
      );
      return;
    }
    let saved;
    try {
      saved = await saveActiveB1Priorities(next);
    } catch (e) {
      console.warn('Failed to save B1 priorities', e);
      Alert.alert('Setting not saved', SETTINGS_SAVE_ERROR);
      return;
    }
    b1PrioritiesRef.current = saved;
    setB1Priorities(saved);

    const applyB1PriorityChange = queueHandlersRef.current?.applyB1PriorityChange;
    if (applyB1PriorityChange) {
      applyB1PriorityChange(saved);
    } else {
      closeSettings();
    }
  }, [closeSettings]);

  const changeReviewBatchSize = useCallback(async (value) => {
    const next = normalizeReviewBatchSize(value);
    if (next === reviewBatchSizeRef.current) return;
    try {
      await AsyncStorage.setItem(REVIEW_BATCH_SIZE_STORAGE_KEY, JSON.stringify(next));
    } catch (e) {
      console.warn('Failed to save review batch size', e);
      Alert.alert('Setting not saved', SETTINGS_SAVE_ERROR);
      return;
    }
    reviewBatchSizeRef.current = next;
    setReviewBatchSize(next);

    const refreshAfterSettingsChange = queueHandlersRef.current?.refreshAfterSettingsChange;
    if (refreshAfterSettingsChange) {
      refreshAfterSettingsChange();
    } else {
      closeSettings();
    }
  }, [closeSettings]);

  const refs = useMemo(() => ({
    tensesRef,
    forceNewTagsRef,
    includeTagsRef,
    b1PrioritiesRef,
    reviewBatchSizeRef,
  }), []);

  const value = useMemo(() => ({
    settingsReady,
    isSettingsOpen,
    tenses,
    forceNewTags,
    includeTags,
    b1Priorities,
    reviewBatchSize,
    stats,
    refs,
    openSettings,
    closeSettings,
    refreshStats,
    registerReviewQueueHandlers,
    toggleTense,
    toggleTag,
    toggleIncludeTag,
    toggleB1Priority,
    changeReviewBatchSize,
  }), [
    settingsReady,
    isSettingsOpen,
    tenses,
    forceNewTags,
    includeTags,
    b1Priorities,
    reviewBatchSize,
    stats,
    refs,
    openSettings,
    closeSettings,
    refreshStats,
    registerReviewQueueHandlers,
    toggleTense,
    toggleTag,
    toggleIncludeTag,
    toggleB1Priority,
    changeReviewBatchSize,
  ]);

  return (
    <ReviewSettingsContext.Provider value={value}>
      {children}
    </ReviewSettingsContext.Provider>
  );
}

export function useReviewSettings() {
  const context = useContext(ReviewSettingsContext);
  if (!context) {
    throw new Error('useReviewSettings must be used inside ReviewSettingsProvider');
  }
  return context;
}
