import {
  b1PriorityQuery,
  filterWordsByB1Priorities,
  loadActiveB1Priorities,
} from './reviewFilters';
import {
  getServerUserId,
  readServerErrorPayload,
  readServerJson,
  serverFetch,
} from './serverApi';

const REVIEW_EXERCISE_LOG_PREFIX = '[ReviewExercises]';

function _makeReviewExerciseTraceId() {
  const randomSuffix = Math.random().toString(16).slice(2, 8);
  return `phone-${Date.now()}-${randomSuffix}`;
}

function _logReviewExercises(event, payload = {}) {
  try {
    console.log(REVIEW_EXERCISE_LOG_PREFIX, event, JSON.stringify(payload));
  } catch (e) {
    console.log(REVIEW_EXERCISE_LOG_PREFIX, event, payload);
  }
}

function _skipCounts(skipped = []) {
  return skipped.reduce((acc, skip) => {
    const stage = skip?.stage || 'unknown';
    const reason = skip?.reason_code || 'unknown';
    const key = `${stage}:${reason}`;
    acc[key] = (acc[key] || 0) + 1;
    return acc;
  }, {});
}

function _generatedExerciseKeys(exercises = []) {
  return exercises
    .map((exercise) => exercise?.canonical_key || exercise?.word)
    .filter(Boolean);
}

async function _resolveB1Priorities(b1Priorities) {
  if (Array.isArray(b1Priorities)) return b1Priorities;
  return loadActiveB1Priorities();
}

function _appendQuery(url, keyValue) {
  if (!keyValue) return url;
  return `${url}${url.includes('?') ? '&' : '?'}${keyValue}`;
}

export async function getDueReviews(
  limit = 20,
  forceNewTags = [],
  b1Priorities = null,
  options = {}
) {
  let url = `/review/due?limit=${limit}`;
  if (forceNewTags.length > 0) {
    url += `&force_new_tags=${encodeURIComponent(forceNewTags.join(','))}`;
  }
  const minNew = Number(options?.minNew || 0);
  if (Number.isFinite(minNew) && minNew > 0) {
    url += `&min_new=${Math.floor(minNew)}`;
  }
  const priorities = await _resolveB1Priorities(b1Priorities);
  url = _appendQuery(url, b1PriorityQuery(priorities));
  const resp = await serverFetch(url);
  const data = await readServerJson(resp);
  const words = filterWordsByB1Priorities(data.words || [], priorities);
  return { ...data, words, count: words.length };
}

export async function recordReview(canonicalKey, grade) {
  const resp = await serverFetch('/review/record', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ canonical_key: canonicalKey, grade }),
  });
  return readServerJson(resp);
}

export async function getReviewCard(canonicalKey) {
  const resp = await serverFetch(`/review/card/${encodeURIComponent(canonicalKey)}`);
  return readServerJson(resp);
}

export async function getReviewExercises(
  canonicalKeys,
  tenses = null,
  b1Priorities = null,
  targetCount = null,
) {
  const clientTraceId = _makeReviewExerciseTraceId();
  const body = { canonical_keys: canonicalKeys };
  if (tenses && tenses.length > 0) body.tenses = tenses;
  body.b1_priorities = await _resolveB1Priorities(b1Priorities);
  // Honor the app-wide review batch size: ask for an exercise per reviewed word
  // (the server clamps to its own max). Strict positive-int guard; anything else
  // (null/float/string/bool) falls back to the reviewed-key count.
  body.target_count =
    Number.isInteger(targetCount) && targetCount > 0
      ? targetCount
      : canonicalKeys.length;
  body.debug = true;
  body.client_trace_id = clientTraceId;
  _logReviewExercises('request_start', {
    client_trace_id: clientTraceId,
    key_count: canonicalKeys.length,
    canonical_keys: canonicalKeys,
    tenses: body.tenses || [],
    b1_priorities: body.b1_priorities,
  });
  const startedAt = Date.now();
  let resp;
  try {
    resp = await serverFetch('/review/exercises', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-Review-Debug': '1',
        'X-Review-Client-Trace': clientTraceId,
      },
      body: JSON.stringify(body),
    });
  } catch (e) {
    _logReviewExercises('request_network_error', {
      client_trace_id: clientTraceId,
      duration_ms: Date.now() - startedAt,
      error: String(e?.message || e),
    });
    throw e;
  }
  if (!resp.ok) {
    const err = await readServerErrorPayload(resp);
    _logReviewExercises('request_http_error', {
      client_trace_id: clientTraceId,
      status: resp.status,
      duration_ms: Date.now() - startedAt,
      error: err.error || `HTTP ${resp.status}`,
    });
    throw new Error(err.error || `HTTP ${resp.status}`);
  }
  const data = await readServerJson(resp);
  const responseData = { ...data, client_trace_id: data.client_trace_id || clientTraceId };
  _logReviewExercises('response_received', {
    client_trace_id: clientTraceId,
    server_trace_id: responseData.trace_id,
    duration_ms: Date.now() - startedAt,
    requested_count: responseData.requested_count ?? canonicalKeys.length,
    eligible_count: responseData.eligible_count,
    generated_count: responseData.generated_count ?? (responseData.exercises || []).length,
    skipped_count: (responseData.skipped || []).length,
    skip_counts: _skipCounts(responseData.skipped || []),
    generated_keys: _generatedExerciseKeys(responseData.exercises || []),
  });
  return responseData;
}

