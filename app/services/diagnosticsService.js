/**
 * Diagnostics aggregator for Settings → Diagnostics (P.2).
 *
 * Pulls the local diagnostics signals the user can see and act on:
 *   - Offline queue depth + total bytes + dropped count
 *   - Last replay attempt timestamp (best-effort)
 */

import AsyncStorage from '@react-native-async-storage/async-storage';
import * as offlineQueue from './offlineQueue';

const LAST_REPLAY_KEY = '@offline_queue_last_replay_at';

export async function recordReplayAttempt(ts) {
  await AsyncStorage.setItem(LAST_REPLAY_KEY, ts || new Date().toISOString());
}

export async function getDiagnostics() {
  const entries = await offlineQueue.readAll().catch(() => []);
  const totalBytes = offlineQueue.getTotalBytes ? offlineQueue.getTotalBytes() : 0;
  const droppedCount = offlineQueue.getDroppedCount();
  const lastReplayAt = await AsyncStorage.getItem(LAST_REPLAY_KEY);

  return {
    queueDepth: entries.length,
    totalBytes,
    droppedCount,
    lastReplayAt,
  };
}

export async function resetDiagnostics() {
  await offlineQueue.resetDroppedCount();
  await AsyncStorage.removeItem(LAST_REPLAY_KEY);
}
