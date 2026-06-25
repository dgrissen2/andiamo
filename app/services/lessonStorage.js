import * as FileSystem from 'expo-file-system/legacy';
import AsyncStorage from '@react-native-async-storage/async-storage';
import {
  normalizeLessonSyncMetadata,
  validateLessonSyncMetadata,
} from '../utils/srtParser';
import { sha256Base64 } from '../utils/sha256';
import { readServerJson, serverAuthHeaders, serverFetch, serverUrl } from './serverApi';

const AUDIO_DIR = `${FileSystem.documentDirectory}lesson-audio/`;
const MANIFEST_CACHE_KEY = 'remote_lesson_manifest';
const ARCHIVED_KEY = 'archived_lesson_ids';
const DELETED_KEY = 'deleted_lesson_ids';
const CACHE_SCHEMA_VERSION = 1;
const LESSON_ID_RE = /^[A-Za-z0-9][A-Za-z0-9_-]{0,159}$/;
const MAX_AUDIO_CACHE_BYTES = 30 * 1024 * 1024;

async function ensureAudioDir() {
  const info = await FileSystem.getInfoAsync(AUDIO_DIR);
  if (!info.exists) {
    await FileSystem.makeDirectoryAsync(AUDIO_DIR, { intermediates: true });
  }
}

export async function fetchRemoteManifest() {
  try {
    const resp = await serverFetch('/lessons');
    if (!resp.ok) return getCachedManifest();
    const lessons = normalizeRemoteLessons(await readServerJson(resp));
    await AsyncStorage.setItem(MANIFEST_CACHE_KEY, JSON.stringify(lessons));
    return lessons;
  } catch {
    return getCachedManifest();
  }
}

async function getCachedManifest() {
  const cached = await AsyncStorage.getItem(MANIFEST_CACHE_KEY);
  return cached ? normalizeRemoteLessons(JSON.parse(cached)) : [];
}

export async function isAudioCached(lessonOrId) {
  await ensureAudioDir();
  const lessonId = getLessonId(lessonOrId);
  const info = await FileSystem.getInfoAsync(audioPathFor(lessonId));
  if (!info.exists) return false;

  let lesson = lessonOrId;
  if (typeof lessonOrId === 'string') {
    try {
      lesson = await resolveLessonForDownload(lessonOrId);
    } catch {
      await deleteCachedAudio(lessonId);
      return false;
    }
  }

  try {
    const expected = getLessonCacheFingerprint(lesson);
    const stored = await readCacheMetadata(lessonId);
    if (stored && fingerprintsMatch(stored, expected)) {
      return true;
    }
  } catch {
    // Fall through to eviction: playback should fail closed when metadata is incomplete.
  }

  await deleteCachedAudio(lessonId);
  return false;
}

export async function getCachedAudioUri(lessonOrId) {
  const lessonId = getLessonId(lessonOrId);
  if (!(await isAudioCached(lessonOrId))) return null;
  return audioPathFor(lessonId);
}

export async function downloadAudio(lessonOrId) {
  await ensureAudioDir();
  const lesson = await resolveLessonForDownload(lessonOrId);
  const lessonId = getLessonId(lesson);
  const cacheFingerprint = getLessonCacheFingerprint(lesson);
  const tmpPath = `${audioPathFor(lessonId)}.tmp`;
  const finalPath = audioPathFor(lessonId);

  const result = await FileSystem.downloadAsync(
    serverUrl(`/lessons/${encodeURIComponent(lessonId)}/audio`),
    tmpPath,
    { headers: await serverAuthHeaders() }
  );

  if (result.status !== 200) {
    await FileSystem.deleteAsync(tmpPath, { idempotent: true });
    throw new Error(`Download failed with status ${result.status}`);
  }

  await FileSystem.moveAsync({ from: tmpPath, to: finalPath });
  await verifyDownloadedAudioHash(lessonId, cacheFingerprint);
  await writeCacheMetadata(lessonId, cacheFingerprint);
}

export async function cleanupPartialDownloads() {
  await ensureAudioDir();
  const files = await FileSystem.readDirectoryAsync(AUDIO_DIR);
  for (const file of files) {
    if (file.endsWith('.tmp')) {
      await FileSystem.deleteAsync(`${AUDIO_DIR}${file}`, { idempotent: true });
    }
  }
}

export async function deleteCachedAudio(lessonId) {
  const safeLessonId = getLessonId(lessonId);
  await FileSystem.deleteAsync(audioPathFor(safeLessonId), { idempotent: true });
  await FileSystem.deleteAsync(cacheMetadataPathFor(safeLessonId), { idempotent: true });
}

async function getArchivedIds() {
  const raw = await AsyncStorage.getItem(ARCHIVED_KEY);
  return raw ? JSON.parse(raw) : [];
}

async function setArchivedIds(ids) {
  await AsyncStorage.setItem(ARCHIVED_KEY, JSON.stringify(ids));
}

export async function archiveLesson(lessonId, source) {
  if (source === 'remote') {
    await deleteCachedAudio(lessonId);
  }
  const archived = await getArchivedIds();
  if (!archived.includes(lessonId)) {
    archived.push(lessonId);
    await setArchivedIds(archived);
  }
}

export async function unarchiveLesson(lessonId) {
  const archived = await getArchivedIds();
  await setArchivedIds(archived.filter((id) => id !== lessonId));
}

async function getDeletedIds() {
  const raw = await AsyncStorage.getItem(DELETED_KEY);
  return raw ? JSON.parse(raw) : [];
}

