import { scoreWord, rankWords } from "../../services/sessionPriority";

const FIXED_NOW = Date.parse("2026-05-04T10:00:00Z");

function _word(overrides = {}) {
  return {
    key: "parlare",
    next_due_at: "2026-05-01T10:00:00Z",
    production_status: "weak",
    production_srs: { consecutive_correct: 0 },
    cluster_id: null,
    b1_category: null,
    ...overrides,
  };
}

describe("scoreWord", () => {
  test("more overdue → lower (better) score", () => {
    const recent = _word({ next_due_at: "2026-05-03T10:00:00Z" });
    const old = _word({ next_due_at: "2026-04-01T10:00:00Z" });
    expect(scoreWord(old, { nowMs: FIXED_NOW })).toBeLessThan(
      scoreWord(recent, { nowMs: FIXED_NOW })
    );
  });

  test("not yet due → positive penalty (deprioritized)", () => {
    const future = _word({ next_due_at: "2026-06-01T10:00:00Z" });
    expect(scoreWord(future, { nowMs: FIXED_NOW })).toBeGreaterThan(0);
  });

  test("higher consecutive_correct → higher (worse) score", () => {
    const weak = _word({ production_srs: { consecutive_correct: 0 } });
    const strong = _word({ production_srs: { consecutive_correct: 3 } });
    expect(scoreWord(weak, { nowMs: FIXED_NOW })).toBeLessThan(
      scoreWord(strong, { nowMs: FIXED_NOW })
    );
  });

  test("recently seen → penalty", () => {
    const recentlySeenKeys = new Set(["parlare"]);
    const seen = scoreWord(_word(), { nowMs: FIXED_NOW, recentlySeenKeys });
    const fresh = scoreWord(_word(), { nowMs: FIXED_NOW });
    expect(seen).toBeGreaterThan(fresh);
  });

  test("ripcorded → strong penalty", () => {
    const ripcordedKeys = new Set(["parlare"]);
    const rip = scoreWord(_word(), { nowMs: FIXED_NOW, ripcordedKeys });
    const fresh = scoreWord(_word(), { nowMs: FIXED_NOW });
    expect(rip - fresh).toBeGreaterThan(0.5);
  });

  test("missing production_status → novelty bonus", () => {
    const novel = _word({ production_status: "missing" });
    const seen = _word({ production_status: "weak" });
    expect(scoreWord(novel, { nowMs: FIXED_NOW })).toBeLessThan(
      scoreWord(seen, { nowMs: FIXED_NOW })
    );
  });

  test("cluster overdue → bonus", () => {
    const w = _word({ cluster_id: "c1" });
    const overdueClusterIds = new Set(["c1"]);
    const bonus = scoreWord(w, { nowMs: FIXED_NOW, overdueClusterIds });
    const noBonus = scoreWord(w, { nowMs: FIXED_NOW });
    expect(bonus).toBeLessThan(noBonus);
  });

  test("session_load penalty grows with cluster count", () => {
    const w = _word({ cluster_id: "c1" });
    const load1 = scoreWord(w, { nowMs: FIXED_NOW, clusterCounts: { c1: 1 } });
    const load3 = scoreWord(w, { nowMs: FIXED_NOW, clusterCounts: { c1: 3 } });
    expect(load3).toBeGreaterThan(load1);
  });

  test("fatigue boosts weak cards back when fatigueLevel > 0.5", () => {
    const weak = _word({ production_srs: { consecutive_correct: 0 } });
    const noFatigue = scoreWord(weak, { nowMs: FIXED_NOW, fatigueLevel: 0 });
    const highFatigue = scoreWord(weak, { nowMs: FIXED_NOW, fatigueLevel: 0.8 });
    expect(highFatigue).toBeGreaterThan(noFatigue);
  });

  test("null/undefined word → Infinity", () => {
    expect(scoreWord(null)).toBe(Infinity);
    expect(scoreWord(undefined)).toBe(Infinity);
  });
});

describe("rankWords", () => {
  test("returns words sorted by score ascending", () => {
    const words = [
      _word({ key: "a", next_due_at: "2026-05-04T09:00:00Z" }), // not yet due
      _word({ key: "b", next_due_at: "2026-04-01T10:00:00Z" }), // very overdue
      _word({ key: "c", next_due_at: "2026-05-03T10:00:00Z" }), // 1d overdue
    ];
    const ranked = rankWords(words, { nowMs: FIXED_NOW });
    expect(ranked[0].key).toBe("b");
    expect(ranked[ranked.length - 1].key).toBe("a");
  });
});
