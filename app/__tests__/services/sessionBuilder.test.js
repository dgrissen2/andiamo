import { buildSession } from "../../services/sessionBuilder";

const FIXED_NOW = Date.parse("2026-05-04T10:00:00Z");

function _word(key, b1Category, overrides = {}) {
  return {
    key,
    b1_category: b1Category,
    next_due_at: "2026-05-01T10:00:00Z",
    production_status: "weak",
    production_srs: { consecutive_correct: 0 },
    ...overrides,
  };
}

describe("buildSession", () => {
  test("empty due → empty session", () => {
    expect(buildSession([])).toEqual([]);
    expect(buildSession(null)).toEqual([]);
  });

  test("single uncategorized word → just word item", () => {
    const items = buildSession([_word("a")], { nowMs: FIXED_NOW });
    expect(items).toHaveLength(1);
    expect(items[0].type).toBe("word");
    expect(items[0].payload.key).toBe("a");
  });

  test("review cluster → cluster_intro + words + scenario", () => {
    const words = [_word("a", "travel"), _word("b", "travel")];
    const log = [
      { event: "record", user_id: "u1", key: "a" }, // user has seen this cluster
    ];
    const items = buildSession(words, {
      nowMs: FIXED_NOW,
      attemptsLog: log,
      userId: "u1",
    });
    expect(items[0].type).toBe("cluster_intro");
    expect(items[items.length - 1].type).toBe("scenario");
    const wordItems = items.filter((i) => i.type === "word");
    expect(wordItems.map((i) => i.payload.key).sort()).toEqual(["a", "b"]);
  });

  test("larger category groups are split into 2-3 word production clusters", () => {
    const words = [
      _word("a", "food"),
      _word("b", "food"),
      _word("c", "food"),
      _word("d", "food"),
      _word("e", "food"),
    ];
    const items = buildSession(words, {
      nowMs: FIXED_NOW,
      attemptsLog: [{ event: "record", user_id: "u1", key: "a" }],
      userId: "u1",
    });
    const clusters = items.filter((i) => i.type === "cluster_intro");
    expect(clusters.map((i) => i.payload.target_words.length)).toEqual([3, 2]);
  });

  test("overdue weak cluster is treated as review cluster without attempts log", () => {
    const words = [_word("a", "travel"), _word("b", "travel")];
    const items = buildSession(words, {
      nowMs: FIXED_NOW,
      attemptsLog: [],
      userId: "u1",
    });
    expect(items[0].type).toBe("cluster_intro");
    expect(items.some((i) => i.type === "scenario")).toBe(true);
  });

  test("scenario flag can keep related words grouped without scenario card", () => {
    const words = [_word("a", "travel"), _word("b", "travel")];
    const items = buildSession(words, {
      nowMs: FIXED_NOW,
      scenarioProductionEnabled: false,
    });
    expect(items[0].type).toBe("cluster_intro");
    expect(items.some((i) => i.type === "scenario")).toBe(false);
  });

  test("new cluster without F gate → no cluster intro", () => {
    const words = [
      _word("x", "travel", { production_status: "new" }),
      _word("y", "travel", { production_status: "new" }),
    ];
    const items = buildSession(words, {
      nowMs: FIXED_NOW,
      attemptsLog: [],
      userId: "u1",
      readingBoostGateAvailable: false,
    });
    const introCount = items.filter((i) => i.type === "cluster_intro").length;
    expect(introCount).toBe(0);
    const wordItems = items.filter((i) => i.type === "word");
    expect(wordItems).toHaveLength(2);
  });

  test("new cluster WITH F gate → cluster intro shown", () => {
    const words = [
      _word("x", "travel", { production_status: "new" }),
      _word("y", "travel", { production_status: "new" }),
    ];
    const items = buildSession(words, {
      nowMs: FIXED_NOW,
      attemptsLog: [],
      userId: "u1",
      readingBoostGateAvailable: true,
    });
    expect(items[0].type).toBe("cluster_intro");
  });

  test("respects targetLength", () => {
    const words = Array.from({ length: 20 }, (_, i) => _word(`w${i}`));
    const items = buildSession(words, { nowMs: FIXED_NOW, targetLength: 5 });
    expect(items.length).toBeLessThanOrEqual(10); // 2x targetLength cap
  });

  test("singletons not in any cluster still get scheduled", () => {
    const words = [
      _word("alone", null),
      _word("a", "travel"),
      _word("b", "travel"),
    ];
    const log = [{ event: "record", user_id: "u1", key: "a" }];
    const items = buildSession(words, {
      nowMs: FIXED_NOW,
      attemptsLog: log,
      userId: "u1",
    });
    const wordKeys = items.filter((i) => i.type === "word").map((i) => i.payload.key);
    expect(wordKeys).toContain("alone");
  });
});
