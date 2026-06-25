import React from "react";
import renderer, { act } from "react-test-renderer";
import { Alert, Switch, Text } from "react-native";
import AsyncStorage from "@react-native-async-storage/async-storage";
import AppSettingsGear from "../../components/AppSettingsGear";
import ReviewScreen from "../../components/ReviewScreen";
import ReviewSettingsHost from "../../components/review/ReviewSettingsHost";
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
      <AppSettingsGear />
      <ReviewScreen isVisible />
      <ReviewSettingsHost />
    </ReviewSettingsProvider>
  );
}

function pressByAccessibilityLabel(tree, label) {
  const node = tree.root.findAll((item) => item.props?.accessibilityLabel === label)[0];
  if (!node) throw new Error(`Accessibility label not found: ${label}`);
  node.props.onPress();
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

function switchForLabel(tree, label) {
  const node = tree.root
    .findAllByType(Text)
    .find((text) => text.props.children === label);
  if (!node) throw new Error(`Text not found: ${label}`);
  return node.parent.findByType(Switch);
}

async function renderOpenSettings() {
  let tree;
  await act(async () => {
    tree = renderReviewScreen();
  });
  await flush();
  await act(async () => {
    pressByAccessibilityLabel(tree, "Open settings");
  });
  await flush();
  return tree;
}

describe("ReviewScreen settings refresh prompts", () => {
  beforeEach(async () => {
    jest.clearAllMocks();
    await AsyncStorage.clear();
    jest.spyOn(Alert, "alert").mockImplementation(() => {});
    jest.spyOn(console, "warn").mockImplementation(() => {});
    reviewService.getDueReviews.mockResolvedValue({ words: [], count: 0 });
    reviewService.getSrsStats.mockResolvedValue({
      never_reviewed: 0,
      due_now: 0,
      total_words: 0,
    });
    reviewService.getSrsTags.mockResolvedValue({ tags: [] });
  });

  afterEach(() => {
    Alert.alert.mockRestore();
    console.warn.mockRestore();
  });

  test("saving a tense change can keep the current queue", async () => {
    const tree = await renderOpenSettings();

    await act(async () => {
      await switchForLabel(tree, "passato prossimo").props.onValueChange(false);
    });

    expect(Alert.alert).toHaveBeenCalledWith(
      "Refresh review queue?",
      expect.stringContaining("Verb tense settings changed."),
      expect.any(Array),
      expect.any(Object)
    );
    expect(AsyncStorage.setItem).toHaveBeenCalledWith(
      "@review_tenses",
      JSON.stringify([
        "imperfetto",
        "futuro semplice",
        "condizionale presente",
        "trapassato prossimo",
        "imperativo",
      ])
    );
    expect(reviewService.getDueReviews).toHaveBeenCalledTimes(1);
  });

  test("changing a B1 filter reloads the queue with new filters", async () => {
    const tree = await renderOpenSettings();

    await act(async () => {
      await switchForLabel(tree, "B1_NA").props.onValueChange(true);
    });
    await flush();

    expect(reviewService.getDueReviews).toHaveBeenCalledTimes(2);
    expect(reviewService.getDueReviews).toHaveBeenLastCalledWith(
      20,
      [],
      ["B1_CORE", "B1_PLUS", "B1_NA"],
      { minNew: 5 }
    );
    expect(Alert.alert).not.toHaveBeenCalledWith(
      "Refresh review queue?",
      expect.stringContaining("B1 priority filters changed."),
      expect.any(Array),
      expect.any(Object)
    );
  });

  test("a failed tense save does not show the refresh prompt", async () => {
    const tree = await renderOpenSettings();
    AsyncStorage.setItem.mockRejectedValueOnce(new Error("disk full"));

    await act(async () => {
      await switchForLabel(tree, "passato prossimo").props.onValueChange(false);
    });

    expect(Alert.alert).toHaveBeenCalledWith(
      "Setting not saved",
      expect.stringContaining("Could not save")
    );
    expect(Alert.alert).not.toHaveBeenCalledWith(
      "Refresh review queue?",
      expect.any(String),
      expect.any(Array)
    );
    expect(reviewService.getDueReviews).toHaveBeenCalledTimes(1);
  });

  test("a failed B1 filter save does not update the active queue filters", async () => {
    const tree = await renderOpenSettings();
    AsyncStorage.setItem.mockRejectedValueOnce(new Error("disk full"));

    await act(async () => {
      await switchForLabel(tree, "B1_NA").props.onValueChange(true);
    });

    expect(Alert.alert).toHaveBeenCalledWith(
      "Setting not saved",
      expect.stringContaining("Could not save")
    );
    expect(Alert.alert).not.toHaveBeenCalledWith(
      "Refresh review queue?",
      expect.any(String),
      expect.any(Array)
    );
    expect(reviewService.getDueReviews).toHaveBeenCalledTimes(1);
  });

  test("a failed tag save does not show the refetch prompt", async () => {
    reviewService.getSrsTags.mockResolvedValue({ tags: ["food"] });
    const tree = await renderOpenSettings();
    AsyncStorage.setItem.mockRejectedValueOnce(new Error("disk full"));

    await act(async () => {
      await switchForLabel(tree, "food").props.onValueChange(true);
    });

    expect(Alert.alert).toHaveBeenCalledWith(
      "Setting not saved",
      expect.stringContaining("Could not save")
    );
    expect(Alert.alert).not.toHaveBeenCalledWith(
      "Refetch review words?",
      expect.any(String),
      expect.any(Array)
    );
    expect(reviewService.getDueReviews).toHaveBeenCalledTimes(1);
  });

  test("review refresh errors hide raw backend details", async () => {
    reviewService.getDueReviews.mockRejectedValueOnce(
      new Error("/tmp/server.py exploded")
    );

    let tree;
    await act(async () => {
      tree = renderReviewScreen();
    });
    await flush();

    const renderedText = tree.root.findAllByType(Text).map((node) => node.props.children);
    expect(renderedText).toContain("Could not refresh reviews. Please try again.");
    expect(renderedText).not.toContain("/tmp/server.py exploded");
  });

  test("B1 filter changes replace an already loaded queue", async () => {
    await AsyncStorage.setItem(
      "@review_b1_priorities",
      JSON.stringify(["B1_CORE", "B1_PLUS", "B1_NA"])
    );
    reviewService.getDueReviews
      .mockResolvedValueOnce({
        words: [
          {
            canonical_key: "ti che la pagherai",
            translation: "you will pay for it",
            priority: "B1_NA",
            review_count: 0,
          },
        ],
        count: 1,
      })
      .mockResolvedValueOnce({
        words: [
          {
            canonical_key: "ciao",
            translation: "hello",
            priority: "B1_CORE",
            review_count: 0,
          },
        ],
        count: 1,
      });

    let tree;
    await act(async () => {
      tree = renderReviewScreen();
    });
    await flush();
    expect(
      tree.root
        .findAllByType(Text)
        .some((node) => node.props.children === "ti che la pagherai")
    ).toBe(true);

    await act(async () => {
      pressByAccessibilityLabel(tree, "Open settings");
    });
    await flush();

    await act(async () => {
      await switchForLabel(tree, "B1_NA").props.onValueChange(false);
    });
    await flush();

    const renderedText = tree.root.findAllByType(Text).map((node) => node.props.children);
    expect(renderedText).toContain("ciao");
    expect(renderedText).not.toContain("ti che la pagherai");
    expect(reviewService.getDueReviews).toHaveBeenLastCalledWith(
      20,
      [],
      ["B1_CORE", "B1_PLUS"],
      { minNew: 5 }
    );
  });

  test("loads saved review batch size and new-word floor", async () => {
    await AsyncStorage.setItem("@review_batch_size", JSON.stringify(40));

    await renderOpenSettings();

    expect(reviewService.getDueReviews).toHaveBeenCalledWith(
      40,
      [],
      ["B1_CORE", "B1_PLUS"],
      { minNew: 10 }
    );
  });

  test("changing review batch size persists and reloads the queue", async () => {
    const tree = await renderOpenSettings();

    await act(async () => {
      pressText(tree, "+");
    });
    await flush();

    expect(AsyncStorage.setItem).toHaveBeenCalledWith(
      "@review_batch_size",
      JSON.stringify(30)
    );
    expect(reviewService.getDueReviews).toHaveBeenLastCalledWith(
      30,
      [],
      ["B1_CORE", "B1_PLUS"],
      { minNew: 8 }
    );
  });

  test("exercise request uses current B1 settings and shows all-skipped summary", async () => {
    jest.spyOn(Math, "random").mockReturnValue(0.9);
    reviewService.getDueReviews.mockResolvedValueOnce({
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
      exercises: [],
      client_trace_id: "phone-test",
      trace_id: "srv-test",
      requested_count: 1,
      requested_target_count: 20,
      target_count: 20,
      eligible_count: 1,
      generated_count: 0,
      skipped: [
        {
          canonical_key: "ciao",
          stage: "validation",
          reason_code: "sentence_length",
          field: "sentence",
          retryable: false,
        },
      ],
      debug_traces: [
        { event: "request_received" },
        { event: "keys_normalized" },
        { event: "generation_result" },
        { event: "response_ready" },
      ],
    });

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

    expect(reviewService.getReviewExercises).toHaveBeenCalledWith(
      ["ciao"],
      expect.arrayContaining(["passato prossimo"]),
      ["B1_CORE", "B1_PLUS"]
    );
    const renderedText = textValues(tree);
    expect(renderedText).toContain(
      "1 reviewed word could not produce a valid exercise with the current settings."
    );
    // The trace card is collapsed by default — only the toggle header shows.
    expect(renderedText).toEqual(
      expect.arrayContaining(["▸ Review exercise trace"])
    );
    expect(renderedText).not.toContain("Trace phone-test / srv-test");

    // Expand it to inspect the full trace.
    await act(async () => {
      pressText(tree, "▸ Review exercise trace");
    });
    await flush();
    const expandedText = textValues(tree);
    expect(expandedText).toEqual(expect.arrayContaining([
      "▾ Review exercise trace",
      "Trace phone-test / srv-test",
      "Reviewed 1 | Requested 1 | Eligible 1 | Generated 0 | Skipped 1",
      "Target 20 | Requested target 20",
      "Generated keys: none",
      "Skip counts: validation:sentence_length x1",
      "Skipped examples: ciao - validation:sentence_length (sentence)",
      "Server steps: request_received > keys_normalized > generation_result > response_ready",
    ]));
    Math.random.mockRestore();
  });
});
