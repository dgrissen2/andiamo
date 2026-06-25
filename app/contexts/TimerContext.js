import React, { createContext, useContext, useReducer, useRef, useEffect, useCallback } from 'react';
import { AppState } from 'react-native';
import {
  PHASES,
  totalSecondsForPhase,
  getNextPhase,
  calculateRemainingFromTarget,
} from '../services/timerEngine';
import { saveSession } from '../services/sessionStorage';
import { loadSettings } from '../services/settingsStorage';
import { playAlarm, startTicking, stopTicking } from '../services/soundManager';
import { scheduleTimerNotification, cancelTimerNotification, fireTransitionNotification } from '../services/notificationService';
import { trackTimerSessionCompleted } from '../services/analytics';

const TimerContext = createContext(null);

const DEFAULT_SETTINGS = {
  focusDurationMinutes: 25,
  shortBreakDurationMinutes: 5,
  longBreakDurationMinutes: 15,
  sessionsUntilLongBreak: 4,
  autoAdvanceEnabled: true,
  tickingSoundEnabled: false,
  alarmSoundEnabled: true,
  tickingSound: 'mechanical',
  alarmSound: 'bell',
};

const initialState = {
  phase: PHASES.FOCUS,
  status: 'idle', // idle | running | paused
  remainingSeconds: 25 * 60,
  targetEndTime: null,
  currentRound: 1,
  completedSessionsToday: 0,
  currentTaskName: '',
  settings: DEFAULT_SETTINGS,
};

function timerReducer(state, action) {
  switch (action.type) {
    case 'START': {
      const targetEndTime = Date.now() + state.remainingSeconds * 1000;
      return { ...state, status: 'running', targetEndTime };
    }
    case 'PAUSE': {
      return {
        ...state,
        status: 'paused',
        remainingSeconds: action.remaining,
        targetEndTime: null,
      };
    }
    case 'RESUME': {
      const targetEndTime = Date.now() + state.remainingSeconds * 1000;
      return { ...state, status: 'running', targetEndTime };
    }
    case 'TICK': {
      return { ...state, remainingSeconds: action.remaining };
    }
    case 'COMPLETE_PHASE': {
      const wasInFocus = state.phase === PHASES.FOCUS;
      const next = getNextPhase(
        state.phase,
        state.currentRound,
        state.settings.sessionsUntilLongBreak
      );
      const totalSecs = totalSecondsForPhase(next.phase, state.settings);
      return {
        ...state,
        phase: next.phase,
        currentRound: next.round,
        remainingSeconds: totalSecs,
        status: 'idle',
        targetEndTime: null,
        completedSessionsToday: wasInFocus
          ? state.completedSessionsToday + 1
          : state.completedSessionsToday,
      };
    }
    case 'RESET': {
      const totalSecs = totalSecondsForPhase(PHASES.FOCUS, state.settings);
      return {
        ...state,
        phase: PHASES.FOCUS,
        status: 'idle',
        remainingSeconds: totalSecs,
        targetEndTime: null,
        currentRound: 1,
      };
    }
    case 'SET_TASK': {
      return { ...state, currentTaskName: action.taskName };
    }
    case 'RESET_DAILY_COUNT': {
      return { ...state, completedSessionsToday: 0 };
    }
    case 'LOAD_SETTINGS': {
      const settings = { ...state.settings, ...action.settings };
      const totalSecs = state.status === 'idle'
        ? totalSecondsForPhase(state.phase, settings)
        : state.remainingSeconds;
      return { ...state, settings, remainingSeconds: totalSecs };
    }
    default:
      return state;
  }
}

