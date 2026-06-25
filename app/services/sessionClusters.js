/**
 * B1-category cluster grouping (§16, E.4).
 *
 * Words carry an optional `b1_category` (e.g. "travel", "food", "civic").
 * Cluster id is sha256-equivalent on the client (stable hash of sorted words +
 * cluster_type) — but we don't compute sha256 in JS land; we use the server
 * response's `cluster_id` when available, and a fallback string otherwise.
 */

export function groupByCategory(words) {
  const buckets = new Map();
  for (const w of words) {
    const cat = w.b1_category || 'uncategorized';
    if (!buckets.has(cat)) buckets.set(cat, []);
    buckets.get(cat).push(w);
  }
  return buckets;
}

export function fallbackClusterId(targetWords, clusterType = 'production') {
  const sorted = [...targetWords].sort();
  return `${clusterType}:${sorted.join(',')}`;
}

export function buildClustersFromGroups(groups, { minSize = 2, maxSize = 3 } = {}) {
  const clusters = [];
  for (const [category, wordList] of groups.entries()) {
    if (wordList.length < minSize) continue;
    // Split larger groups into chunks without leaving a singleton tail.
    for (let i = 0; i < wordList.length;) {
      const remaining = wordList.length - i;
      let chunkSize = Math.min(maxSize, remaining);
      const tailSize = remaining - chunkSize;
      if (tailSize > 0 && tailSize < minSize) {
        chunkSize -= minSize - tailSize;
      }
      if (chunkSize < minSize) {
        if (remaining >= minSize) {
          chunkSize = remaining;
        } else {
          break;
        }
      }
      const chunk = wordList.slice(i, i + chunkSize);
      if (chunk.length < minSize) continue;
      const targetWords = chunk.map((w) => w.key);
      clusters.push({
        category,
        target_words: targetWords,
        cluster_id: fallbackClusterId(targetWords, 'production'),
        words: chunk,
      });
      i += chunkSize;
    }
  }
  return clusters;
}

export function isNewClusterByWords(targetWords, attemptsLog, userId) {
  if (!attemptsLog || attemptsLog.length === 0) return true;
  const wordSet = new Set(targetWords);
  for (const a of attemptsLog) {
    if (a.user_id !== userId) continue;
    if (a.event !== 'record') continue;
    if (wordSet.has(a.key)) return false;
  }
  return true;
}
