import {
  createSessionState,
  recordAttempt,
  shouldEndSession,
  getFatigueLevel,
  selectDrillType,
  getSessionStats,
  MAX_ATTEMPTS_PER_SESSION,
  FATIGUE_RAMP_START,
  STAGE_THRESHOLDS,
} from "../../utils/sessionFatigue";

describe("createSessionState", () => {
  test("returns initial state", () => {
    const state = createSessionState();
    expect(state.attemptCount).toBe(0);
    expect(state.againCount).toBe(0);
    expect(state.consecutiveAgain).toBe(0);
    expect(state.stage).toBe("warm_up");
    expect(state.keysAttempted.size).toBe(0);
  });
});

describe("recordAttempt", () => {
  test("increments attempt count", () => {
    let state = createSessionState();
    state = recordAttempt(state, { key: "parlare", grade: "correct", drillType: "anchor_recall" });
    expect(state.attemptCount).toBe(1);
  });

  test("tracks again count and consecutive agains", () => {
    let state = createSessionState();
    state = recordAttempt(state, { key: "parlare", grade: "again", drillType: "anchor_recall" });
    expect(state.againCount).toBe(1);
    expect(state.consecutiveAgain).toBe(1);

    state = recordAttempt(state, { key: "parlare", grade: "again", drillType: "anchor_recall" });
    expect(state.consecutiveAgain).toBe(2);

    state = recordAttempt(state, { key: "parlare", grade: "correct", drillType: "anchor_recall" });
    expect(state.consecutiveAgain).toBe(0);
    expect(state.againCount).toBe(2);
  });

  test("tracks unique keys", () => {
    let state = createSessionState();
    state = recordAttempt(state, { key: "parlare", grade: "correct", drillType: "cloze" });
    state = recordAttempt(state, { key: "parlare", grade: "correct", drillType: "cloze" });
    state = recordAttempt(state, { key: "mangiare", grade: "correct", drillType: "cloze" });
    expect(state.keysAttempted.size).toBe(2);
  });

  test("transitions stages correctly", () => {
    let state = createSessionState();
    for (let i = 0; i < STAGE_THRESHOLDS.warm_up; i++) {
      state = recordAttempt(state, { key: `w${i}`, grade: "correct", drillType: "anchor_recall" });
    }
    expect(state.stage).toBe("warm_up");

    state = recordAttempt(state, { key: "w6", grade: "correct", drillType: "cloze" });
    expect(state.stage).toBe("core");

    while (state.attemptCount < STAGE_THRESHOLDS.core) {
      state = recordAttempt(state, { key: "w", grade: "correct", drillType: "cloze" });
    }

    state = recordAttempt(state, { key: "w", grade: "correct", drillType: "cloze" });
    expect(state.stage).toBe("cool_down");
  });
});

describe("shouldEndSession", () => {
  test("ends at max attempts", () => {
    let state = createSessionState();
    for (let i = 0; i < MAX_ATTEMPTS_PER_SESSION; i++) {
      state = recordAttempt(state, { key: `w${i}`, grade: "correct", drillType: "anchor_recall" });
    }
    expect(shouldEndSession(state)).toBe(true);
  });

  test("ends on 3 consecutive agains after 5 attempts", () => {
    let state = createSessionState();
    for (let i = 0; i < 5; i++) {
      state = recordAttempt(state, { key: `w${i}`, grade: "correct", drillType: "anchor_recall" });
    }
    for (let i = 0; i < 3; i++) {
      state = recordAttempt(state, { key: "w", grade: "again", drillType: "anchor_recall" });
    }
    expect(shouldEndSession(state)).toBe(true);
  });

  test("does not end on 3 consecutive agains before 5 attempts", () => {
    let state = createSessionState();
    for (let i = 0; i < 3; i++) {
      state = recordAttempt(state, { key: "w", grade: "again", drillType: "anchor_recall" });
    }
    expect(shouldEndSession(state)).toBe(false);
  });

  test("does not end mid-session", () => {
    let state = createSessionState();
    for (let i = 0; i < 10; i++) {
      state = recordAttempt(state, { key: `w${i}`, grade: "correct", drillType: "anchor_recall" });
    }
    expect(shouldEndSession(state)).toBe(false);
  });
});

describe("getFatigueLevel", () => {
  test("zero before ramp start", () => {
    let state = createSessionState();
    for (let i = 0; i < FATIGUE_RAMP_START - 1; i++) {
      state = recordAttempt(state, { key: "w", grade: "correct", drillType: "anchor_recall" });
    }
    expect(getFatigueLevel(state)).toBe(0);
  });

  test("increases after ramp start", () => {
    let state = createSessionState();
    for (let i = 0; i < FATIGUE_RAMP_START + 5; i++) {
      state = recordAttempt(state, { key: "w", grade: "correct", drillType: "anchor_recall" });
    }
    expect(getFatigueLevel(state)).toBeGreaterThan(0);
    expect(getFatigueLevel(state)).toBeLessThanOrEqual(1);
  });

  test("maxes at 1", () => {
    let state = createSessionState();
    for (let i = 0; i < MAX_ATTEMPTS_PER_SESSION; i++) {
      state = recordAttempt(state, { key: "w", grade: "correct", drillType: "anchor_recall" });
    }
    expect(getFatigueLevel(state)).toBe(1);
  });
});

