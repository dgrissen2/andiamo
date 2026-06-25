import {
  evaluateAnchorRecall,
  evaluateCloze,
  evaluateFastPhrase,
  evaluate,
  normalize,
  similarity,
  mapGradeForMode,
  FUZZY_THRESHOLD,
} from "../../utils/localEvaluator";

describe("normalize", () => {
  test("lowercases and strips punctuation", () => {
    expect(normalize("Ciao, Mondo!")).toBe("ciao mondo");
  });

  test("handles accented characters via NFC", () => {
    expect(normalize("perché")).toBe("perché");
    expect(normalize("città")).toBe("città");
  });

  test("collapses whitespace", () => {
    expect(normalize("  ho   mangiato  ")).toBe("ho mangiato");
  });

  test("empty string", () => {
    expect(normalize("")).toBe("");
  });
});

describe("similarity", () => {
  test("identical strings return 1", () => {
    expect(similarity("ciao", "ciao")).toBe(1);
  });

  test("completely different strings return low score", () => {
    expect(similarity("abc", "xyz")).toBeLessThan(0.5);
  });

  test("empty strings return 1", () => {
    expect(similarity("", "")).toBe(1);
  });

  test("one empty string returns 0", () => {
    expect(similarity("abc", "")).toBe(0);
  });
});

describe("evaluateAnchorRecall", () => {
  test("exact match returns correct", () => {
    const result = evaluateAnchorRecall("Parlo italiano", "Parlo italiano");
    expect(result.correct).toBe(true);
    expect(result.grade).toBe("correct");
  });

  test("case-insensitive match returns correct", () => {
    const result = evaluateAnchorRecall("parlo italiano", "Parlo Italiano");
    expect(result.correct).toBe(true);
    expect(result.grade).toBe("correct");
  });

  test("minor typo returns needs_work", () => {
    const result = evaluateAnchorRecall("Parlo italano", "Parlo italiano");
    expect(result.correct).toBe(true);
    expect(result.grade).toBe("needs_work");
  });

  test("completely wrong returns again", () => {
    const result = evaluateAnchorRecall("Buongiorno", "Parlo italiano");
    expect(result.correct).toBe(false);
    expect(result.grade).toBe("again");
  });

  test("punctuation differences are ignored", () => {
    const result = evaluateAnchorRecall("Parlo italiano!", "Parlo italiano");
    expect(result.correct).toBe(true);
    expect(result.grade).toBe("correct");
  });

  test("accented vs unaccented — short words may fall below threshold", () => {
    const result = evaluateAnchorRecall("perche", "perché");
    // "perche" vs "perché" — 1 char diff in 6 chars = 0.833, below 0.85
    expect(result.similarity).toBeGreaterThan(0.8);
  });
});

describe("evaluateCloze", () => {
  test("exact target word match", () => {
    const result = evaluateCloze("mangiato", "mangiato");
    expect(result.correct).toBe(true);
    expect(result.grade).toBe("correct");
  });

  test("close match returns needs_work", () => {
    const result = evaluateCloze("mangiata", "mangiato");
    expect(result.correct).toBe(true);
    expect(result.grade).toBe("needs_work");
  });

  test("wrong word returns again", () => {
    const result = evaluateCloze("dormito", "mangiato");
    expect(result.correct).toBe(false);
    expect(result.grade).toBe("again");
  });
});

describe("evaluateFastPhrase", () => {
  test("exact match", () => {
    const result = evaluateFastPhrase("ho mangiato la pizza", "Ho mangiato la pizza");
    expect(result.correct).toBe(true);
    expect(result.grade).toBe("correct");
  });

  test("all chunks present but reordered", () => {
    const result = evaluateFastPhrase("la pizza ho mangiato", "ho mangiato la pizza");
    expect(result.correct).toBe(true);
  });

  test("most chunks present (3/4 = 0.75 below 0.8 threshold)", () => {
    const result = evaluateFastPhrase("ho mangiato pizza", "ho mangiato la pizza");
    // 3/4 chunks = 0.75, below the 0.8 threshold
    expect(result.correct).toBe(false);
    expect(result.similarity).toBeGreaterThan(0.7);
  });

  test("too few chunks", () => {
    const result = evaluateFastPhrase("ho", "ho mangiato la pizza");
    expect(result.correct).toBe(false);
    expect(result.grade).toBe("again");
  });

  test("empty target phrase", () => {
    const result = evaluateFastPhrase("ciao", "");
    expect(result.correct).toBe(false);
  });
});

describe("evaluate dispatcher", () => {
  test("dispatches anchor_recall", () => {
    const result = evaluate("anchor_recall", "ciao", "ciao");
    expect(result.correct).toBe(true);
  });

  test("dispatches cloze", () => {
    const result = evaluate("cloze", "mangiato", "mangiato", {
      targetWord: "mangiato",
    });
    expect(result.correct).toBe(true);
  });

  test("dispatches fast_phrase", () => {
    const result = evaluate("fast_phrase", "ho mangiato", "ho mangiato");
    expect(result.correct).toBe(true);
  });

  test("null input returns again", () => {
    const result = evaluate("anchor_recall", null, "ciao");
    expect(result.correct).toBe(false);
    expect(result.grade).toBe("again");
  });

  test("null target returns again", () => {
    const result = evaluate("anchor_recall", "ciao", null);
    expect(result.correct).toBe(false);
  });
});

describe("mapGradeForMode", () => {
  test("text mode passes grades through", () => {
    expect(mapGradeForMode("correct", "text")).toBe("correct");
    expect(mapGradeForMode("needs_work", "text")).toBe("needs_work");
    expect(mapGradeForMode("again", "text")).toBe("again");
  });

  test("voice mode maps to voice grades", () => {
    expect(mapGradeForMode("correct", "voice")).toBe("good");
    expect(mapGradeForMode("needs_work", "voice")).toBe("slow");
    expect(mapGradeForMode("again", "voice")).toBe("again");
  });
});