export async function permanentlyDeleteLesson(lessonId) {
  await deleteCachedAudio(lessonId);
  const archived = await getArchivedIds();
  await setArchivedIds(archived.filter((id) => id !== lessonId));
  const deleted = await getDeletedIds();
  if (!deleted.includes(lessonId)) {
    deleted.push(lessonId);
    await AsyncStorage.setItem(DELETED_KEY, JSON.stringify(deleted));
  }
}

export async function getMergedLessons(bundledLessons) {
  const remoteLessons = await fetchRemoteManifest();
  const archived = await getArchivedIds();
  const deleted = await getDeletedIds();
  const bundledIds = new Set(bundledLessons.map((l) => l.id));

  // Tag bundled lessons
  const tagged = bundledLessons.map((l) => ({ ...l, source: 'bundled' }));

  // Add remote lessons that aren't already bundled
  for (const remote of remoteLessons) {
    if (!bundledIds.has(remote.id)) {
      tagged.push({ ...remote, source: 'remote' });
    }
  }

  const active = tagged.filter(
    (l) => !archived.includes(l.id) && !deleted.includes(l.id)
  );
  const archivedLessons = tagged.filter(
    (l) => archived.includes(l.id) && !deleted.includes(l.id)
  );

  return { active, archived: archivedLessons };
}

export async function getDownloadedIds(lessons) {
  const ids = new Set();
  for (const lesson of lessons) {
    if (lesson.source === 'bundled' || (await isAudioCached(lesson))) {
      ids.add(lesson.id);
    }
  }
  return ids;
}

export function getLessonCacheFingerprint(lesson) {
  return {
    cacheSchemaVersion: CACHE_SCHEMA_VERSION,
    ...validateLessonSyncMetadata(lesson),
  };
}

function audioPathFor(lessonId) {
  return `${AUDIO_DIR}${lessonId}.mp3`;
}

function cacheMetadataPathFor(lessonId) {
  return `${AUDIO_DIR}${lessonId}.cache.json`;
}

function getLessonId(lessonOrId) {
  const lessonId = typeof lessonOrId === 'string' ? lessonOrId : lessonOrId?.id;
  if (!lessonId) throw new Error('Lesson ID is required');
  if (!LESSON_ID_RE.test(lessonId)) {
    throw new Error('Lesson ID is invalid');
  }
  return lessonId;
}

function normalizeRemoteLessons(lessons) {
  if (!Array.isArray(lessons)) return [];
  return lessons
    .map((lesson) => withNormalizedSyncMetadata(lesson))
    .filter((lesson) => {
      try {
        getLessonId(lesson);
        return true;
      } catch {
        console.warn('Skipping remote lesson with invalid id');
        return false;
      }
    });
}

function withNormalizedSyncMetadata(lesson) {
  const metadata = normalizeLessonSyncMetadata(lesson);
  return {
    ...lesson,
    audioSha256: metadata.audioSha256,
    captionsSha256: metadata.captionsSha256,
    audioDurationMs: metadata.audioDurationMs,
    lastCaptionEndMs: metadata.lastCaptionEndMs,
    captionCueCount: metadata.captionCueCount,
    captionSchemaVersion: metadata.captionSchemaVersion,
  };
}

async function resolveLessonForDownload(lessonOrId) {
  if (typeof lessonOrId !== 'string') return lessonOrId;

  const manifest = await fetchRemoteManifest();
  const lesson = manifest.find((candidate) => candidate.id === lessonOrId);
  if (!lesson) {
    throw new Error('Lesson sync metadata unavailable');
  }
  return lesson;
}

async function readCacheMetadata(lessonId) {
  try {
    const raw = await FileSystem.readAsStringAsync(cacheMetadataPathFor(lessonId), {
      encoding: FileSystem.EncodingType.UTF8,
    });
    return JSON.parse(raw);
  } catch {
    return null;
  }
}

async function writeCacheMetadata(lessonId, fingerprint) {
  if (!fingerprint) {
    await FileSystem.deleteAsync(cacheMetadataPathFor(lessonId), { idempotent: true });
    return;
  }

  await FileSystem.writeAsStringAsync(
    cacheMetadataPathFor(lessonId),
    JSON.stringify(fingerprint),
    { encoding: FileSystem.EncodingType.UTF8 }
  );
}

async function verifyDownloadedAudioHash(lessonId, fingerprint) {
  if (!fingerprint?.audioSha256) {
    await deleteCachedAudio(lessonId);
    throw new Error('Lesson audio hash metadata unavailable');
  }

  try {
    const info = await FileSystem.getInfoAsync(audioPathFor(lessonId));
    if (info.size && info.size > MAX_AUDIO_CACHE_BYTES) {
      await deleteCachedAudio(lessonId);
      throw new Error('Downloaded lesson audio is too large to verify safely');
    }

    const base64Audio = await FileSystem.readAsStringAsync(audioPathFor(lessonId), {
      encoding: FileSystem.EncodingType.Base64,
    });
    const actualHash = sha256Base64(base64Audio);
    if (actualHash === fingerprint.audioSha256) return;
  } catch {
    await deleteCachedAudio(lessonId);
    throw new Error('Downloaded lesson audio could not be verified');
  }

  await deleteCachedAudio(lessonId);
  throw new Error('Downloaded lesson audio failed integrity validation');
}

function fingerprintsMatch(stored, expected) {
  return (
    stored?.cacheSchemaVersion === expected.cacheSchemaVersion &&
    stored?.audioSha256 === expected.audioSha256 &&
    stored?.captionsSha256 === expected.captionsSha256 &&
    stored?.audioDurationMs === expected.audioDurationMs &&
    stored?.lastCaptionEndMs === expected.lastCaptionEndMs &&
    stored?.captionCueCount === expected.captionCueCount &&
    stored?.captionSchemaVersion === expected.captionSchemaVersion
  );
}
