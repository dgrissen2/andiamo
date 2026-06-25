import * as clustersSeen from "../../services/clustersSeen";
import * as readingBoostService from "../../services/readingBoostService";
import AsyncStorage from "@react-native-async-storage/async-storage";

const CID_A = "a".repeat(64);
const CID_B = "b".repeat(64);
const CID_C = "c".repeat(64);

beforeEach(async () => {
  await AsyncStorage.clear();
  global.fetch = jest.fn();
});

afterEach(() => {
  delete global.fetch;
});

describe("clustersSeen", () => {
  test("fetchAndCache hits server and stores locally", async () => {
    global.fetch.mockResolvedValueOnce({
      ok: true,
      json: async () => ({ clusters_seen: [CID_A, CID_B] }),
    });
    const set = await clustersSeen.fetchAndCache();
    expect(set.has(CID_A)).toBe(true);
    expect(set.has(CID_B)).toBe(true);
    const local = await clustersSeen.readLocal();
    expect(local.has(CID_A)).toBe(true);
  });

  test("fetchAndCache falls back to local on network error", async () => {
    global.fetch.mockRejectedValueOnce(new Error("offline"));
    const set = await clustersSeen.fetchAndCache();
    expect(set.size).toBe(0);
  });

  test("fetchAndCache falls back to local on 5xx", async () => {
    global.fetch.mockResolvedValueOnce({ ok: false, status: 500 });
    const set = await clustersSeen.fetchAndCache();
    expect(set.size).toBe(0);
  });

  test("isSeen returns false for empty cache", async () => {
    expect(await clustersSeen.isSeen(CID_A)).toBe(false);
  });

  test("markSeen stores locally even when fetch fails", async () => {
    global.fetch.mockRejectedValue(new Error("offline"));
    await clustersSeen.markSeen(CID_C);
    expect(await clustersSeen.isSeen(CID_C)).toBe(true);
  });

  test("markSeen is idempotent", async () => {
    global.fetch.mockResolvedValue({ ok: true, json: async () => ({}) });
    await clustersSeen.markSeen(CID_C);
    await clustersSeen.markSeen(CID_C);
    const set = await clustersSeen.readLocal();
    expect([...set]).toEqual([CID_C]);
  });

  test("markSeen calls server with correct payload", async () => {
    global.fetch.mockResolvedValue({ ok: true, json: async () => ({}) });
    await clustersSeen.markSeen(CID_C);
    expect(global.fetch).toHaveBeenCalled();
    const call = global.fetch.mock.calls[0];
    expect(call[0]).toMatch(/clusters-seen$/);
    expect(call[1].method).toBe("POST");
    const body = JSON.parse(call[1].body);
    expect(body.scenario_cluster_id).toBe(CID_C);
  });

  test("ignores empty/null scenarioClusterId", async () => {
    await clustersSeen.markSeen("");
    await clustersSeen.markSeen(null);
    expect(await clustersSeen.isSeen("")).toBe(false);
    expect(await clustersSeen.isSeen(null)).toBe(false);
  });

  test("clearLocal empties the cache", async () => {
    global.fetch.mockResolvedValue({ ok: true, json: async () => ({}) });
    await clustersSeen.markSeen(CID_A);
    await clustersSeen.clearLocal();
    expect(await clustersSeen.isSeen(CID_A)).toBe(false);
  });
});

describe("requestReadingBoost", () => {
  test("requests sync generation by default for the Produce gate", async () => {
    global.fetch.mockResolvedValueOnce({
      status: 202,
      json: async () => ({ status: "pending", scenario_cluster_id: CID_A }),
    });

    const result = await readingBoostService.requestReadingBoost({
      targetWords: ["rimandare", "comunque"],
      category: "making_plans",
      activeTenses: ["passato prossimo"],
    });

    expect(result.status).toBe(202);
    const body = JSON.parse(global.fetch.mock.calls[0][1].body);
    expect(body.sync).toBe(true);
    expect(body.target_words).toEqual(["rimandare", "comunque"]);
    expect(body.category).toBe("making_plans");
  });
});