export async function getReviewHint(canonicalKey, tenses = null) {
  const body = { canonical_key: canonicalKey };
  if (tenses && tenses.length > 0) body.tenses = tenses;
  const resp = await serverFetch('/review/hint', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  return readServerJson(resp);
}

export async function getSrsWords(category = 'all', b1Priorities = null) {
  let url = `/srs/words?category=${category}`;
  url = _appendQuery(url, b1PriorityQuery(await _resolveB1Priorities(b1Priorities)));
  const resp = await serverFetch(url);
  return readServerJson(resp);
}

export async function getSrsStats(b1Priorities = null) {
  let url = '/srs/stats';
  url = _appendQuery(url, b1PriorityQuery(await _resolveB1Priorities(b1Priorities)));
  const resp = await serverFetch(url);
  return readServerJson(resp);
}

export async function patchVocab(canonicalKey, updates) {
  const resp = await serverFetch(`/vocab/${encodeURIComponent(canonicalKey)}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(updates),
  });
  return readServerJson(resp);
}

export async function markB1Priority(canonicalKey, priority) {
  const resp = await serverFetch('/srs/b1/mark', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ canonical_key: canonicalKey, priority }),
  });
  return readServerJson(resp);
}

export async function getSrsTags() {
  const resp = await serverFetch('/srs/tags');
  return readServerJson(resp);
}

export async function recordMistake(payload) {
  const resp = await serverFetch('/review/mistakes', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return readServerJson(resp);
}

/**
 * Unified daily review counts (G.4): one badge that shows
 * recognition_due + production_due.
 *
 * Errors are surfaced via `errors` so the UI can tell "0 due" apart from
 * "request failed" rather than collapsing them silently.
 */
export async function getUnifiedDueCount() {
  const b1Priorities = await loadActiveB1Priorities();
  const result = {
    recognition: 0,
    production: 0,
    total: 0,
    errors: { recognition: null, production: null },
  };
  // /review/due ignores the limit when computing `count`, but pass a large
  // number defensively to avoid any future cap on the words array.
  try {
    const rec = await getDueReviews(500, [], b1Priorities);
    if (typeof rec?.count === 'number') {
      result.recognition = rec.count;
    } else if (Array.isArray(rec?.words)) {
      result.recognition = rec.words.length;
    } else if (Array.isArray(rec?.due)) {
      // Forward-compat with potential future shape.
      result.recognition = rec.due.length;
    }
  } catch (e) {
    result.errors.recognition = e?.message || 'request failed';
  }
  try {
    const userId = await getServerUserId();
    let url = '/review/production/due?limit=500';
    url = _appendQuery(url, b1PriorityQuery(b1Priorities));
    const resp = await serverFetch(url, {
      headers: { 'X-User-Id': userId },
    });
    if (!resp.ok) {
      result.errors.production = `HTTP ${resp.status}`;
    } else {
      const data = await readServerJson(resp);
      result.production = filterWordsByB1Priorities(data?.due || [], b1Priorities).length;
    }
  } catch (e) {
    result.errors.production = e?.message || 'request failed';
  }
  result.total = result.recognition + result.production;
  return result;
}

export async function ripcordWord(canonicalKey) {
  const resp = await serverFetch('/review/ripcord', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ canonical_key: canonicalKey }),
  });
  return readServerJson(resp);
}
