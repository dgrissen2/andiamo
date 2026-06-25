import React from "react";
import renderer, { act } from "react-test-renderer";
import { Text, TextInput } from "react-native";
import ReadingBoostScreen from "../../components/review/reading-boost/ReadingBoostScreen";
import * as readingBoostService from "../../services/readingBoostService";
import * as clustersSeen from "../../services/clustersSeen";
import { logError } from "../../services/analytics";

const RB_ID = "b".repeat(64);

jest.mock("../../services/readingBoostService", () => ({
  requestReadingBoost: jest.fn(),
  markReadingBoostComplete: jest.fn(async () => ({ ok: true })),
}));

jest.mock("../../services/clustersSeen", () => ({
  isSeen: jest.fn(),
  markSeen: jest.fn(async () => {}),
}));

jest.mock("../../services/analytics", () => ({
  logError: jest.fn(),
}));

async function _flush() {
  await act(async () => {
    await Promise.resolve();
  });
}

function _textValues(tree) {
  const root = tree.root || tree;
  return root.findAllByType(Text).map(_textString);
}

function _textString(node) {
  return Array.isArray(node.props.children)
    ? node.props.children.join("")
    : node.props.children;
}

function _pressText(tree, label) {
  const node = tree.root
    .findAllByType(Text)
    .find((text) => text.props.children === label);
  if (!node) throw new Error(`Text not found: ${label}`);
  let pressable = node.parent;
  while (pressable && typeof pressable.props.onPress !== "function") {
    pressable = pressable.parent;
  }
  if (!pressable) throw new Error(`Pressable not found for: ${label}`);
  return pressable.props.onPress();
}

function _readyPayload() {
  return {
    status: 200,
    payload: {
      status: "ready",
      scenario_cluster_id: RB_ID,
      reading_boost: {
        title: "Cambiare programma",
        reading: "Marco si è accorto di un problema e ha rimandato l'appuntamento.",
        gloss: [{ it: "rimandare", en: "to postpone" }],
        comprehension: [
          {
            q: "Che cosa ha fatto Marco?",
            choices: ["Ha rimandato l'appuntamento", "Ha comprato una casa"],
            answer_index: 0,
          },
        ],
        production_followup: {
          prompt_en: "Say that you postponed the appointment.",
          target_it: "Ho rimandato l'appuntamento.",
        },
      },
    },
  };
}

describe("ReadingBoostScreen", () => {
  beforeEach(() => {
    jest.clearAllMocks();
    clustersSeen.isSeen.mockResolvedValue(false);
    readingBoostService.requestReadingBoost.mockResolvedValue(_readyPayload());
  });

  test("renders the generated reading payload for a new cluster", async () => {
    const onComplete = jest.fn();
    let tree;
    await act(async () => {
      tree = renderer.create(
        <ReadingBoostScreen
          targetWords={["rimandare", "accorgersi"]}
          category="making_plans"
          onComplete={onComplete}
          onSkip={jest.fn()}
        />
      );
    });
    await _flush();

    const texts = _textValues(tree);
    expect(texts).toContain("Reading Boost");
    expect(texts).toContain("Cambiare programma");
    expect(texts).toContain(
      "Marco si è accorto di un problema e ha rimandato l'appuntamento."
    );
    expect(texts).toContain("rimandare — to postpone");
    expect(onComplete).not.toHaveBeenCalled();
  });

  test("skips itself when the scenario cluster is already seen", async () => {
    clustersSeen.isSeen.mockResolvedValue(true);
    const onComplete = jest.fn();

    await act(async () => {
      renderer.create(
        <ReadingBoostScreen
          targetWords={["rimandare", "accorgersi"]}
          category="making_plans"
          onComplete={onComplete}
          onSkip={jest.fn()}
        />
      );
    });
    await _flush();

    expect(onComplete).toHaveBeenCalledWith({
      scenarioClusterId: RB_ID,
      alreadySeen: true,
    });
  });

  test("error skip skips the scenario instead of marking the gate complete", async () => {
    readingBoostService.requestReadingBoost.mockRejectedValueOnce(
      new Error("network down")
    );
    const onComplete = jest.fn();
    const onSkip = jest.fn();
    let tree;

    await act(async () => {
      tree = renderer.create(
        <ReadingBoostScreen
          targetWords={["rimandare", "accorgersi"]}
          category="making_plans"
          onComplete={onComplete}
          onSkip={onSkip}
        />
      );
    });
    await _flush();

    const texts = _textValues(tree);
    expect(texts).toContain("Skip scenario for now");
    expect(onComplete).not.toHaveBeenCalled();

    _pressText(tree, "Skip scenario for now");
    expect(onSkip).toHaveBeenCalled();
    expect(clustersSeen.markSeen).not.toHaveBeenCalled();
  });

  test("API-reported failures are logged without exposing raw payload text", async () => {
    readingBoostService.requestReadingBoost.mockResolvedValueOnce({
      status: 500,
      payload: { error: "/home/example/secret.txt exploded" },
    });
    const onComplete = jest.fn();
    let tree;

    await act(async () => {
      tree = renderer.create(
        <ReadingBoostScreen
          targetWords={["rimandare", "accorgersi"]}
          category="making_plans"
          onComplete={onComplete}
          onSkip={jest.fn()}
        />
      );
    });
    await _flush();

    const renderedText = JSON.stringify(_textValues(tree));
    expect(renderedText).toContain("Could not load Reading Boost. Skip this scenario for now.");
    expect(renderedText).not.toContain("/home/example/secret.txt");
    expect(logError).toHaveBeenCalledWith(expect.any(Error), { context: "reading_boost_response" });
    expect(onComplete).not.toHaveBeenCalled();
    expect(clustersSeen.markSeen).not.toHaveBeenCalled();
  });

  test("completes the tokenized reading, comprehension, and production flow", async () => {
    const onComplete = jest.fn();
    let tree;

    await act(async () => {
      tree = renderer.create(
        <ReadingBoostScreen
          targetWords={["rimandare", "accorgersi"]}
          category="making_plans"
          onComplete={onComplete}
          onSkip={jest.fn()}
        />
      );
    });
    await _flush();

    await act(async () => {
      _pressText(tree, "Continue");
    });
    expect(_textValues(tree)).toContain("Comprehension");

    await act(async () => {
      _pressText(tree, "Ha rimandato l'appuntamento");
    });
    await act(async () => {
      _pressText(tree, "Check answers");
    });
    await act(async () => {
      _pressText(tree, "Continue");
    });
    expect(_textValues(tree)).toContain("Production followup");

    const input = tree.root.findByType(TextInput);
    await act(async () => {
      input.props.onChangeText("Ho rimandato l'appuntamento.");
    });
    await act(async () => {
      _pressText(tree, "Submit");
    });
    expect(_textValues(tree)).toEqual(expect.arrayContaining([
      "Your answer",
      "One way to say it",
      "Continue to scenario",
    ]));

    await act(async () => {
      await _pressText(tree, "Continue to scenario");
    });

    expect(clustersSeen.markSeen).toHaveBeenCalledWith(RB_ID);
    expect(readingBoostService.markReadingBoostComplete).toHaveBeenCalledWith(RB_ID);
    expect(onComplete).toHaveBeenCalledWith({ scenarioClusterId: RB_ID });
  });
});
