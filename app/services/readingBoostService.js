/**
 * Reading Boost service (F.2 client-side, F.4).
 *
 * Calls POST /review/reading-boost. On miss (202 pending) the server has
 * enqueued a precompute job — caller should retry shortly or fall back.
 */

import { getServerUserId, readServerPayload, serverFetch } from './serverApi';

export async function markReadingBoostComplete(scenarioClusterId) {
  if (!scenarioClusterId) return { ok: false };
  try {
    const userId = await getServerUserId();
    const resp = await serverFetch('/review/reading-boost/complete', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-User-Id': userId },
      body: JSON.stringify({ scenario_cluster_id: scenarioClusterId, user_id: userId }),
    });
    return { ok: resp.ok };
  } catch {
    return { ok: false };
  }
}

export async function requestReadingBoost({
  targetWords,
  level = 'B1',
  category,
  activeTenses = [],
  sync = true,
}) {
  const userId = await getServerUserId();
  const body = {
    user_id: userId,
    target_words: targetWords,
    level,
    category,
    active_tenses: activeTenses,
    sync,
  };
  const resp = await serverFetch('/review/reading-boost', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  const data = await readServerPayload(resp);
  return {
    status: resp.status,
    payload: data,
  };
}
