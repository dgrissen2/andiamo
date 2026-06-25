import { getSessionId, freshAttemptId } from '../utils/idempotency';
import * as offlineQueue from './offlineQueue';
import {
  b1PriorityQuery,
  filterWordsByB1Priorities,
  loadActiveB1Priorities,
} from './reviewFilters';
import {
  getServerUserId,
  readServerErrorPayload,
  readServerJson,
  readServerPayload,
  serverErrorFromResponse,
  serverFetch,
} from './serverApi';

async function _headers() {
  return {
    'Content-Type': 'application/json',
    'X-User-Id': await getServerUserId(),
  };
}

async function _getUserId() {
  return getServerUserId();
}

function _appendQuery(url, keyValue) {
  if (!keyValue) return url;
  return `${url}${url.includes('?') ? '&' : '?'}${keyValue}`;
}

export async function getDueWords(limit = 20, b1Priorities = null) {
  const headers = await _headers();
  const priorities = Array.isArray(b1Priorities) ? b1Priorities : await loadActiveB1Priorities();
  let url = `/review/production/due?limit=${limit}`;
  url = _appendQuery(url, b1PriorityQuery(priorities));
  const resp = await serverFetch(url, { headers });
  const data = await readServerJson(resp);
  const due = filterWordsByB1Priorities(data.due || [], priorities);
  const counts = due.reduce(
    (acc, word) => {
      if (word.production_status === 'new') acc.new += 1;
      else if (word.production_status === 'weak') acc.again += 1;
      else acc.review += 1;
      return acc;
    },
    { new: 0, review: 0, again: 0 }
  );
  return { ...data, due, counts };
}

export async function getCard(key, options = {}) {
  const headers = await _headers();
  const activeTenses = Array.isArray(options.activeTenses) ? options.activeTenses : [];
  const query = activeTenses.length
    ? `?active_tenses=${encodeURIComponent(activeTenses.join(','))}`
    : '';
  const resp = await serverFetch(
    `/review/production/card/${encodeURIComponent(key)}${query}`,
    { headers }
  );
  return readServerJson(resp);
}

// Conjugation PRODUCE: one batched call returns frames+verbecc-filled cards for
// the due verbs. READ-ONLY (no SRS write). 402 -> daily budget; 400 -> bad tenses.
export async function getConjugationProduce({ tenses, verbCount = 8, b1Priorities = null } = {}) {
  const headers = await _headers();
  const body = {
    tenses: Array.isArray(tenses) ? tenses : [],
    verb_count: Number.isInteger(verbCount) ? verbCount : 8,
    frame_mode: 'deterministic',
  };
  if (Array.isArray(b1Priorities) && b1Priorities.length) {
    body.b1_priorities = b1Priorities;
  }
  const resp = await serverFetch('/review/production/conjugation', {
    method: 'POST',
    headers,
    body: JSON.stringify(body),
  });
  if (!resp.ok) {
    const e = await serverErrorFromResponse(resp, { includeMessage: true });
    e.code =
      resp.status === 402 ? 'budget' : resp.status === 400 ? 'invalid_tenses' : 'http_error';
    throw e;
  }
  return readServerJson(resp);
}

export function isReadyProductionCard(card) {
  if (!card || card.ready === false) return false;
  if (!(card.anchor_sentence || '').trim()) return false;
  if (!(card.anchor_sentence_en || '').trim()) return false;
  const prompts = card.production_prompts;
  if (!Array.isArray(prompts) || prompts.length === 0) return false;
  return prompts.every((prompt) => {
    if (!prompt || typeof prompt !== 'object') return false;
    const cue = (prompt.prompt_en || prompt.text || '').trim();
    const target = (prompt.target_it || '').trim();
    return Boolean(cue && target);
  });
}

