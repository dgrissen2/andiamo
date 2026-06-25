import React from "react";
import renderer, { act } from "react-test-renderer";
import { Text, TextInput } from "react-native";
import FlexibleDrillScreen from "../../components/production/FlexibleDrillScreen";
import * as productionService from "../../services/productionService";
import useItalianSpeechInput from "../../hooks/useItalianSpeechInput";

const mockSpeechState = {
  transcript: "",
  isListening: false,
  error: null,
  start: jest.fn(async () => true),
  stop: jest.fn(() => ""),
  toggle: jest.fn(),
  reset: jest.fn(),
  getTranscript: jest.fn(() => ""),
};

jest.mock("../../services/productionService", () => ({
  evaluate: jest.fn(),
}));

jest.mock("../../hooks/useItalianSpeechInput", () => jest.fn(() => mockSpeechState));

jest.mock("../../utils/idempotency", () => ({
  freshAttemptId: jest.fn(() => "attempt-1"),
  freshEvaluationId: jest.fn(() => "eval-1"),
}));

jest.mock("../../services/analytics", () => ({
  logError: jest.fn(),
}));

function _textValues(tree) {
  return tree.root.findAllByType(Text).map((node) =>
    Array.isArray(node.props.children)
      ? node.props.children.join("")
      : node.props.children
  );
}

function _pressText(tree, label) {
  const nodes = tree.root.findAllByType(Text).filter((text) => text.props.children === label);
  for (const node of nodes) {
    let pressable = node.parent;
    while (pressable && typeof pressable.props.onPress !== "function") {
      pressable = pressable.parent;
    }
    if (pressable) return pressable.props.onPress();
  }
  throw new Error(`Pressable not found for: ${label}`);
}

describe("FlexibleDrillScreen", () => {
  beforeEach(() => {
    jest.clearAllMocks();
    Object.assign(mockSpeechState, {
      transcript: "",
      isListening: false,
      error: null,
      start: jest.fn(async () => true),
      stop: jest.fn(() => ""),
      toggle: jest.fn(),
      reset: jest.fn(),
      getTranscript: jest.fn(() => ""),
    });
    useItalianSpeechInput.mockImplementation(() => mockSpeechState);
  });

  test("does not reveal the Italian target answer before the attempt", async () => {
    let tree;
    await act(async () => {
      tree = renderer.create(
        <FlexibleDrillScreen
          drillType="variation"
          card={{ key: "rimandare", translation: "to postpone" }}
          prompt={{
            prompt_en: "Say that you postponed the meeting.",
            target_it: "Ho rimandato la riunione.",
          }}
          attemptNumber={1}
          onResult={jest.fn()}
          onRipcord={jest.fn()}
        />
      );
    });

    const texts = _textValues(tree);
    expect(texts).toContain("Say that you postponed the meeting.");
    expect(texts).not.toContain("Use: Ho rimandato la riunione.");
    expect(texts).not.toContain("Ho rimandato la riunione.");
  });

  test("scenario prompts may show target words without showing the model answer", async () => {
    let tree;
    await act(async () => {
      tree = renderer.create(
        <FlexibleDrillScreen
          drillType="scenario_production"
          card={{ key: "plans", translation: "Changing plans" }}
          prompt={{
            prompt_en: "Explain that the plans changed.",
            target_it: "Ho rimandato la riunione comunque.",
            tagged_words: ["rimandare", "comunque"],
          }}
          attemptNumber={1}
          onResult={jest.fn()}
          onRipcord={jest.fn()}
        />
      );
    });

    const texts = _textValues(tree);
    expect(texts).toContain("Try to use: rimandare · comunque");
    expect(texts).not.toContain("Ho rimandato la riunione comunque.");
  });

  test("sends the English cue to the evaluator for flexible text grading", async () => {
    productionService.evaluate.mockResolvedValue({
      grade: "correct",
      evaluation_id: "eval-1",
    });

    let tree;
    await act(async () => {
      tree = renderer.create(
        <FlexibleDrillScreen
          drillType="variation"
          card={{ key: "assaggiare", translation: "to taste" }}
          prompt={{
            prompt_en: "Express a past scenario where you tried a dish.",
            target_it: "Ho assaggiato i tortellini la settimana scorsa.",
          }}
          activeTenses={["passato prossimo", "imperfetto"]}
          attemptNumber={1}
          onResult={jest.fn()}
          onRipcord={jest.fn()}
        />
      );
    });

    await act(async () => {
      tree.root.findByType(TextInput).props.onChangeText(
        "La settimana scorsa ho provato un assaggio di tortellini."
      );
    });
    await act(async () => {
      await _pressText(tree, "Submit");
    });

    expect(productionService.evaluate).toHaveBeenCalledWith(
      expect.objectContaining({
        promptText: "Express a past scenario where you tried a dish.",
        targetIt: "Ho assaggiato i tortellini la settimana scorsa.",
        userAnswer: "La settimana scorsa ho provato un assaggio di tortellini.",
        activeTenses: ["passato prossimo", "imperfetto"],
        inputMode: "text",
      })
    );
  });

  test("voice mode sends transcript to evaluator with voice input mode", async () => {
    mockSpeechState.isListening = true;
    mockSpeechState.transcript = "Ho parlato con il medico ieri.";
    mockSpeechState.stop = jest.fn(() => "Ho parlato con il medico ieri.");
    productionService.evaluate.mockResolvedValue({
      grade: "good",
      evaluation_id: "eval-1",
    });

    let tree;
    await act(async () => {
      tree = renderer.create(
        <FlexibleDrillScreen
          drillType="variation"
          inputMode="voice"
          card={{ key: "parlare", translation: "to speak" }}
          prompt={{
            prompt_en: "Say that you spoke with the doctor yesterday.",
            target_it: "Ho parlato con il medico ieri.",
          }}
          attemptNumber={2}
          onResult={jest.fn()}
          onRipcord={jest.fn()}
        />
      );
    });

    await act(async () => {
      await _pressText(tree, "Stop and check");
    });

    expect(productionService.evaluate).toHaveBeenCalledWith(
      expect.objectContaining({
        inputMode: "voice",
        userAnswer: "Ho parlato con il medico ieri.",
        attemptNumber: 2,
      })
    );
  });

  test("try again reports retry intent and resets voice transcript", async () => {
    const onResult = jest.fn();
    productionService.evaluate.mockResolvedValue({
      grade: "again",
      evaluation_id: "eval-1",
      feedback: "Wrong tense.",
    });
    mockSpeechState.isListening = true;
    mockSpeechState.stop = jest.fn(() => "Parlo con il medico.");

    let tree;
    await act(async () => {
      tree = renderer.create(
        <FlexibleDrillScreen
          drillType="variation"
          inputMode="voice"
          card={{ key: "parlare", translation: "to speak" }}
          prompt={{
            prompt_en: "Say that you spoke with the doctor yesterday.",
            target_it: "Ho parlato con il medico ieri.",
          }}
          attemptNumber={1}
          onResult={onResult}
          onRipcord={jest.fn()}
        />
      );
    });

    await act(async () => {
      await _pressText(tree, "Stop and check");
    });
    await act(async () => {
      _pressText(tree, "Try again");
    });

    expect(onResult).toHaveBeenCalledWith(
      expect.objectContaining({
        grade: "again",
        inputMode: "voice",
        retryRequested: true,
      })
    );
    expect(mockSpeechState.reset).toHaveBeenCalled();
  });
});