export function TimerProvider({ children }) {
  const [state, dispatch] = useReducer(timerReducer, initialState);
  const timerRef = useRef(null);
  const sessionStartRef = useRef(null);
  const autoAdvancePendingRef = useRef(false);
  const lastDateRef = useRef(new Date().toDateString());
  const stateRef = useRef(state);
  stateRef.current = state;

  // Load settings on mount
  useEffect(() => {
    loadSettings().then((saved) => {
      if (saved) dispatch({ type: 'LOAD_SETTINGS', settings: saved });
    });
  }, []);

  // Handle app state changes (background/foreground)
  useEffect(() => {
    const sub = AppState.addEventListener('change', (nextAppState) => {
      if (nextAppState !== 'active') return;

      // Reset daily counter if date rolled over
      const today = new Date().toDateString();
      if (today !== lastDateRef.current) {
        lastDateRef.current = today;
        dispatch({ type: 'RESET_DAILY_COUNT' });
      }

      const s = stateRef.current;
      if (s.status === 'running' && s.targetEndTime) {
        const remaining = calculateRemainingFromTarget(s.targetEndTime);
        if (remaining <= 0) {
          completeCurrentPhase(true);
        } else {
          dispatch({ type: 'TICK', remaining });
        }
      }
    });
    return () => sub.remove();
  }, []);

  // Tick interval
  useEffect(() => {
    if (state.status === 'running') {
      timerRef.current = setInterval(() => {
        const s = stateRef.current;
        if (!s.targetEndTime) return;
        const remaining = calculateRemainingFromTarget(s.targetEndTime);
        if (remaining <= 0) {
          completeCurrentPhase(true);
        } else {
          dispatch({ type: 'TICK', remaining });
        }
      }, 1000);
    } else {
      clearInterval(timerRef.current);
    }
    return () => clearInterval(timerRef.current);
  }, [state.status]);

  const completeCurrentPhase = useCallback(async (wasCompleted) => {
    clearInterval(timerRef.current);
    const s = stateRef.current;
    stopTicking();
    cancelTimerNotification();

    if (wasCompleted && s.phase === PHASES.FOCUS && sessionStartRef.current) {
      const durationSeconds = totalSecondsForPhase(s.phase, s.settings);
      await saveSession({
        startTime: sessionStartRef.current,
        endTime: Date.now(),
        durationSeconds,
        phase: s.phase,
        completed: true,
        taskName: s.currentTaskName || 'Untitled',
      });
      trackTimerSessionCompleted(durationSeconds, s.currentTaskName || 'Untitled');
    }

    if (wasCompleted && s.settings.alarmSoundEnabled) {
      playAlarm();
    }
    if (wasCompleted) {
      fireTransitionNotification(s.phase);
    }

    dispatch({ type: 'COMPLETE_PHASE' });
    sessionStartRef.current = null;

    // Flag auto-advance so the useEffect can start next phase after state commits
    if (wasCompleted && s.settings.autoAdvanceEnabled) {
      autoAdvancePendingRef.current = true;
    }
  }, []);

  // Auto-advance: start next phase after COMPLETE_PHASE commits to state
  useEffect(() => {
    if (state.status === 'idle' && autoAdvancePendingRef.current) {
      autoAdvancePendingRef.current = false;
      sessionStartRef.current = Date.now();
      dispatch({ type: 'START' });
      if (state.settings.tickingSoundEnabled && state.phase === PHASES.FOCUS) {
        startTicking();
      }
      // Schedule notification with fresh state after START dispatch
      setTimeout(() => scheduleTimerNotification(stateRef.current), 50);
    }
  }, [state.status]);

  const start = useCallback(() => {
    const s = stateRef.current;
    if (s.status === 'running') return;
    if (s.status === 'idle') {
      sessionStartRef.current = Date.now();
    }
    dispatch({ type: 'START' });
    if (s.settings.tickingSoundEnabled && s.phase === PHASES.FOCUS) startTicking();
    // Schedule notification after dispatch updates targetEndTime
    setTimeout(() => scheduleTimerNotification(stateRef.current), 50);
  }, []);

  const pause = useCallback(() => {
    const s = stateRef.current;
    if (s.status !== 'running') return;
    const remaining = calculateRemainingFromTarget(s.targetEndTime);
    dispatch({ type: 'PAUSE', remaining });
    stopTicking();
    cancelTimerNotification();
  }, []);

  const resume = useCallback(() => {
    const s = stateRef.current;
    if (s.status !== 'paused') return;
    dispatch({ type: 'RESUME' });
    if (s.settings.tickingSoundEnabled && s.phase === PHASES.FOCUS) startTicking();
    setTimeout(() => scheduleTimerNotification(stateRef.current), 50);
  }, []);

  const togglePlayPause = useCallback(() => {
    const s = stateRef.current;
    if (s.status === 'idle') start();
    else if (s.status === 'running') pause();
    else if (s.status === 'paused') resume();
  }, [start, pause, resume]);

  const skip = useCallback(() => {
    stopTicking();
    cancelTimerNotification();
    completeCurrentPhase(false);
  }, [completeCurrentPhase]);

  const reset = useCallback(() => {
    clearInterval(timerRef.current);
    stopTicking();
    cancelTimerNotification();
    sessionStartRef.current = null;
    dispatch({ type: 'RESET' });
  }, []);

  const setTask = useCallback((taskName) => {
    dispatch({ type: 'SET_TASK', taskName });
  }, []);

  const updateSettings = useCallback((settings) => {
    dispatch({ type: 'LOAD_SETTINGS', settings });
  }, []);

  const value = {
    state,
    start,
    pause,
    resume,
    togglePlayPause,
    skip,
    reset,
    setTask,
    updateSettings,
  };

  return <TimerContext.Provider value={value}>{children}</TimerContext.Provider>;
}

export function useTimer() {
  const ctx = useContext(TimerContext);
  if (!ctx) throw new Error('useTimer must be inside TimerProvider');
  return ctx;
}
