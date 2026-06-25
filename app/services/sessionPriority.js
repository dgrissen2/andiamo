/**
 * Session priority scoring (§6.3, E.4).
 *
 * Computes a priority score per due word from 8 signals, lower is higher
 * priority. Pure functions — no side effects.
 *
 * Signals (per spec §6.3):
 *   1. overdue_days — how far past next_review_at
 *   2. weakness — 1 - production_srs.consecutive_correct / 3
 *   3. recency — penalty if seen in last N minutes (avoid back-to-back)
 *   4. cluster_priority — bonus if word's cluster is overdue
 *   5. novelty — bonus if word never produced (status=missing)
 *   6. fatigue_match — easier words first when fatigueLevel > threshold
 *   7. session_load — avoid too many words from one cluster
 *   8. ripcord_recency — penalize if user ripcorded this word recently
 */

const NOW_MS = () => Date.now();

const WEIGHT = {
  overdue: 1.0,
  weakness: 0.6,
  recency: 0.4,
  cluster: 0.3,
  novelty: 0.5,
  fatigue: 0.4,
  load: 0.3,
  ripcord: 0.7,
};

export function scoreWord(word, context = {}) {
  if (!word) return Infinity;
  const now = context.nowMs || NOW_MS();
  const fatigueLevel = context.fatigueLevel || 0;
  const sessionClusterCount = context.clusterCounts?.[word.cluster_id] || 0;
  const recentRipcord = context.ripcordedKeys?.has?.(word.key) || false;
  const recentlySeen = context.recentlySeenKeys?.has?.(word.key) || false;
  const clusterOverdue = context.overdueClusterIds?.has?.(word.cluster_id) || false;

  const overdueScore = _overdueScore(word, now);
  const weaknessScore = _weaknessScore(word);
  const recencyScore = recentlySeen ? 1.0 : 0.0;
  const clusterScore = clusterOverdue ? -1.0 : 0.0;
  const noveltyScore = (word.production_status || 'missing') === 'missing' ? -0.5 : 0.0;
  const fatigueScore = _fatigueMatchScore(word, fatigueLevel);
  const loadScore = sessionClusterCount > 0 ? 0.4 * sessionClusterCount : 0.0;
  const ripcordScore = recentRipcord ? 1.0 : 0.0;

  return (
    overdueScore * WEIGHT.overdue +
    weaknessScore * WEIGHT.weakness +
    recencyScore * WEIGHT.recency +
    clusterScore * WEIGHT.cluster +
    noveltyScore * WEIGHT.novelty +
    fatigueScore * WEIGHT.fatigue +
    loadScore * WEIGHT.load +
    ripcordScore * WEIGHT.ripcord
  );
}

function _overdueScore(word, nowMs) {
  const dueAt = word.next_due_at ? Date.parse(word.next_due_at) : null;
  if (!dueAt) return 0.0;
  const overdueDays = (nowMs - dueAt) / (1000 * 60 * 60 * 24);
  if (overdueDays <= 0) return 1.0; // not yet due
  // Lower score for more overdue (higher priority).
  return Math.max(-2.0, -Math.log1p(overdueDays));
}

function _weaknessScore(word) {
  const cc = word.production_srs?.consecutive_correct;
  if (cc === undefined || cc === null) return 0.0;
  // weak (cc=0) → 0.0; strong (cc=3+) → 1.0 (deprioritize)
  return Math.min(1.0, cc / 3);
}

function _fatigueMatchScore(word, fatigueLevel) {
  if (fatigueLevel < 0.5) return 0.0;
  // Under fatigue: deprioritize hard cards (high weakness penalty -> negative score = priority)
  const weak = _weaknessScore(word) === 0.0;
  return weak ? 0.5 : 0.0; // push weak cards back when fatigued
}

export function rankWords(words, context = {}) {
  return words
    .map((w) => ({ word: w, score: scoreWord(w, context) }))
    .sort((a, b) => a.score - b.score)
    .map((x) => x.word);
}

export const _internals = { _overdueScore, _weaknessScore, _fatigueMatchScore };
