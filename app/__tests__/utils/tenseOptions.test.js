import {
  ALL_TENSE_LABELS,
  CONJUGATION_PRODUCE_TENSES,
  REVIEW_TENSES,
  WRITTEN_PRODUCE_TENSES,
} from "../../utils/tenseOptions";

describe("tense options", () => {
  test("uses a canonical tense superset with per-surface support", () => {
    expect(ALL_TENSE_LABELS).toEqual([
      "presente",
      "passato prossimo",
      "imperfetto",
      "futuro semplice",
      "condizionale presente",
      "trapassato prossimo",
      "imperativo",
      "congiuntivo presente",
      "congiuntivo imperfetto",
    ]);

    expect(REVIEW_TENSES).not.toContain("presente");
    expect(WRITTEN_PRODUCE_TENSES).toContain("presente");
    expect(WRITTEN_PRODUCE_TENSES).not.toContain("imperativo");
    expect(WRITTEN_PRODUCE_TENSES).not.toContain("congiuntivo imperfetto");
    expect(CONJUGATION_PRODUCE_TENSES).not.toContain("imperativo");
    expect(CONJUGATION_PRODUCE_TENSES).not.toContain("congiuntivo presente");
  });
});
