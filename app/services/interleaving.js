/**
 * Interleaving signals (§16.5, E.6).
 *
 * Computes cluster-maturity signals from production attempts to inform
 * sessionPriority and sessionBuilder decisions. A cluster is "mature"
 * once its words show consistent recall — interleave maturer clusters
 * with newer/weaker clusters to balance load.
 *
 * Signals:
 *   - cluster.consecutive_correct — min across cluster's words
 *   - cluster.last_attempt_at — max ts across cluster's words
 *   - cluster.size — word count
 *   - cluster.maturity — 0..1 derived
 */

export function computeClusterMaturity(cluster, attemptsLog = []) {
  if (!cluster || !cluster.target_words || cluster.target_words.length === 0) {
    return { consecutive_correct: 0, last_attempt_at: null, size: 0, maturity: 0 };
  }
  const wordSet = new Set(cluster.target_words);
  const perWord = new Map();

  // Sort by ts so streak logic reflects real attempt order, not append/replay order.
  const sorted = [...attemptsLog].sort((a, b) => {
    const aTs = a?.ts || '';
    const bTs = b?.ts || '';
    return aTs < bTs ? -1 : aTs > bTs ? 1 : 0;
  });

  for (const a of sorted) {
    if (a.event !== 'record') continue;
    if (!wordSet.has(a.key)) continue;
    const entry = perWord.get(a.key) || { consecutive: 0, lastTs: null };
    if (a.grade === 'again') {
      entry.consecutive = 0;
    } else {
      entry.consecutive += 1;
    }
    if (!entry.lastTs || (a.ts && a.ts > entry.lastTs)) {
      entry.lastTs = a.ts || entry.lastTs;
    }
    perWord.set(a.key, entry);
  }

  // Words with zero attempts count as 0 consecutive (cluster not yet practiced).
  const allConsecutive = cluster.target_words.map(
    (k) => perWord.get(k)?.consecutive ?? 0
  );
  const minConsecutive = Math.min(...allConsecutive);
  const lastTimestamps = [...perWord.values()]
    .map((v) => v.lastTs)
    .filter(Boolean)
    .sort();
  const lastAttemptAt = lastTimestamps[lastTimestamps.length - 1] || null;
  const coverage = perWord.size / cluster.target_words.length;
  const maturity = Math.min(1, (minConsecutive / 3) * coverage);

  return {
    consecutive_correct: minConsecutive,
    last_attempt_at: lastAttemptAt,
    size: cluster.target_words.length,
    maturity,
  };
}

export function pickInterleavedOrder(clusters, attemptsLog = []) {
  // Alternate mature and immature clusters where possible.
  const enriched = clusters.map((c) => ({
    cluster: c,
    ...computeClusterMaturity(c, attemptsLog),
  }));
  const mature = enriched.filter((e) => e.maturity >= 0.6);
  const immature = enriched.filter((e) => e.maturity < 0.6);
  const out = [];
  let i = 0;
  while (i < mature.length || i < immature.length) {
    if (i < immature.length) out.push(immature[i].cluster);
    if (i < mature.length) out.push(mature[i].cluster);
    i++;
  }
  return out;
}
