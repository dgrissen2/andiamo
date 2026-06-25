import * as FileSystem from "expo-file-system";
import AsyncStorage from "@react-native-async-storage/async-storage";
import * as offlineQueue from "../../services/offlineQueue";
import * as diagnostics from "../../services/diagnosticsService";

beforeEach(async () => {
  FileSystem.__reset();
  await AsyncStorage.clear();
  await offlineQueue.clear();
  await offlineQueue.resetDroppedCount();
});

function makeLine(id) {
  return {
    attempt_id: id,
    ts: new Date().toISOString(),
    endpoint: "/review/production/record",
    key: "parlare",
    grade: "correct",
  };
}

describe("diagnosticsService", () => {
  test("returns zero state for fresh install", async () => {
    const d = await diagnostics.getDiagnostics();
    expect(d.queueDepth).toBe(0);
    expect(d.droppedCount).toBe(0);
    expect(d.lastReplayAt).toBeNull();
  });

  test("queueDepth reflects enqueued items", async () => {
    await offlineQueue.enqueue(makeLine("a"));
    await offlineQueue.enqueue(makeLine("b"));
    const d = await diagnostics.getDiagnostics();
    expect(d.queueDepth).toBe(2);
  });

  test("recordReplayAttempt writes lastReplayAt", async () => {
    await diagnostics.recordReplayAttempt("2026-05-04T10:00:00Z");
    const d = await diagnostics.getDiagnostics();
    expect(d.lastReplayAt).toBe("2026-05-04T10:00:00Z");
  });

  test("recordReplayAttempt without arg defaults to now()", async () => {
    await diagnostics.recordReplayAttempt();
    const d = await diagnostics.getDiagnostics();
    expect(d.lastReplayAt).toMatch(/^\d{4}-\d{2}-\d{2}T/);
  });

  test("resetDiagnostics clears dropped count and lastReplayAt", async () => {
    await diagnostics.recordReplayAttempt("2026-05-04T10:00:00Z");
    const big = "p".repeat(2 * 1024 * 1024);
    await offlineQueue.enqueue({ ...makeLine("a"), padding: big });
    await offlineQueue.enqueue({ ...makeLine("b"), padding: big });
    await offlineQueue.enqueue({ ...makeLine("c"), padding: big });

    let d = await diagnostics.getDiagnostics();
    expect(d.lastReplayAt).toBe("2026-05-04T10:00:00Z");
    expect(d.droppedCount).toBeGreaterThan(0);

    await diagnostics.resetDiagnostics();
    d = await diagnostics.getDiagnostics();
    expect(d.droppedCount).toBe(0);
    expect(d.lastReplayAt).toBeNull();
  });
});
