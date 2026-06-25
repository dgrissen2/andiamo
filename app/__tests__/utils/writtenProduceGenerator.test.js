import {
  buildWrittenProduceExercises,
  normalizeProduceAnswer,
  reviewedVerbWords,
} from "../../utils/writtenProduceGenerator";

const reviewed = (canonical_key, translation, extra = {}) => ({
  canonical_key,
  translation,
  review_count: 2,
  b1_metadata: { b1_category: "daily_routine", priority: "B1_CORE" },
  ...extra,
});

describe("written produce generator", () => {
  test("uses only previously reviewed verbs", () => {
    const words = [
      reviewed("parlare", "to speak"),
      reviewed("amare", "to love", { review_count: 0 }),
      reviewed("casa", "house"),
    ];

    expect(reviewedVerbWords(words).map((word) => word.canonical_key)).toEqual([
      "parlare",
    ]);
  });

  test("creates three consecutive sentences per selected word", () => {
    const words = [
      reviewed("parlare", "to speak"),
      reviewed("amare", "to love"),
      reviewed("mangiare", "to eat"),
    ];

    const result = buildWrittenProduceExercises(words, {
      batchSize: 10,
      categories: [],
      tenses: ["presente", "passato prossimo", "imperfetto"],
    });

    expect(result.diagnostics.selectedWordCount).toBe(3);
    expect(result.exercises).toHaveLength(9);
    expect(result.exercises.slice(0, 3).map((exercise) => exercise.canonical_key))
      .toEqual(["parlare", "parlare", "parlare"]);
    expect(result.exercises.slice(0, 3).map((exercise) => exercise.tense))
      .toEqual(["presente", "passato prossimo", "imperfetto"]);
  });

  test("prioritizes preposition patterns to satisfy the 30 percent target", () => {
    const words = [
      reviewed("parlare", "to speak"),
      reviewed("pensare", "to think"),
      reviewed("giocare", "to play"),
      reviewed("amare", "to love"),
    ];

    const result = buildWrittenProduceExercises(words, {
      batchSize: 10,
      categories: [],
      tenses: ["presente"],
    });

    expect(result.diagnostics.prepositionSentenceFraction).toBeGreaterThanOrEqual(0.3);
    expect(result.exercises[0].hasPrepSlot).toBe(true);
    expect(result.exercises[0].prepOptions.length).toBeGreaterThan(1);
  });

  test("filters by B1 priority when priority metadata is available", () => {
    const words = [
      reviewed("parlare", "to speak"),
      reviewed("pensare", "to think", {
        b1_metadata: { b1_category: "daily_routine", priority: "B1_NA" },
      }),
    ];

    const result = buildWrittenProduceExercises(words, {
      b1Priorities: ["B1_NA"],
      batchSize: 10,
      categories: [],
      tenses: ["presente"],
    });

    expect(result.diagnostics.selectedWordCount).toBe(1);
    expect(new Set(result.exercises.map((exercise) => exercise.canonical_key))).toEqual(
      new Set(["pensare"])
    );
  });

  test("keeps legacy words when no B1 priority metadata is available", () => {
    const words = [
      reviewed("parlare", "to speak", { b1_metadata: undefined }),
      reviewed("pensare", "to think", { b1_metadata: undefined }),
    ];

    const result = buildWrittenProduceExercises(words, {
      b1Priorities: ["B1_NA"],
      batchSize: 10,
      categories: [],
      tenses: ["presente"],
    });

    expect(result.diagnostics.selectedWordCount).toBe(2);
    expect(new Set(result.exercises.map((exercise) => exercise.canonical_key))).toEqual(
      new Set(["parlare", "pensare"])
    );
  });

  test("answer normalization accepts missing accent marks", () => {
    expect(normalizeProduceAnswer("andrò")).toBe(normalizeProduceAnswer("andro"));
    expect(normalizeProduceAnswer("È andato.")).toBe(normalizeProduceAnswer("e andato"));
  });
});
