import * as FileSystem from 'expo-file-system';
import AsyncStorage from '@react-native-async-storage/async-storage';

const QUEUE_DIR = `${FileSystem.documentDirectory}offline_queue/`;
const MAX_QUEUE_BYTES = 5 * 1024 * 1024; // 5 MB
const DROPPED_COUNT_KEY = '@offline_queue_dropped_count';

let _totalBytes = 0;
let _initialized = false;
let _droppedCount = 0;

async function ensureDir() {
  const info = await FileSystem.getInfoAsync(QUEUE_DIR);
  if (!info.exists) {
    await FileSystem.makeDirectoryAsync(QUEUE_DIR, { intermediates: true });
  }
}

function lineFileName(line) {
  return `${line.ts}_${line.attempt_id}.json`;
}

export async function init() {
  await ensureDir();
  _totalBytes = await _computeTotalBytes();
  const stored = await AsyncStorage.getItem(DROPPED_COUNT_KEY);
  _droppedCount = stored ? parseInt(stored, 10) || 0 : 0;
  _initialized = true;
}

export function getDroppedCount() {
  return _droppedCount;
}

export async function resetDroppedCount() {
  _droppedCount = 0;
  await AsyncStorage.setItem(DROPPED_COUNT_KEY, '0');
}

async function _computeTotalBytes() {
  const files = await FileSystem.readDirectoryAsync(QUEUE_DIR);
  let total = 0;
  for (const f of files) {
    const info = await FileSystem.getInfoAsync(QUEUE_DIR + f);
    if (info.exists && info.size) total += info.size;
  }
  return total;
}

export async function enqueue(line) {
  if (!_initialized) await init();
  if (line.endpoint !== '/review/production/record') {
    throw new Error('offlineQueue only supports /review/production/record');
  }

  const payload = JSON.stringify(line);
  const bytes = new Blob([payload]).size;

  while (_totalBytes + bytes > MAX_QUEUE_BYTES) {
    const evicted = await _evictOldest();
    if (!evicted) break;
  }

  const fileName = lineFileName(line);
  const tmpPath = QUEUE_DIR + fileName + '.tmp';
  const finalPath = QUEUE_DIR + fileName;
  await FileSystem.writeAsStringAsync(tmpPath, payload);
  await FileSystem.moveAsync({ from: tmpPath, to: finalPath });
  _totalBytes += bytes;
}

async function _evictOldest() {
  const files = await FileSystem.readDirectoryAsync(QUEUE_DIR);
  const jsonFiles = files.filter((f) => f.endsWith('.json')).sort();
  if (jsonFiles.length === 0) return false;

  const oldest = jsonFiles[0];
  const info = await FileSystem.getInfoAsync(QUEUE_DIR + oldest);
  await FileSystem.deleteAsync(QUEUE_DIR + oldest, { idempotent: true });
  _totalBytes = Math.max(0, _totalBytes - (info.size || 0));
  _droppedCount += 1;
  // Persist so the count survives app restarts.
  AsyncStorage.setItem(DROPPED_COUNT_KEY, String(_droppedCount)).catch(() => {});
  // P.1 §22.1 instrumentation — relay to server counter (best-effort).
  // Late-imported to avoid circular deps.
  try {
    const analytics = require('./analyticsService');
    analytics.incrementCounter('dropped_events_count', 1).catch(() => {});
  } catch {
    // ignore — analytics is best-effort
  }
  return true;
}

export async function readAll() {
  if (!_initialized) await init();
  const files = await FileSystem.readDirectoryAsync(QUEUE_DIR);
  const jsonFiles = files.filter((f) => f.endsWith('.json')).sort();

  const lines = [];
  for (const f of jsonFiles) {
    try {
      const content = await FileSystem.readAsStringAsync(QUEUE_DIR + f);
      lines.push({ fileName: f, line: JSON.parse(content) });
    } catch {
      // skip corrupted entries
    }
  }
  return lines;
}

export async function remove(fileName) {
  const path = QUEUE_DIR + fileName;
  const info = await FileSystem.getInfoAsync(path);
  if (info.exists) {
    _totalBytes = Math.max(0, _totalBytes - (info.size || 0));
    await FileSystem.deleteAsync(path, { idempotent: true });
  }
}

export async function replay(sendFn) {
  const entries = await readAll();
  const results = [];

  for (const { fileName, line } of entries) {
    try {
      const resp = await sendFn(line);
      await remove(fileName);
      results.push({ line, status: 'sent', response: resp });
    } catch (e) {
      results.push({ line, status: 'failed', error: e.message });
      break;
    }
  }
  return results;
}

export async function clear() {
  const files = await FileSystem.readDirectoryAsync(QUEUE_DIR);
  for (const f of files) {
    await FileSystem.deleteAsync(QUEUE_DIR + f, { idempotent: true });
  }
  _totalBytes = 0;
}

export function getTotalBytes() {
  return _totalBytes;
}

export const _internals = { QUEUE_DIR, MAX_QUEUE_BYTES };
