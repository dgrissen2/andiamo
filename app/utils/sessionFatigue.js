const MAX_ATTEMPTS_PER_SESSION = 30;
const FATIGUE_RAMP_START = 20;
const LATENCY_WINDOW = 5;
const LATENCY_FATIGUE_RATIO = 1.5;
const LATENCY_FATIGUE_BOOST = 0.25;
const MIN_LATENCIES_FOR_BOOST = 3;

const STAGE_THRESHOLDS = {
  warm_up: 5,
  core: 20,
  cool_down: 30,
};

export function createSessionState() {
  return {
    attemptCount: 0,
    againCount: 0,
    consecutiveAgain: 0,
    stage: 'warm_up',
    keysAttempted: new Set(),
    lastDrillType: null,
    startedAt: Date.now(),
    latencies: [],
    baselineMs: null,
  };
}

function _isFiniteNumber(value) {
  return typeof value === 'number' && Number.isFinite(value) && !Number.isNaN(value);
}

function _validLatency(value) {
  if (!_isFiniteNumber(value)) return false;
  if (value <= 0) return false;
  return true;
}

export function setBaseline(state, baselineMs) {
  if (!_validLatency(baselineMs)) return state;
  return { ...state, baselineMs };
}

export function recordAttempt(state, { key, grade, drillType, latencyMs } = {}) {
  const next = { ...state, keysAttempted: new Set(state.keysAttempted) };
  next.attemptCount += 1;
  next.keysAttempted.add(key);
  next.lastDrillType = drillType;

  if (grade === 'again') {
    next.againCount += 1;
    next.consecutiveAgain += 1;
  } else {
    next.consecutiveAgain = 0;
  }

  if (_validLatency(latencyMs)) {
    next.latencies = [...state.latencies, latencyMs].slice(-LATENCY_WINDOW);
  } else {
    next.latencies = state.latencies;
  }

  if (next.attemptCount <= STAGE_THRESHOLDS.warm_up) {
    next.stage = 'warm_up';
  } else if (next.attemptCount <= STAGE_THRESHOLDS.core) {
    next.stage = 'core';
  } else {
    next.stage = 'cool_down';
  }

  return next;
}

export function shouldEndSession(state) {
  if (state.attemptCount >= MAX_ATTEMPTS_PER_SESSION) return true;
  if (state.consecutiveAgain >= 3 && state.attemptCount >= 5) return true;
  return false;
}

function _latencyFatigueBoost(state) {
  if (!_validLatency(state.baselineMs)) return 0;
  if (!state.latencies || state.latencies.length < MIN_LATENCIES_FOR_BOOST) {
    return 0;
  }
  const sum = state.latencies.reduce((a, b) => a + b, 0);
  const mean = sum / state.latencies.length;
  if (!_isFiniteNumber(mean) || mean <= 0) return 0;
  if (mean / state.baselineMs >= LATENCY_FATIGUE_RATIO) {
    return LATENCY_FATIGUE_BOOST;
  }
  return 0;
}

/**
 * Returns true if the latency-based fatigue boost is currently firing for
 * this session state. Used by P.1 §22.1 instrumentation to count fatigue
 * trigger events without re-running the boost logic.
 */
export function isFatigueBoostActive(state) {
  return _latencyFatigueBoost(state) > 0;
}

export function getFatigueLevel(state) {
  let base = 0;
  if (state.attemptCount >= FATIGUE_RAMP_START) {
    base = Math.min(
      1,
      (state.attemptCount - FATIGUE_RAMP_START) /
        (MAX_ATTEMPTS_PER_SESSION - FATIGUE_RAMP_START)
    );
  }
  const boost = _latencyFatigueBoost(state);
  return Math.min(1, base + boost);
}

export function selectDrillType(state, availableTypes) {
  if (!availableTypes || availableTypes.length === 0) return null;
  if (availableTypes.length === 1) return availableTypes[0];

  const filtered = availableTypes.filter((t) => t !== state.lastDrillType);
  const pool = filtered.length > 0 ? filtered : availableTypes;

  if (state.stage === 'warm_up') {
    const easy = pool.filter((t) => t === 'anchor_recall' || t === 'cloze');
    if (easy.length > 0) return easy[Math.floor(Math.random() * easy.length)];
  }

  if (state.stage === 'cool_down') {
    const review = pool.filter((t) => t === 'anchor_recall' || t === 'cloze');
    if (review.length > 0) return review[Math.floor(Math.random() * review.length)];
  }

  return pool[Math.floor(Math.random() * pool.length)];
}

export function getSessionStats(state) {
  const elapsed = Date.now() - state.startedAt;
  return {
    attemptCount: state.attemptCount,
    againCount: state.againCount,
    uniqueKeys: state.keysAttempted.size,
    accuracyRate:
      state.attemptCount > 0
        ? (state.attemptCount - state.againCount) / state.attemptCount
        : 0,
    stage: state.stage,
    fatigueLevel: getFatigueLevel(state),
    elapsedMs: elapsed,
    latencyMean:
      state.latencies && state.latencies.length > 0
        ? state.latencies.reduce((a, b) => a + b, 0) / state.latencies.length
        : null,
    baselineMs: state.baselineMs,
  };
}

export {
  MAX_ATTEMPTS_PER_SESSION,
  FATIGUE_RAMP_START,
  STAGE_THRESHOLDS,
  LATENCY_WINDOW,
  LATENCY_FATIGUE_RATIO,
  LATENCY_FATIGUE_BOOST,
  MIN_LATENCIES_FOR_BOOST,
};
