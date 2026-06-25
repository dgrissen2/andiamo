import React from "react";
import renderer, { act } from "react-test-renderer";
import { Alert, Text, TextInput } from "react-native";
import AsyncStorage from "@react-native-async-storage/async-storage";
import ReviewScreen from "../../components/ReviewScreen";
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

function pressText(tree, label) {
  const node = tree.root
    .findAllByType(Text)
    .find((text) => text.props.children === label);
  if (!node) throw new Error(`Text not found: ${label}`);
  let pressable = node.parent;
  while (pressable && typeof pressable.props.onPress !== "function") {
    pressable = pressable.parent;
  }
  if (!pressable) throw new Error(`Pressable not found for: ${label}`);
  pressable.props.onPress();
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

describe("ReviewScreen flashcard design integration", () => {
  beforeEach(async () => {
    jest.clearAllMocks();
    await AsyncStorage.clear();
    jest.spyOn(Alert, "alert").mockImplementation(() => {});
    jest.spyOn(console, "warn").mockImplementation(() => {});
    reviewService.getDueReviews.mockResolvedValue({
      words: [
        {
          canonical_key: "ciao",
          translation: "hello",
          priority: "B1_CORE",
          review_count: 1,
          lookup_count: 3,
          example_sentence: "Ciao Marco.",
          example_translation: "Hi Marco.",
        },
      ],
      count: 1,
    });
    reviewService.getReviewCard.mockResolvedValue({
      translation: "hello",
      sample_sentence: "Ciao Marco.",
      sample_translation: "Hi Marco.",
    });
    reviewService.getReviewHint.mockResolvedValue({
      sentence: "Ciao Marco, come stai?",
      tense: "presente",
    });
    reviewService.patchVocab.mockResolvedValue({});
    reviewService.markB1Priority.mockResolvedValue({
      priority: "B1_PLUS",
      b1_metadata: { priority: "B1_PLUS" },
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
  });

  test("flashcard edit modal stays wired through shared buttons", async () => {
    let tree;
    await act(async () => {
      tree = renderReviewScreen();
    });
    await flush();

    await act(async () => {
      pressText(tree, "ciao");
    });
    await flush();

    expect(textValues(tree)).toEqual(expect.arrayContaining([
      "Edit",
      "Context Hint",
      "Looked up 3x",
    ]));

    await act(async () => {
      pressText(tree, "Edit");
    });

    const inputs = tree.root.findAllByType(TextInput);
    expect(inputs).toHaveLength(2);

    await act(async () => {
      inputs[0].props.onChangeText("salve");
      inputs[1].props.onChangeText("hi");
    });

    await act(async () => {
      pressText(tree, "Save");
    });
    await flush();

    expect(reviewService.patchVocab).toHaveBeenCalledWith("ciao", {
      new_canonical_key: "salve",
      translation: "hi",
    });
  });

  test("shows and saves the B1 priority band from the edit modal", async () => {
    let tree;
    await act(async () => {
      tree = renderReviewScreen();
    });
    await flush();

    expect(textValues(tree)).toContain("CORE");

    await act(async () => {
      pressText(tree, "ciao");
    });
    await flush();

    await act(async () => {
      pressText(tree, "Edit");
    });

    await act(async () => {
      pressText(tree, "PLUS");
    });

    await act(async () => {
      pressText(tree, "Save");
    });
    await flush();

    expect(reviewService.markB1Priority).toHaveBeenCalledWith("ciao", "B1_PLUS");
  });

  test("context hint action renders returned hint content", async () => {
    let tree;
    await act(async () => {
      tree = renderReviewScreen();
    });
    await flush();

    await act(async () => {
      pressText(tree, "Context Hint");
    });
    await flush();

    expect(reviewService.getReviewHint).toHaveBeenCalledWith(
      "ciao",
      expect.arrayContaining(["passato prossimo"])
    );
    expect(textValues(tree)).toEqual(expect.arrayContaining([
      "Ciao Marco, come stai?",
      "presente",
    ]));
  });

  test("review recording errors hide raw backend details", async () => {
    reviewService.recordReview.mockRejectedValueOnce(
      new Error("/home/example/server.py traceback")
    );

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

    expect(textValues(tree)).toContain("Could not save that review. Please try again.");
    expect(textValues(tree)).not.toContain("/home/example/server.py traceback");
  });

  test("card edit errors hide raw backend details", async () => {
    reviewService.patchVocab.mockRejectedValueOnce(
      new Error("Traceback: /tmp/vocab.sqlite failed")
    );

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
      pressText(tree, "Edit");
    });

    const inputs = tree.root.findAllByType(TextInput);
    await act(async () => {
      inputs[1].props.onChangeText("hi");
    });

    await act(async () => {
      pressText(tree, "Save");
    });
    await flush();

    expect(textValues(tree)).toContain("Could not save that card. Please try again.");
    expect(textValues(tree)).not.toContain("Traceback: /tmp/vocab.sqlite failed");
  });
});
