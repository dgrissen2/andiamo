import * as FileSystem from "expo-file-system";
import * as offlineQueue from "../../services/offlineQueue";

beforeEach(async () => {
  FileSystem.__reset();
  await offlineQueue.clear();
});

function makeLine(id, ts) {
  return {
    attempt_id: id,
    ts: ts || new Date().toISOString(),
    endpoint: "/review/production/record",
    key: "parlare",
    grade: "correct",
  };
}

describe("offlineQueue", () => {
  test("enqueue and readAll returns lines", async () => {
    await offlineQueue.enqueue(makeLine("a1", "2026-01-01T00:00:00Z"));
    await offlineQueue.enqueue(makeLine("a2", "2026-01-01T00:01:00Z"));

    const entries = await offlineQueue.readAll();
    expect(entries).toHaveLength(2);
    expect(entries[0].line.attempt_id).toBe("a1");
    expect(entries[1].line.attempt_id).toBe("a2");
  });

  test("remove deletes a specific entry", async () => {
    await offlineQueue.enqueue(makeLine("a1", "2026-01-01T00:00:00Z"));
    const entries = await offlineQueue.readAll();
    expect(entries).toHaveLength(1);

    await offlineQueue.remove(entries[0].fileName);
    const after = await offlineQueue.readAll();
    expect(after).toHaveLength(0);
  });

  test("clear removes all entries", async () => {
    await offlineQueue.enqueue(makeLine("a1", "2026-01-01T00:00:00Z"));
    await offlineQueue.enqueue(makeLine("a2", "2026-01-01T00:01:00Z"));
    await offlineQueue.clear();

    const entries = await offlineQueue.readAll();
    expect(entries).toHaveLength(0);
    expect(offlineQueue.getTotalBytes()).toBe(0);
  });

  test("replay sends lines in order and removes on success", async () => {
    await offlineQueue.enqueue(makeLine("a1", "2026-01-01T00:00:00Z"));
    await offlineQueue.enqueue(makeLine("a2", "2026-01-01T00:01:00Z"));

    const sent = [];
    const results = await offlineQueue.replay(async (line) => {
      sent.push(line.attempt_id);
      return { ok: true };
    });

    expect(sent).toEqual(["a1", "a2"]);
    expect(results).toHaveLength(2);
    expect(results[0].status).toBe("sent");
    expect(results[1].status).toBe("sent");

    const remaining = await offlineQueue.readAll();
    expect(remaining).toHaveLength(0);
  });

  test("replay stops on first failure", async () => {
    await offlineQueue.enqueue(makeLine("a1", "2026-01-01T00:00:00Z"));
    await offlineQueue.enqueue(makeLine("a2", "2026-01-01T00:01:00Z"));

    const results = await offlineQueue.replay(async (line) => {
      if (line.attempt_id === "a1") throw new Error("network down");
      return { ok: true };
    });

    expect(results).toHaveLength(1);
    expect(results[0].status).toBe("failed");

    const remaining = await offlineQueue.readAll();
    expect(remaining).toHaveLength(2);
  });

  test("evicts oldest when exceeding cap", async () => {
    const bigPayload = "x".repeat(2 * 1024 * 1024);
    await offlineQueue.enqueue({
      ...makeLine("old", "2026-01-01T00:00:00Z"),
      padding: bigPayload,
    });
    await offlineQueue.enqueue({
      ...makeLine("mid", "2026-01-01T00:01:00Z"),
      padding: bigPayload,
    });
    await offlineQueue.enqueue({
      ...makeLine("new", "2026-01-01T00:02:00Z"),
      padding: bigPayload,
    });

    const entries = await offlineQueue.readAll();
    const ids = entries.map((e) => e.line.attempt_id);
    expect(ids).not.toContain("old");
    expect(ids).toContain("new");
  });

  test("getTotalBytes tracks usage", async () => {
    expect(offlineQueue.getTotalBytes()).toBe(0);
    await offlineQueue.enqueue(makeLine("a1", "2026-01-01T00:00:00Z"));
    expect(offlineQueue.getTotalBytes()).toBeGreaterThan(0);
  });

  test("rejects evaluate endpoint lines", async () => {
    const line = {
      ...makeLine("a1", "2026-01-01T00:00:00Z"),
      endpoint: "/review/production/evaluate",
      evaluation_id: "eval-123",
    };
    await expect(offlineQueue.enqueue(line)).rejects.toThrow(/record/);
  });
});
