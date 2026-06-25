import React from "react";
import renderer, { act } from "react-test-renderer";
import { Alert, InputAccessoryView, Text, TextInput } from "react-native";
import AsyncStorage from "@react-native-async-storage/async-storage";
import ReviewScreen from "../../components/ReviewScreen";
import { ExercisePhase } from "../../components/review/reviewPhases";
import { ReviewSettingsProvider } from "../../contexts/ReviewSettingsContext";
import * as reviewService from "../../services/reviewService";

jest.mock("../../services/reviewService", () => ({
  getDueReviews: jest.fn(),
  recordReview: jest.fn(),
  getReviewCard: jest.fn(),
  getReviewExercises: jest.fn(),
  getReviewHint: jest.fn(),
  getSrsStats: jest.fn(),
  getSrsWords: jest.fn(),
  getSrsTags: jest.fn(),
  markB1Priority: jest.fn(),
  patchVocab: jest.fn(),
  recordMistake: jest.fn(),
  ripcordWord: jest.fn(),
}));

async function flush() {
  await act(async () => {
    for (let i = 0; i < 6; i += 1) {
      await Promise.resolve();
    }
  });
}

function renderReviewScreen() {
  return renderer.create(
    <ReviewSettingsProvider>
      <ReviewScreen isVisible />
    </ReviewSettingsProvider>
  );
}

function flattenText(value) {
  if (Array.isArray(value)) {
    return value.map(flattenText).join("");
  }
  if (typeof value === "string" || typeof value === "number") {
    return String(value);
  }
  return "";
}

function textValues(tree) {
  return tree.root.findAllByType(Text).map((node) => flattenText(node.props.children));
}

function pressText(tree, label) {
  const node = tree.root
    .findAllByType(Text)
    .find((text) => flattenText(text.props.children) === label);
  if (!node) throw new Error(`Text not found: ${label}`);
  let pressable = node.parent;
  while (pressable && typeof pressable.props.onPress !== "function") {
    pressable = pressable.parent;
  }
  if (!pressable) throw new Error(`Pressable not found for: ${label}`);
  pressable.props.onPress();
}

describe("ReviewScreen exercise design integration", () => {
  beforeEach(async () => {
    jest.clearAllMocks();
    await AsyncStorage.clear();
    jest.spyOn(Alert, "alert").mockImplementation(() => {});
    jest.spyOn(console, "warn").mockImplementation(() => {});
    jest.spyOn(Math, "random").mockReturnValue(0.9);
    reviewService.getDueReviews.mockResolvedValue({
      words: [
        {
          canonical_key: "ciao",
          translation: "hello",
          priority: "B1_CORE",
          review_count: 1,
          lookup_count: 1,
        },
      ],
      count: 1,
    });
    reviewService.getReviewCard.mockResolvedValue({
      translation: "hello",
      sample_sentence: "Ciao Marco.",
      sample_translation: "Hi Marco.",
    });
    reviewService.recordReview.mockResolvedValue({});
    reviewService.getReviewExercises.mockResolvedValue({
      exercises: [
        {
          canonical_key: "ciao",
          scrambled: ["Marco", "Ciao"],
          answer: "Ciao Marco",
          answer_translation: "Hi Marco",
        },
      ],
    });
    reviewService.getSrsStats.mockResolvedValue({
      never_reviewed: 0,
      due_now: 1,
      total_words: 1,
    });
    reviewService.getSrsTags.mockResolvedValue({ tags: [] });
  });

  afterEach(() => {
    Alert.alert.mockRestore();
    console.warn.mockRestore();
    Math.random.mockRestore();
  });

  test("exercise submit and completion actions stay wired through shared controls", async () => {
    let tree;
    await act(async () => {
      tree = renderReviewScreen();
    });
    await flush();

    await act(async () => {
      pressText(tree, "ciao");
    });
    await flush();

    await act(async () => {
      pressText(tree, "Good");
    });
    await flush();

    expect(textValues(tree)).toEqual(expect.arrayContaining([
      "Esercizio 1/1",
      "Metti le parole in ordine:",
      "Controlla",
      "Forgot this word",
    ]));
    expect(textValues(tree)).not.toContain("⌨ Nascondi tastiera");

    const input = tree.root.findByType(TextInput);
    expect(input.props.returnKeyType).toBe("done");
    expect(input.props.inputAccessoryViewID).toBe("review-answer-input-accessory");
    const accessories = tree.root.findAllByType(InputAccessoryView);
    expect(accessories).toHaveLength(1);
    expect(accessories[0].props.nativeID).toBe("review-answer-input-accessory");
    expect(textValues(tree)).toContain("Fine");

    await act(async () => {
      input.props.onChangeText("Ciao Marco");
    });

    await act(async () => {
      pressText(tree, "Controlla");
    });
    await flush();

    expect(textValues(tree)).toEqual(expect.arrayContaining([
      "Corretto!",
      "Hi Marco",
      "Risultati",
    ]));

    await act(async () => {
      pressText(tree, "Risultati");
    });
    await flush();

    expect(textValues(tree)).toEqual(expect.arrayContaining([
      "1/1",
      "esercizi completati",
      "Fine",
    ]));
  });

  test("conjugation produce cue quotes only the English phrase", async () => {
    let tree;
    await act(async () => {
      tree = renderer.create(
        <ExercisePhase
          exercises={[
            {
              canonical_key: "accorrere",
              word: "accorrere",
              infinitive: "accorrere",
              tense: "passato prossimo",
              person: "loro",
              produce_kind: "conjugation",
              scrambled: ["loro", "bene", "settimana", "ogni"],
              answer: "loro sono accorsi bene ogni settimana",
              answer_translation: "accorrere · passato prossimo · loro · do it well every week",
              expected: "sono accorsi",
              accepted_forms: ["sono accorsi"],
              verb_form_hint: "(passato prossimo, loro)",
            },
          ]}
          readOnly
          showTranslationCue
        />
      );
    });

    const values = textValues(tree);
    expect(values).toEqual(expect.arrayContaining([
      "Translate",
      "“do it well every week”",
      "Use",
      "Verb",
      "accorrere",
      "Tense",
      "passato prossimo",
      "Subject",
      "loro",
    ]));
    expect(values).not.toContain(
      "“accorrere · passato prossimo · loro · do it well every week”"
    );
    expect(values).not.toContain("Coniuga: (passato prossimo, loro)");
  });
});
