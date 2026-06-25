/**
 * clustersSeen client cache + sync (F.3).
 *
 * Stores the user's seen scenario_cluster_id set locally (AsyncStorage)
 * and syncs with the server. Optimistic updates: mark seen locally
 * immediately on Reading Boost completion, then POST to server.
 */

import AsyncStorage from '@react-native-async-storage/async-storage';
import { getServerUserId, readServerJson, serverFetch } from './serverApi';

function _localKey(userId) {
  return `@clusters_seen:${userId}`;
}

async function _userId() {
  return getServerUserId();
}

async function _headers() {
  const userId = await _userId();
  return {
    'Content-Type': 'application/json',
    'X-User-Id': userId,
  };
}

async function _readLocal(userId) {
  const raw = await AsyncStorage.getItem(_localKey(userId));
  if (!raw) return new Set();
  try {
    const arr = JSON.parse(raw);
    return new Set(Array.isArray(arr) ? arr.filter((s) => typeof s === 'string') : []);
  } catch {
    return new Set();
  }
}

async function _writeLocal(userId, set) {
  await AsyncStorage.setItem(_localKey(userId), JSON.stringify([...set]));
}

export async function fetchAndCache() {
  const userId = await _userId();
  // Capture local first so we can preserve optimistic-but-not-yet-synced ids.
  const localBefore = await _readLocal(userId);
  try {
    const headers = await _headers();
    const resp = await serverFetch(
      `/user/${encodeURIComponent(userId)}/clusters-seen`,
      { headers },
    );
    if (!resp.ok) {
      return localBefore;
    }
    const data = await readServerJson(resp);
    const list = Array.isArray(data?.clusters_seen) ? data.clusters_seen : [];
    // Union of server set with local-only entries (those still pending sync).
    const merged = new Set([...list, ...localBefore]);
    await _writeLocal(userId, merged);
    // Best-effort: re-POST any local-only entries the server is missing.
    const missing = [...localBefore].filter((id) => !list.includes(id));
    for (const id of missing) {
      try {
        await serverFetch(`/user/${encodeURIComponent(userId)}/clusters-seen`, {
          method: 'POST',
          headers,
          body: JSON.stringify({ scenario_cluster_id: id }),
        });
      } catch {
        // Will be retried on next fetchAndCache.
      }
    }
    return merged;
  } catch {
    return localBefore;
  }
}

export async function readLocal() {
  const userId = await _userId();
  return _readLocal(userId);
}

export async function isSeen(scenarioClusterId) {
  if (!scenarioClusterId) return false;
  const set = await readLocal();
  return set.has(scenarioClusterId);
}

export async function markSeen(scenarioClusterId) {
  if (!scenarioClusterId) return;
  const userId = await _userId();
  // Optimistic local update.
  const set = await _readLocal(userId);
  if (!set.has(scenarioClusterId)) {
    set.add(scenarioClusterId);
    await _writeLocal(userId, set);
  }
  // Best-effort server sync.
  try {
    const headers = await _headers();
    await serverFetch(`/user/${encodeURIComponent(userId)}/clusters-seen`, {
      method: 'POST',
      headers,
      body: JSON.stringify({ scenario_cluster_id: scenarioClusterId }),
    });
  } catch {
    // Local already updated; server sync will be retried on next fetchAndCache.
  }
}

export async function clearLocal() {
  const userId = await _userId();
  await AsyncStorage.removeItem(_localKey(userId));
}
