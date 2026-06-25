/**
 * Session composer (§6.5, E.4).
 *
 * Combines sessionPriority ranking + sessionClusters grouping into an
 * ordered session list. Output is an array of session items:
 *   { type: 'word' | 'cluster_intro' | 'scenario' | 'rescue', payload }
 */

import { rankWords } from './sessionPriority';
import { buildClustersFromGroups, groupByCategory, isNewClusterByWords } from './sessionClusters';
import { pickInterleavedOrder } from './interleaving';

const DEFAULT_TARGET_LENGTH = 20;

export function buildSession(dueWords, options = {}) {
  const {
    targetLength = DEFAULT_TARGET_LENGTH,
    fatigueLevel = 0,
    nowMs,
    attemptsLog = [],
    userId,
    readingBoostGateAvailable = false,
    scenarioProductionEnabled = true,
    recentlySeenKeys,
    overdueClusterIds,
    ripcordedKeys,
  } = options;

  if (!dueWords || dueWords.length === 0) return [];

  const ranked = rankWords(dueWords, {
    fatigueLevel,
    nowMs,
    recentlySeenKeys,
    overdueClusterIds,
    ripcordedKeys,
  });

  const groups = groupByCategory(ranked);
  const clusters = pickInterleavedOrder(buildClustersFromGroups(groups), attemptsLog);

  const items = [];
  const usedKeys = new Set();

  // Phase 1: cluster intros for review clusters (or new clusters if F gate available).
  for (const cluster of clusters) {
    const isNew =
      !isReviewClusterFromDueState(cluster) &&
      isNewClusterByWords(cluster.target_words, attemptsLog, userId);
    if (isNew && !readingBoostGateAvailable) {
      continue; // new clusters require Reading Boost (Milestone F) before scenario.
    }
    items.push({ type: 'cluster_intro', payload: cluster });
    for (const w of cluster.words) {
      items.push({ type: 'word', payload: w });
      usedKeys.add(w.key);
    }
    if (scenarioProductionEnabled && (!isNew || readingBoostGateAvailable)) {
      items.push({ type: 'scenario', payload: { ...cluster, is_new_cluster: isNew } });
    }
    if (items.length >= targetLength * 2) break;
  }

  // Phase 2: anchor-only words (singletons not in any cluster).
  for (const w of ranked) {
    if (usedKeys.has(w.key)) continue;
    items.push({ type: 'word', payload: w });
    if (items.length >= targetLength * 2) break;
  }

  return items.slice(0, targetLength * 2);
}

export function isReviewClusterFromDueState(cluster) {
  const words = cluster?.words || [];
  return words.some((w) => {
    const status = w?.production_status;
    const reviewCount = w?.production_srs?.review_count || 0;
    return reviewCount > 0 || (status && status !== 'new' && status !== 'missing');
  });
}

export { isNewClusterByWords };