export function pickScenarioPrompt(cluster) {
  const prompts = cluster?.prompts;
  if (!Array.isArray(prompts)) return null;
  return (
    prompts.find((prompt) => {
      if (!prompt || typeof prompt !== 'object') return false;
      const cue = (prompt.prompt_en || prompt.text || prompt.prompt || '').trim();
      const target = (prompt.target_it || '').trim();
      const scenario = (prompt.scenario || cluster?.scenario || '').trim();
      return Boolean(cue && target && scenario);
    }) || null
  );
}

export function isReadyScenarioCluster(resultOrCluster) {
  if (!resultOrCluster) return false;
  const cluster = resultOrCluster.cluster || resultOrCluster;
  return Boolean(pickScenarioPrompt(cluster));
}

function _delay(ms) {
  if (!ms) return Promise.resolve();
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export async function getReadyCard(key, options = {}) {
  const { maxAttempts = 4, delayMs = 1200, activeTenses = [] } = options;
  let lastCard = null;
  for (let attempt = 0; attempt < maxAttempts; attempt += 1) {
    lastCard = await getCard(key, { activeTenses });
    if (isReadyProductionCard(lastCard)) {
      return { ...lastCard, ready: true };
    }
    if (lastCard?.generation_status === 'failed') break;
    if (attempt < maxAttempts - 1) {
      await _delay(delayMs);
    }
  }
  return { ...(lastCard || { key }), ready: false };
}

export async function recordAttempt({
  key,
  promptId,
  grade,
  inputMode,
  attemptNumber,
  latencyMs,
  utteranceMs,
  hadScaffold,
  evaluationSource,
  evaluationId,
  promptType,
}) {
  const sessionId = await getSessionId();
  const attemptId = freshAttemptId();
  const userId = await _getUserId();

  const body = {
    attempt_id: attemptId,
    session_id: sessionId,
    user_id: userId,
    key,
    prompt_id: promptId,
    grade,
    input_mode: inputMode,
    attempt_number: attemptNumber,
    latency_ms: latencyMs || null,
    utterance_ms: utteranceMs || null,
    had_scaffold: hadScaffold || false,
    evaluation_source: evaluationSource || 'local',
    evaluation_id: evaluationId || null,
    prompt_type: promptType || null,
  };

  let resp;
  try {
    const headers = await _headers();
    resp = await serverFetch('/review/production/record', {
      method: 'POST',
      headers,
      body: JSON.stringify(body),
    });
  } catch (e) {
    // Network failure → enqueue for replay
    await offlineQueue.enqueue({
      endpoint: '/review/production/record',
      attempt_id: attemptId,
      ts: new Date().toISOString(),
      ...body,
    });
    return { ok: true, queued: true, attempt_id: attemptId };
  }

  if (resp.ok) {
    return await readServerJson(resp);
  }

  // 5xx / 408 / 429 are transient — enqueue for replay.
  const isTransient = resp.status >= 500 || resp.status === 408 || resp.status === 429;
  if (isTransient) {
    await offlineQueue.enqueue({
      endpoint: '/review/production/record',
      attempt_id: attemptId,
      ts: new Date().toISOString(),
      ...body,
    });
    return { ok: true, queued: true, attempt_id: attemptId };
  }

  // Permanent 4xx — never enqueue (would poison the queue).
  const err = await readServerErrorPayload(resp);
  if (resp.status === 409) {
    // Drop-and-continue: deduped/regression is expected during offline replay.
    return { ok: false, deduped: true, status: 409, ...err };
  }
  throw new Error(err.error || `HTTP ${resp.status}`);
}

export async function evaluate({
  key,
  promptId,
  attemptNumber,
  attemptId,
  evaluationId,
  inputMode,
  userAnswer,
  promptText = '',
  targetIt,
  activeTenses = [],
  taggedWords = [],
}) {
  const sessionId = await getSessionId();
  const userId = await _getUserId();
  const body = {
    user_id: userId,
    session_id: sessionId,
    attempt_id: attemptId,
    evaluation_id: evaluationId,
    key,
    prompt_id: promptId,
    attempt_number: attemptNumber,
    input_mode: inputMode,
    user_answer: userAnswer,
    prompt_text: promptText,
    target_it: targetIt,
    active_tenses: activeTenses,
    tagged_words: taggedWords,
  };

  let resp;
  try {
    const headers = await _headers();
    resp = await serverFetch('/review/production/evaluate', {
      method: 'POST',
      headers,
      body: JSON.stringify(body),
    });
  } catch (e) {
    // Evaluation is online-only. The user's self-grade will create the queued
    // /record event if the network is unavailable.
    return { ok: false, fallback: 'self_grade', reason: 'network', queued: false };
  }

  if (resp.ok) {
    return await readServerJson(resp);
  }

  // 402 = budget exceeded — route to self-grade
  if (resp.status === 402) {
    const err = await readServerPayload(resp);
    return { ok: false, fallback: 'self_grade', reason: 'budget_exceeded', message: err.message };
  }

  // 502 = evaluator returned bad payload — self-grade for this attempt
  if (resp.status === 502) {
    return { ok: false, fallback: 'self_grade', reason: 'evaluator_error' };
  }

  // 5xx / 408 / 429 transient — enqueue
  const isTransient = resp.status >= 500 || resp.status === 408 || resp.status === 429;
  if (isTransient) {
    return { ok: false, fallback: 'self_grade', reason: 'network', queued: false };
  }

  // Other 4xx — surface
  throw await serverErrorFromResponse(resp);
}

export async function getBaseline(inputMode = 'voice') {
  const headers = await _headers();
  const resp = await serverFetch(
    `/review/production/baseline?input_mode=${encodeURIComponent(inputMode)}`,
    { headers }
  );
  return readServerJson(resp);
}

export async function getCluster({
  targetWords,
  clusterType = 'scenario',
  category,
  activeTenses = [],
  sync = false,
}) {
  const headers = await _headers();
  const userId = await _getUserId();
  const body = {
    user_id: userId,
    target_words: targetWords,
    cluster_type: clusterType,
    sync,
    extra: {
      category: category || 'general',
      active_tenses: activeTenses,
    },
  };
  const resp = await serverFetch('/review/production/cluster', {
    method: 'POST',
    headers,
    body: JSON.stringify(body),
  });
  const payload = await readServerPayload(resp, { error: 'Request failed' });
  if (resp.status === 202) {
    return { ready: false, ...payload };
  }
  if (!resp.ok) {
    throw new Error(payload.error || `HTTP ${resp.status}`);
  }
  return { ready: payload.status === 'ready', ...payload };
}

export async function ripcord({ key, action }) {
  const headers = await _headers();
  const userId = await _getUserId();
  const resp = await serverFetch('/review/production/ripcord', {
    method: 'POST',
    headers,
    body: JSON.stringify({ key, action, user_id: userId }),
  });
  return readServerJson(resp);
}

export async function replayOfflineQueue() {
  // P.2: record the replay-attempt timestamp so Diagnostics can show it.
  try {
    const diagnostics = require('./diagnosticsService');
    diagnostics.recordReplayAttempt().catch(() => {});
  } catch {
    // ignore
  }
  return offlineQueue.replay(async (line) => {
    if (line.endpoint !== '/review/production/record') {
      return { ok: false, dropped: true, reason: 'unsupported_endpoint' };
    }
    const headers = await _headers();
    const resp = await serverFetch(line.endpoint, {
      method: 'POST',
      headers,
      body: JSON.stringify(line),
    });
    if (resp.ok) {
      return readServerJson(resp);
    }
    // Permanent 4xx (incl 402/409/RECOVERED_INVALID) — drop and continue so
    // a single bad line cannot block the entire queue. Transient (5xx/408/429)
    // throws so the queue stops and the line is retried later.
    const isTransient = resp.status >= 500 || resp.status === 408 || resp.status === 429;
    if (isTransient) {
      throw await serverErrorFromResponse(resp);
    }
    // Permanent 4xx → consume (return so offlineQueue removes the entry).
    return { ok: false, dropped: true, status: resp.status };
  });
}
