import { readServerJson, serverFetch } from './serverApi';

const B1_PRIORITY_ALIASES = {
  A2: 'B1_CORE',
  CORE: 'B1_CORE',
  B1CORE: 'B1_CORE',
  B1_CORE: 'B1_CORE',
  PLUS: 'B1_PLUS',
  B1PLUS: 'B1_PLUS',
  B1_PLUS: 'B1_PLUS',
  NA: 'B1_NA',
  N_A: 'B1_NA',
  B1NA: 'B1_NA',
  B1_NA: 'B1_NA',
};

function cleanText(value) {
  return typeof value === 'string' ? value.trim().replace(/\s+/g, ' ') : '';
}

function collectionTextFromAnalysis(analysis, originalText) {
  return cleanText(analysis?.collection_text) || cleanText(originalText);
}

function normalizeB1Priority(priority) {
  const label = String(priority || '').trim().toUpperCase().replace(/[\s-]+/g, '_');
  return B1_PRIORITY_ALIASES[label] || null;
}

export async function analyzeWord(text) {
  const resp = await serverFetch('/analyze', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text }),
  });
  return readServerJson(resp);
}

export async function saveWord(analysis, originalText) {
  const resp = await serverFetch('/save', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      ...analysis,
      original_text: collectionTextFromAnalysis(analysis, originalText),
    }),
  });
  return readServerJson(resp, { fallbackError: 'Save failed' });
}

// Current B1 priority as classified by /analyze, so the lookup view can highlight it
// before the word is saved.
export function priorityFromAnalysis(analysis) {
  return normalizeB1Priority(analysis?.b1_metadata?.priority)
    || normalizeB1Priority(analysis?.priority)
    || null;
}

// Derive the canonical key + current B1 priority from a /save response so the UI can
// offer CORE/PLUS/NA overrides. Marking requires a saved word, hence keyed off /save.
export function priorityFromSaveResult(saveResult, analysis) {
  const srs = saveResult?.srs || {};
  return {
    canonicalKey: srs.canonical_key || null,
    priority: normalizeB1Priority(srs.b1_metadata?.priority)
      || normalizeB1Priority(srs.priority)
      || priorityFromAnalysis(analysis),
  };
}

export function reviewFlagMessageFromSaveResult(saveResult) {
  const lookupCount = Number(saveResult?.srs?.lookup_count || 0);
  if (lookupCount > 1) {
    return `Looked up ${lookupCount}x — flagged for review`;
  }
  return '';
}

// Apply a manual B1 priority override (B1_CORE / B1_PLUS / B1_NA) to a saved word.
// The word must already exist in the SRS store, so this is only available after save.
export async function markB1Priority(canonicalKey, priority) {
  const resp = await serverFetch('/srs/b1/mark', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ canonical_key: canonicalKey, priority }),
  });
  return readServerJson(resp, { fallbackError: 'Could not update B1 category' });
}
