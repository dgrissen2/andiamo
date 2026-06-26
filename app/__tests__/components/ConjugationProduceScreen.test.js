import React from "react";
import renderer, { act } from "react-test-renderer";
import { Text, TextInput } from "react-native";
import ConjugationProduceScreen from "../../components/produce/ConjugationProduceScreen";
import { useReviewSettings } from "../../contexts/ReviewSettingsContext";
import { getConjugationProduce } from "../../services/productionService";

jest.mock("../../contexts/ReviewSettingsContext", () => ({
  useReviewSettings: jest.fn(),
}));

jest.mock("../../services/productionService", () => ({
  getConjugationProduce: jest.fn(),
}));

async function flush() {
  await act(async () => {
    await Promise.resolve();
    await Promise.resolve();
  });
}

function flattenText(value) {
  if (Array.isArray(value)) {
    return value.map(flattenText).join("");
  }
  if (typeof value === "string" || typeof value === "number") {
    return String(value);
  }
  if (React.isValidElement(value)) {
    return flattenText(value.props.children);
  }
  return "";
}

function textValues(tree) {
  return tree.root.findAllByType(Text).map((node) => flattenText(node.props.children));
}

describe("ConjugationProduceScreen", () => {
  beforeEach(() => {
    jest.clearAllMocks();
    useReviewSettings.mockReturnValue({
      b1Priorities: ["B1_CORE", "B1_PLUS"],
      settingsReady: true,
      tenses: ["passato prossimo", "imperativo", "futuro semplice"],
    });
    getConjugationProduce.mockResolvedValue({
      verbs: [{
        cards: [{
          id: "card-1",
          infinitive: "accorrere",
          tense: "passato prossimo",
          person: "loro",
          answer: "loro sono accorsi bene ogni settimana",
          answer_translation: "accorrere · passato prossimo · loro · do it well every week",
          expected: "sono accorsi",
          accepted_forms: ["sono accorsi"],
        }],
      }],
    });
  });

  test("filters unsupported tenses and passes active B1 priorities", async () => {
    useReviewSettings.mockReturnValue({
      b1Priorities: ["B1_NA"],
      settingsReady: true,
      tenses: ["imperativo", "passato prossimo", "futuro semplice"],
    });

    let tree;
    await act(async () => {
      tree = renderer.create(<ConjugationProduceScreen />);
    });
    await flush();

    expect(getConjugationProduce).toHaveBeenCalledWith({
      b1Priorities: ["B1_NA"],
      tenses: ["passato prossimo", "futuro semplice"],
      verbCount: 8,
    });
    const renderedText = textValues(tree);
    expect(renderedText).toEqual(expect.arrayContaining([
      "accorrere · passato prossimo · loro",
      "loro _____ bene ogni settimana",
      "\"do it well every week\"",
      "Check",
    ]));
    expect(renderedText).not.toEqual(expect.arrayContaining([
      "Verb",
      "Tense",
      "Person",
      "\"accorrere · passato prossimo · loro · do it well every week\"",
    ]));
  });

  test("checks only the typed conjugated form", async () => {
    let tree;
    await act(async () => {
      tree = renderer.create(<ConjugationProduceScreen />);
    });
    await flush();

    const input = tree.root.findByType(TextInput);
    await act(async () => {
      input.props.onChangeText("sono accorsi");
    });
    await act(async () => {
      input.props.onSubmitEditing();
    });
    await flush();

    expect(textValues(tree)).toEqual(expect.arrayContaining([
      "sono accorsi",
      "Finish",
    ]));
  });

  test("does not point invalid tense errors at Review Settings", async () => {
    getConjugationProduce.mockRejectedValue({ code: "invalid_tenses" });

    let tree;
    await act(async () => {
      tree = renderer.create(<ConjugationProduceScreen />);
    });
    await flush();

    const renderedText = textValues(tree);
    expect(renderedText).toContain("Nothing to conjugate");
    expect(renderedText).toContain("Choose 2 to 5 supported tenses for conjugation practice.");
    expect(renderedText.join(" ")).not.toContain("Review Settings");
  });

  test("shows supported tense guidance instead of fetching all-unsupported tenses", async () => {
    useReviewSettings.mockReturnValue({
      b1Priorities: ["B1_CORE", "B1_PLUS"],
      settingsReady: true,
      tenses: ["imperativo", "congiuntivo presente"],
    });

    let tree;
    await act(async () => {
      tree = renderer.create(<ConjugationProduceScreen />);
    });
    await flush();

    expect(getConjugationProduce).not.toHaveBeenCalled();
    expect(textValues(tree)).toContain("Nothing to conjugate");
    expect(textValues(tree)).toContain(
      "Turn on presente, passato prossimo, imperfetto, futuro semplice, " +
      "trapassato prossimo, or condizionale presente for this drill."
    );
  });
});
