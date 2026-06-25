import { computeClusterMaturity, pickInterleavedOrder } from "../../services/interleaving";

const cluster = {
  cluster_id: "c1",
  target_words: ["andare", "venire"],
};

describe("computeClusterMaturity", () => {
  test("empty log → maturity 0", () => {
    const m = computeClusterMaturity(cluster, []);
    expect(m.consecutive_correct).toBe(0);
    expect(m.maturity).toBe(0);
    expect(m.size).toBe(2);
  });

  test("single correct on one word → low maturity", () => {
    const log = [{ event: "record", key: "andare", grade: "good", ts: "2026-05-01T10:00:00Z" }];
    const m = computeClusterMaturity(cluster, log);
    // min consecutive across all words = 0 (venire untouched)
    expect(m.consecutive_correct).toBe(0);
    expect(m.last_attempt_at).toBe("2026-05-01T10:00:00Z");
  });

  test("3 consecutive correct on all words → maturity 1.0", () => {
    const log = [];
    for (const k of ["andare", "venire"]) {
      for (let i = 0; i < 3; i++) {
        log.push({ event: "record", key: k, grade: "good", ts: `2026-05-0${i + 1}T10:00:00Z` });
      }
    }
    const m = computeClusterMaturity(cluster, log);
    expect(m.consecutive_correct).toBe(3);
    expect(m.maturity).toBe(1);
  });

  test("again resets consecutive count", () => {
    const log = [
      { event: "record", key: "andare", grade: "good", ts: "2026-05-01T10:00:00Z" },
      { event: "record", key: "andare", grade: "good", ts: "2026-05-02T10:00:00Z" },
      { event: "record", key: "andare", grade: "again", ts: "2026-05-03T10:00:00Z" },
      { event: "record", key: "venire", grade: "good", ts: "2026-05-01T10:00:00Z" },
    ];
    const m = computeClusterMaturity(cluster, log);
    expect(m.consecutive_correct).toBe(0); // andare reset to 0
  });

  test("evaluate events ignored", () => {
    const log = [{ event: "evaluate", key: "andare", grade: "correct", ts: "x" }];
    const m = computeClusterMaturity(cluster, log);
    expect(m.consecutive_correct).toBe(0);
  });

  test("missing/null cluster returns zeros", () => {
    expect(computeClusterMaturity(null).maturity).toBe(0);
    expect(computeClusterMaturity({}).maturity).toBe(0);
  });
});

describe("pickInterleavedOrder", () => {
  test("alternates immature and mature", () => {
    const c1 = { cluster_id: "imm1", target_words: ["a"] };
    const c2 = { cluster_id: "mat1", target_words: ["b"] };
    const log = [
      { event: "record", key: "b", grade: "good", ts: "1" },
      { event: "record", key: "b", grade: "good", ts: "2" },
      { event: "record", key: "b", grade: "good", ts: "3" },
    ];
    const order = pickInterleavedOrder([c2, c1], log);
    // immature first, mature second
    expect(order[0].cluster_id).toBe("imm1");
    expect(order[1].cluster_id).toBe("mat1");
  });

  test("preserves original order within bucket", () => {
    const c1 = { cluster_id: "i1", target_words: ["a"] };
    const c2 = { cluster_id: "i2", target_words: ["b"] };
    const order = pickInterleavedOrder([c1, c2], []);
    expect(order.map((c) => c.cluster_id)).toEqual(["i1", "i2"]);
  });
});
