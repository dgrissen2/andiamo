import * as FileSystem from "expo-file-system";
import AsyncStorage from "@react-native-async-storage/async-storage";
import * as offlineQueue from "../../services/offlineQueue";

beforeEach(async () => {
  FileSystem.__reset();
  await AsyncStorage.clear();
  await offlineQueue.clear();
  await offlineQueue.resetDroppedCount();
});

function makeLine(id, ts, padding = "") {
  return {
    attempt_id: id,
    ts: ts || new Date().toISOString(),
    endpoint: "/review/production/record",
    key: "parlare",
    grade: "correct",
    padding,
  };
}

describe("offlineQueue dropped-event counter (P.2)", () => {
  test("starts at 0 with fresh queue", () => {
    expect(offlineQueue.getDroppedCount()).toBe(0);
  });

  test("increments when eviction happens", async () => {
    const big = "x".repeat(2 * 1024 * 1024);
    await offlineQueue.enqueue(makeLine("a", "2026-01-01T00:00:00Z", big));
    await offlineQueue.enqueue(makeLine("b", "2026-01-01T00:01:00Z", big));
    await offlineQueue.enqueue(makeLine("c", "2026-01-01T00:02:00Z", big));
    expect(offlineQueue.getDroppedCount()).toBeGreaterThan(0);
  });

  test("does not increment when no eviction", async () => {
    await offlineQueue.enqueue(makeLine("small", "2026-01-01T00:00:00Z"));
    expect(offlineQueue.getDroppedCount()).toBe(0);
  });

  test("persists across init reload", async () => {
    const big = "y".repeat(2 * 1024 * 1024);
    await offlineQueue.enqueue(makeLine("a", "2026-01-01T00:00:00Z", big));
    await offlineQueue.enqueue(makeLine("b", "2026-01-01T00:01:00Z", big));
    await offlineQueue.enqueue(makeLine("c", "2026-01-01T00:02:00Z", big));
    const before = offlineQueue.getDroppedCount();
    expect(before).toBeGreaterThan(0);

    // Simulate restart by re-init (counter loads from AsyncStorage).
    // The internal state persists in this test process, so we just call init().
    await offlineQueue.init();
    expect(offlineQueue.getDroppedCount()).toBe(before);
  });

  test("resetDroppedCount clears counter", async () => {
    const big = "z".repeat(2 * 1024 * 1024);
    await offlineQueue.enqueue(makeLine("a", "2026-01-01T00:00:00Z", big));
    await offlineQueue.enqueue(makeLine("b", "2026-01-01T00:01:00Z", big));
    await offlineQueue.enqueue(makeLine("c", "2026-01-01T00:02:00Z", big));
    expect(offlineQueue.getDroppedCount()).toBeGreaterThan(0);
    await offlineQueue.resetDroppedCount();
    expect(offlineQueue.getDroppedCount()).toBe(0);
  });
});