describe("selectDrillType", () => {
  test("returns null for empty list", () => {
    expect(selectDrillType(createSessionState(), [])).toBeNull();
  });

  test("returns sole option", () => {
    expect(selectDrillType(createSessionState(), ["cloze"])).toBe("cloze");
  });

  test("avoids repeating last drill type when possible", () => {
    let state = createSessionState();
    state = recordAttempt(state, { key: "w", grade: "correct", drillType: "anchor_recall" });
    const results = new Set();
    for (let i = 0; i < 50; i++) {
      results.add(selectDrillType(state, ["anchor_recall", "cloze"]));
    }
    expect(results.has("cloze")).toBe(true);
  });

  test("prefers easy types during warm_up", () => {
    const state = createSessionState();
    const results = [];
    for (let i = 0; i < 20; i++) {
      results.push(selectDrillType(state, ["anchor_recall", "cloze", "scenario_production"]));
    }
    const easyCount = results.filter((r) => r === "anchor_recall" || r === "cloze").length;
    expect(easyCount).toBeGreaterThan(results.length * 0.5);
  });
});

describe("getSessionStats", () => {
  test("returns stats object", () => {
    let state = createSessionState();
    state = recordAttempt(state, { key: "parlare", grade: "correct", drillType: "anchor_recall" });
    state = recordAttempt(state, { key: "mangiare", grade: "again", drillType: "cloze" });

    const stats = getSessionStats(state);
    expect(stats.attemptCount).toBe(2);
    expect(stats.againCount).toBe(1);
    expect(stats.uniqueKeys).toBe(2);
    expect(stats.accuracyRate).toBe(0.5);
    expect(stats.stage).toBe("warm_up");
    expect(stats.elapsedMs).toBeGreaterThanOrEqual(0);
  });
});

describe("latency tracking (C.2)", () => {
  const { setBaseline, LATENCY_WINDOW, LATENCY_FATIGUE_BOOST } = require("../../utils/sessionFatigue");

  test("filters null, zero, negative, NaN latencies", () => {
    let state = createSessionState();
    state = recordAttempt(state, { key: "a", grade: "correct", drillType: "anchor_recall", latencyMs: null });
    state = recordAttempt(state, { key: "b", grade: "correct", drillType: "anchor_recall", latencyMs: 0 });
    state = recordAttempt(state, { key: "c", grade: "correct", drillType: "anchor_recall", latencyMs: -50 });
    state = recordAttempt(state, { key: "d", grade: "correct", drillType: "anchor_recall", latencyMs: NaN });
    state = recordAttempt(state, { key: "e", grade: "correct", drillType: "anchor_recall", latencyMs: undefined });
    expect(state.latencies.length).toBe(0);
  });

  test("retains last N valid latencies (rolling window)", () => {
    let state = createSessionState();
    for (let i = 0; i < LATENCY_WINDOW + 3; i++) {
      state = recordAttempt(state, {
        key: `k${i}`,
        grade: "correct",
        drillType: "anchor_recall",
        latencyMs: 1000 + i,
      });
    }
    expect(state.latencies.length).toBe(LATENCY_WINDOW);
    // Should be the last LATENCY_WINDOW values (not the first)
    expect(state.latencies[0]).toBeGreaterThan(1000);
  });

  test("setBaseline ignores invalid baselines", () => {
    let state = createSessionState();
    state = setBaseline(state, null);
    expect(state.baselineMs).toBeNull();
    state = setBaseline(state, 0);
    expect(state.baselineMs).toBeNull();
    state = setBaseline(state, -100);
    expect(state.baselineMs).toBeNull();
    state = setBaseline(state, 2500);
    expect(state.baselineMs).toBe(2500);
  });

  test("getFatigueLevel boost when latency mean exceeds 1.5x baseline", () => {
    let state = createSessionState();
    state = setBaseline(state, 2000);
    // Three slow attempts (3000ms each) — 1.5x baseline triggers boost
    for (let i = 0; i < 3; i++) {
      state = recordAttempt(state, {
        key: `k${i}`,
        grade: "correct",
        drillType: "anchor_recall",
        latencyMs: 3500,
      });
    }
    // pre-ramp base = 0, boost applies
    expect(getFatigueLevel(state)).toBeCloseTo(LATENCY_FATIGUE_BOOST, 5);
  });

  test("getFatigueLevel no boost without baseline", () => {
    let state = createSessionState();
    for (let i = 0; i < 3; i++) {
      state = recordAttempt(state, {
        key: `k${i}`,
        grade: "correct",
        drillType: "anchor_recall",
        latencyMs: 99999,
      });
    }
    expect(getFatigueLevel(state)).toBe(0);
  });

  test("getFatigueLevel no boost with too few latencies", () => {
    let state = createSessionState();
    state = setBaseline(state, 2000);
    state = recordAttempt(state, {
      key: "k1",
      grade: "correct",
      drillType: "anchor_recall",
      latencyMs: 9999,
    });
    expect(getFatigueLevel(state)).toBe(0);
  });

  test("getFatigueLevel caps at 1 even with boost", () => {
    let state = createSessionState();
    state = setBaseline(state, 1000);
    for (let i = 0; i < MAX_ATTEMPTS_PER_SESSION; i++) {
      state = recordAttempt(state, {
        key: `k${i}`,
        grade: "correct",
        drillType: "anchor_recall",
        latencyMs: 5000,
      });
    }
    expect(getFatigueLevel(state)).toBe(1);
  });

  test("stats include latencyMean and baselineMs", () => {
    let state = createSessionState();
    state = setBaseline(state, 2000);
    state = recordAttempt(state, {
      key: "k",
      grade: "correct",
      drillType: "anchor_recall",
      latencyMs: 1500,
    });
    state = recordAttempt(state, {
      key: "k",
      grade: "correct",
      drillType: "anchor_recall",
      latencyMs: 2500,
    });
    const stats = getSessionStats(state);
    expect(stats.latencyMean).toBe(2000);
    expect(stats.baselineMs).toBe(2000);
  });
});
