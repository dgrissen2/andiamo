/**
 * Unified Daily Review queue (G.2).
 *
 * Merges recognition-due cards and production-due cards into a single
 * interleaved queue. Strategy:
 *   - Take items from each pool round-robin, but bias toward whichever
 *     queue has more pressure (overdue count).
 *   - Within a pool, preserve the order the source endpoint provided
 *     (recognition: by next_review_at; production: by sessionPriority
 *     once sessionBuilder runs).
 *
 * Output shape: [{ source: 'recognition' | 'production', payload }, ...]
 */

export function mergeQueues(recognitionDue = [], productionDue = [], options = {}) {
  const { maxItems = 60, ratio } = options;
  const recPool = [...recognitionDue];
  const prodPool = [...productionDue];

  if (recPool.length === 0) {
    return prodPool.slice(0, maxItems).map((p) => ({ source: 'production', payload: p }));
  }
  if (prodPool.length === 0) {
    return recPool.slice(0, maxItems).map((p) => ({ source: 'recognition', payload: p }));
  }

  // Default ratio: proportional to pool size, with a 1:2 floor either way.
  const recRatio = ratio?.recognition ?? recPool.length;
  const prodRatio = ratio?.production ?? prodPool.length;
  const total = recRatio + prodRatio || 1;
  const recShare = recRatio / total;

  const out = [];
  let recCursor = 0;
  let prodCursor = 0;
  let recDrawn = 0;
  let prodDrawn = 0;

  while (out.length < maxItems && (recCursor < recPool.length || prodCursor < prodPool.length)) {
    const targetRecShare = recShare * (recDrawn + prodDrawn + 1);
    const wantRec = recDrawn < targetRecShare;
    let pickRec = wantRec && recCursor < recPool.length;
    if (!pickRec && prodCursor >= prodPool.length) pickRec = recCursor < recPool.length;
    if (!pickRec && recCursor >= recPool.length) pickRec = false;

    if (pickRec) {
      out.push({ source: 'recognition', payload: recPool[recCursor++] });
      recDrawn += 1;
    } else if (prodCursor < prodPool.length) {
      out.push({ source: 'production', payload: prodPool[prodCursor++] });
      prodDrawn += 1;
    } else {
      break;
    }
  }

  return out;
}

export function unifiedCounts(recognitionDue = [], productionDue = []) {
  return {
    recognition: recognitionDue.length,
    production: productionDue.length,
    total: recognitionDue.length + productionDue.length,
  };
}
