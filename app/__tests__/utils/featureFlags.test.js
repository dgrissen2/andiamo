import { isEnabled, getAll, _setFlag, _resetAll } from "../../utils/featureFlags";

afterEach(() => {
  _resetAll();
});

describe("featureFlags", () => {
  test("shipped milestone flags are enabled", () => {
    expect(isEnabled("PRODUCTION_RECORD_ENABLED")).toBe(true);
    expect(isEnabled("ANCHOR_SESSION_ENABLED")).toBe(true);
  });

  test("future milestone flags default to false", () => {
    expect(isEnabled("LLM_EVALUATION_ENABLED")).toBe(false);
    expect(isEnabled("DAILY_REVIEW_HYBRID_ENABLED")).toBe(false);
    expect(isEnabled("CLUSTER_PRECOMPUTE_ENABLED")).toBe(false);
  });

  test("scenario production is enabled for overdue review clusters", () => {
    expect(isEnabled("SCENARIO_PRODUCTION_ENABLED")).toBe(true);
  });

  test("Reading Boost gate is enabled for new scenario clusters", () => {
    expect(isEnabled("READING_BOOST_ENABLED")).toBe(true);
    expect(isEnabled("READING_BOOST_GATE_AVAILABLE")).toBe(true);
  });

  test("isEnabled returns true after _setFlag", () => {
    _setFlag("PRODUCTION_RECORD_ENABLED", true);
    expect(isEnabled("PRODUCTION_RECORD_ENABLED")).toBe(true);
  });

  test("_resetAll restores default flags", () => {
    _setFlag("PRODUCTION_RECORD_ENABLED", false);
    _setFlag("SCENARIO_PRODUCTION_ENABLED", false);
    _resetAll();
    expect(isEnabled("PRODUCTION_RECORD_ENABLED")).toBe(true);
    expect(isEnabled("SCENARIO_PRODUCTION_ENABLED")).toBe(true);
    expect(isEnabled("READING_BOOST_ENABLED")).toBe(true);
    expect(isEnabled("READING_BOOST_GATE_AVAILABLE")).toBe(true);
    expect(isEnabled("DAILY_REVIEW_HYBRID_ENABLED")).toBe(false);
  });

  test("isEnabled returns false for unknown flag", () => {
    expect(isEnabled("NONEXISTENT_FLAG")).toBe(false);
  });
});
