import AsyncStorage from "@react-native-async-storage/async-storage";
import * as FileSystem from "expo-file-system/legacy";
import * as SecureStore from "expo-secure-store";
import {
  downloadAudio,
  getCachedAudioUri,
  getDownloadedIds,
  getLessonCacheFingerprint,
  isAudioCached,
} from "../../services/lessonStorage";
import { sha256Hex } from "../../utils/sha256";

const HASH_B = "b".repeat(64);
const HASH_C = "c".repeat(64);
const AUDIO_PATH = "file:///mock/documents/lesson-audio/lesson-1.mp3";
const META_PATH = "file:///mock/documents/lesson-audio/lesson-1.cache.json";
const AUDIO_BYTES =
  "downloaded:http://localhost:8080/lessons/lesson-1/audio";
const AUDIO_HASH = sha256Hex(AUDIO_BYTES);

const REMOTE_LESSON = {
  id: "lesson-1",
  source: "remote",
  audioSha256: AUDIO_HASH,
  captionsSha256: HASH_B,
  audioDurationMs: 4000,
  lastCaptionEndMs: 4000,
  captionCueCount: 2,
  captionSchemaVersion: "server_srt_sync_v1",
};

  beforeEach(async () => {
    FileSystem.__reset();
    await AsyncStorage.clear();
    SecureStore.getItemAsync.mockResolvedValue("test-key");
    global.fetch = jest.fn(async () => ({
      ok: true,
      json: async () => [REMOTE_LESSON],
  }));
});

describe("lessonStorage cache integrity", () => {
  test("downloadAudio writes an audio cache sidecar keyed by sync metadata", async () => {
    await downloadAudio(REMOTE_LESSON);

    const store = FileSystem.__getStore();
    expect(FileSystem.downloadAsync.mock.calls[0][2].headers["X-API-Key"]).toBe("test-key");
    expect(store[AUDIO_PATH]).toContain("/lessons/lesson-1/audio");
    expect(JSON.parse(store[META_PATH])).toEqual(getLessonCacheFingerprint(REMOTE_LESSON));
    await expect(getCachedAudioUri(REMOTE_LESSON)).resolves.toBe(AUDIO_PATH);
  });

  test("downloadAudio resolves string lesson IDs through the remote manifest", async () => {
    await downloadAudio("lesson-1");

    expect(global.fetch.mock.calls[0][1].headers["X-API-Key"]).toBe("test-key");
    const metadata = JSON.parse(FileSystem.__getStore()[META_PATH]);
    expect(metadata.captionSchemaVersion).toBe("server_srt_sync_v1");
    expect(await isAudioCached(REMOTE_LESSON)).toBe(true);
  });

  test("downloadAudio rejects bytes that do not match the manifest hash", async () => {
    await expect(downloadAudio({ ...REMOTE_LESSON, audioSha256: HASH_C }))
      .rejects.toThrow(/integrity/);

    const store = FileSystem.__getStore();
    expect(store[AUDIO_PATH]).toBeUndefined();
    expect(store[META_PATH]).toBeUndefined();
  });

  test("stale cached audio is evicted when the manifest hash changes", async () => {
    await downloadAudio(REMOTE_LESSON);

    const changedLesson = { ...REMOTE_LESSON, audioSha256: HASH_C };
    await expect(isAudioCached(changedLesson)).resolves.toBe(false);

    const store = FileSystem.__getStore();
    expect(store[AUDIO_PATH]).toBeUndefined();
    expect(store[META_PATH]).toBeUndefined();
  });

  test("explicit remote downloads fail before caching when sync metadata is missing", async () => {
    await expect(downloadAudio({ id: "lesson-1", source: "remote" }))
      .rejects.toThrow(/must be|is required/);

    const store = FileSystem.__getStore();
    expect(store[AUDIO_PATH]).toBeUndefined();
    expect(store[META_PATH]).toBeUndefined();
    expect(FileSystem.downloadAsync).not.toHaveBeenCalled();
  });

  test("remote lesson IDs cannot escape the cache directory", async () => {
    await expect(downloadAudio({ ...REMOTE_LESSON, id: "../lesson-1" }))
      .rejects.toThrow(/invalid/);
    expect(FileSystem.downloadAsync).not.toHaveBeenCalled();
  });

  test("string lesson IDs require manifest sync metadata before download", async () => {
    global.fetch = jest.fn(async () => ({
      ok: true,
      json: async () => [],
    }));

    await expect(downloadAudio("lesson-1")).rejects.toThrow(/metadata unavailable/);
    expect(FileSystem.downloadAsync).not.toHaveBeenCalled();
  });

  test("string cache lookups do not bypass sidecar validation", async () => {
    FileSystem.__getStore()[AUDIO_PATH] = AUDIO_BYTES;

    await expect(getCachedAudioUri("lesson-1")).resolves.toBeNull();
    expect(FileSystem.__getStore()[AUDIO_PATH]).toBeUndefined();
  });

  test("string cache lookups use manifest metadata when the sidecar is valid", async () => {
    await downloadAudio(REMOTE_LESSON);
    await expect(getCachedAudioUri("lesson-1")).resolves.toBe(AUDIO_PATH);
  });

  test("legacy remote audio without a sidecar is not treated as downloaded", async () => {
    FileSystem.__getStore()[AUDIO_PATH] = "legacy-audio";

    await expect(isAudioCached(REMOTE_LESSON)).resolves.toBe(false);
    expect(FileSystem.__getStore()[AUDIO_PATH]).toBeUndefined();
  });

  test("getDownloadedIds includes only valid remote cache entries", async () => {
    FileSystem.__getStore()[AUDIO_PATH] = "legacy-audio";
    await expect(getDownloadedIds([REMOTE_LESSON])).resolves.toEqual(new Set());

    await downloadAudio(REMOTE_LESSON);
    await expect(getDownloadedIds([REMOTE_LESSON])).resolves.toEqual(new Set(["lesson-1"]));
  });

  test("bundled lessons are considered downloaded without remote sidecars", async () => {
    await expect(getDownloadedIds([{ id: "bundled-1", source: "bundled" }]))
      .resolves.toEqual(new Set(["bundled-1"]));
  });
});
