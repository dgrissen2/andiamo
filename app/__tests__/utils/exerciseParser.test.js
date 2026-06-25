import {
  parseExercises,
  parseProductionDrill,
  isValidDrillType,
  PRODUCTION_DRILL_TYPES,
} from "../../utils/exerciseParser";

describe("parseExercises", () => {
  test("parses inline riordina la frase prompts as reorder exercises", () => {
    const exercises = parseExercises(
      [
        "## Esercizio 4: Riordina la Frase",
        "",
        "1. Riordina la frase: domani / andiamo / al / mercato",
      ].join("\n"),
      [
        "## Esercizio 4: Riordina la Frase",
        "",
        "1. Domani andiamo al mercato.",
      ].join("\n")
    );

    expect(exercises[0].questions[0]).toMatchObject({
      type: "reorder",
      text: "domani / andiamo / al / mercato",
      answer: "Domani andiamo al mercato.",
    });
  });

  test("parses numbered fill-in-the-blank questions as fill blanks", () => {
    const exercises = parseExercises(
      [
        "## Esercizio 2: Vocabolario e Grammatica",
        "",
        "1. Marco _____ (andare) al mercato ieri.",
        "   Hint: tense: passato prossimo · person: lui",
      ].join("\n"),
      [
        "## Esercizio 2: Vocabolario e Grammatica",
        "",
        "1. è andato",
      ].join("\n")
    );

    expect(exercises[0].questions[0]).toMatchObject({
      type: "fill-blank",
      text: "Marco _____ (andare) al mercato ieri.",
      hint: "tense: passato prossimo · person: lui",
    });
  });
});

describe("PRODUCTION_DRILL_TYPES", () => {
  test("has exactly 7 types", () => {
    expect(PRODUCTION_DRILL_TYPES).toHaveLength(7);
  });

  test("includes all spec types", () => {
    const expected = [
      "anchor_recall",
      "cloze",
      "paraphrase",
      "variation",
      "guided_cluster_production",
      "scenario_production",
      "rescue_rearrange",
    ];
    expected.forEach((t) => {
      expect(PRODUCTION_DRILL_TYPES).toContain(t);
    });
  });

  test("does NOT include fast_phrase as a top-level type", () => {
    expect(PRODUCTION_DRILL_TYPES).not.toContain("fast_phrase");
  });
});

describe("isValidDrillType", () => {
  test("returns true for valid types", () => {
    expect(isValidDrillType("anchor_recall")).toBe(true);
    expect(isValidDrillType("cloze")).toBe(true);
  });

  test("returns false for invalid types", () => {
    expect(isValidDrillType("fast_phrase")).toBe(false);
    expect(isValidDrillType("bogus")).toBe(false);
  });
});

describe("parseProductionDrill", () => {
  test("returns null for null input", () => {
    expect(parseProductionDrill(null)).toBeNull();
  });

  test("returns null for missing type", () => {
    expect(parseProductionDrill({ key: "parlare" })).toBeNull();
  });

  test("returns null for invalid type", () => {
    expect(parseProductionDrill({ type: "fast_phrase" })).toBeNull();
  });

  test("parses anchor_recall", () => {
    const result = parseProductionDrill({
      type: "anchor_recall",
      key: "parlare",
      translation: "to speak",
      anchor_sentence: { it: "Parlo italiano", en: "I speak Italian" },
    });
    expect(result.type).toBe("anchor_recall");
    expect(result.key).toBe("parlare");
    expect(result.translation).toBe("to speak");
    expect(result.anchor_sentence.it).toBe("Parlo italiano");
  });

  test("parses cloze (regular)", () => {
    const result = parseProductionDrill({
      type: "cloze",
      key: "mangiare",
      sentence: "Voglio ___ la pasta",
      target_word: "mangiare",
    });
    expect(result.type).toBe("cloze");
    expect(result.target_word).toBe("mangiare");
    expect(result.subtype).toBeUndefined();
  });

  test("parses cloze with fast_phrase subtype", () => {
    const result = parseProductionDrill({
      type: "cloze",
      subtype: "fast_phrase",
      key: "mi piace",
      target_word: "piace",
      target_phrase: "mi piace molto",
    });
    expect(result.type).toBe("cloze");
    expect(result.subtype).toBe("fast_phrase");
    expect(result.target_phrase).toBe("mi piace molto");
    expect(result.target_word).toBe("piace");
  });

  test("parses paraphrase", () => {
    const result = parseProductionDrill({
      type: "paraphrase",
      key: "rimandare",
      source_sentence: "Possiamo rimandare a domani?",
    });
    expect(result.type).toBe("paraphrase");
    expect(result.source_sentence).toBe("Possiamo rimandare a domani?");
  });

  test("parses variation", () => {
    const result = parseProductionDrill({
      type: "variation",
      key: "parlare",
      source_sentence: "Parlo italiano",
    });
    expect(result.type).toBe("variation");
    expect(result.source_sentence).toBe("Parlo italiano");
  });

  test("parses guided_cluster_production", () => {
    const result = parseProductionDrill({
      type: "guided_cluster_production",
      cluster_id: "food_cluster_1",
      words: ["mangiare", "bere", "cucinare"],
    });
    expect(result.type).toBe("guided_cluster_production");
    expect(result.cluster_id).toBe("food_cluster_1");
    expect(result.words).toEqual(["mangiare", "bere", "cucinare"]);
  });

  test("parses scenario_production", () => {
    const result = parseProductionDrill({
      type: "scenario_production",
      scenario: "ordering at a restaurant",
      role: "customer",
    });
    expect(result.type).toBe("scenario_production");
    expect(result.scenario).toBe("ordering at a restaurant");
    expect(result.role).toBe("customer");
  });

  test("parses rescue_rearrange", () => {
    const result = parseProductionDrill({
      type: "rescue_rearrange",
      fragments: ["a domani", "possiamo", "rimandare"],
      correct_order: ["possiamo", "rimandare", "a domani"],
    });
    expect(result.type).toBe("rescue_rearrange");
    expect(result.fragments).toEqual(["a domani", "possiamo", "rimandare"]);
    expect(result.correct_order).toEqual([
      "possiamo",
      "rimandare",
      "a domani",
    ]);
  });

  test("defaults difficulty to medium", () => {
    const result = parseProductionDrill({
      type: "anchor_recall",
      key: "test",
    });
    expect(result.difficulty).toBe("medium");
  });

  test("preserves provided difficulty", () => {
    const result = parseProductionDrill({
      type: "anchor_recall",
      key: "test",
      difficulty: "hard",
    });
    expect(result.difficulty).toBe("hard");
  });
});
