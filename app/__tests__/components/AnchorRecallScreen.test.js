import React from "react";
import renderer, { act } from "react-test-renderer";
import { Text, TextInput } from "react-native";
import AnchorRecallScreen from "../../components/production/AnchorRecallScreen";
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
  return tree.root.findAllByType(Text).map((node) => _stringify(node.props.children));
}

function _stringify(value) {
  if (Array.isArray(value)) return value.map(_stringify).join("");
  if (value == null) return "";
  return String(value);
}

function _pressText(tree, label) {
  const nodes = tree.root.findAllByType(Text).filter((text) => _stringify(text.props.children) === label);
  for (const node of nodes) {
    let pressable = node.parent;
    while (pressable && typeof pressable.props.onPress !== "function") {
      pressable = pressable.parent;
    }
    if (pressable) return pressable.props.onPress();
  }
  throw new Error(`Pressable not found for: ${label}`);
}

function _card() {
  return {
    key: "abbastanza",
    translation: "enough",
    anchor_sentence: "Ho abbastanza tempo per studiare.",
    anchor_sentence_en: "I have enough time to study.",
  };
}

describe("AnchorRecallScreen", () => {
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

  test("does not reveal the Italian anchor before the attempt", async () => {
    let tree;
    await act(async () => {
      tree = renderer.create(
        <AnchorRecallScreen
          card={_card()}
          inputMode="text"
          attemptNumber={1}
          onResult={jest.fn()}
          onRipcord={jest.fn()}
        />
      );
    });

    const texts = _textValues(tree);
    expect(texts).toContain("I have enough time to study.");
    expect(texts).not.toContain("Ho abbastanza tempo per studiare.");
  });

  test("sends text answers to the LLM evaluator with cue, target, and active tenses", async () => {
    const onResult = jest.fn();
    productionService.evaluate.mockResolvedValue({
      grade: "correct",
      evaluation_id: "eval-1",
      feedback: "That works.",
    });

    let tree;
    await act(async () => {
      tree = renderer.create(
        <AnchorRecallScreen
          card={_card()}
          inputMode="text"
          activeTenses={["presente", "passato prossimo"]}
          promptId="anchor_recall_0"
          attemptNumber={2}
          onResult={onResult}
          onRipcord={jest.fn()}
        />
      );
    });

    await act(async () => {
      tree.root.findByType(TextInput).props.onChangeText("Ho abbastanza tempo per lo studio.");
    });
    await act(async () => {
      await _pressText(tree, "Check");
    });

    expect(productionService.evaluate).toHaveBeenCalledWith(
      expect.objectContaining({
        key: "abbastanza",
        promptId: "anchor_recall_0",
        attemptNumber: 2,
        attemptId: "attempt-1",
        evaluationId: "eval-1",
        inputMode: "text",
        userAnswer: "Ho abbastanza tempo per lo studio.",
        promptText: "I have enough time to study.",
        targetIt: "Ho abbastanza tempo per studiare.",
        activeTenses: ["presente", "passato prossimo"],
        taggedWords: ["abbastanza"],
      })
    );

    await act(async () => {
      _pressText(tree, "Continue");
    });

    expect(onResult).toHaveBeenCalledWith(
      expect.objectContaining({
        grade: "correct",
        inputMode: "text",
        attemptNumber: 2,
        userInput: "Ho abbastanza tempo per lo studio.",
        evaluationSource: "llm",
        evaluationId: "eval-1",
        promptId: "anchor_recall_0",
        retryRequested: false,
      })
    );
  });

  test("sends voice transcripts to the LLM evaluator with voice input mode", async () => {
    const onResult = jest.fn();
    mockSpeechState.isListening = true;
    mockSpeechState.transcript = "Ho abbastanza tempo per studiare.";
    mockSpeechState.stop = jest.fn(() => "Ho abbastanza tempo per studiare.");
    productionService.evaluate.mockResolvedValue({
      grade: "correct",
      evaluation_id: "eval-voice",
    });

    let tree;
    await act(async () => {
      tree = renderer.create(
        <AnchorRecallScreen
          card={_card()}
          inputMode="voice"
          activeTenses={["presente"]}
          promptId="anchor_recall_0"
          attemptNumber={1}
          onResult={onResult}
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
        userAnswer: "Ho abbastanza tempo per studiare.",
        promptText: "I have enough time to study.",
        targetIt: "Ho abbastanza tempo per studiare.",
      })
    );

    await act(async () => {
      _pressText(tree, "Continue");
    });

    expect(onResult).toHaveBeenCalledWith(
      expect.objectContaining({
        grade: "good",
        inputMode: "voice",
        evaluationSource: "llm",
      })
    );
  });

  test("guards text mode against rapid double submit", async () => {
    let resolveEvaluation;
    productionService.evaluate.mockReturnValue(
      new Promise((resolve) => {
        resolveEvaluation = resolve;
      })
    );

    let tree;
    await act(async () => {
      tree = renderer.create(
        <AnchorRecallScreen
          card={_card()}
          inputMode="text"
          promptId="anchor_recall_0"
          attemptNumber={1}
          onResult={jest.fn()}
          onRipcord={jest.fn()}
        />
      );
    });

    await act(async () => {
      tree.root.findByType(TextInput).props.onChangeText("Ho abbastanza tempo per studiare.");
    });
    await act(async () => {
      const firstSubmit = _pressText(tree, "Check");
      const secondSubmit = _pressText(tree, "Check");
      resolveEvaluation({ grade: "correct", evaluation_id: "eval-1" });
      await Promise.all([firstSubmit, secondSubmit]);
    });

    expect(productionService.evaluate).toHaveBeenCalledTimes(1);
  });

  test("ignores stale evaluation results after the card changes", async () => {
    let resolveEvaluation;
    productionService.evaluate.mockReturnValue(
      new Promise((resolve) => {
        resolveEvaluation = resolve;
      })
    );

    let tree;
    await act(async () => {
      tree = renderer.create(
        <AnchorRecallScreen
          card={_card()}
          inputMode="text"
          promptId="anchor_recall_0"
          attemptNumber={1}
          onResult={jest.fn()}
          onRipcord={jest.fn()}
        />
      );
    });

    await act(async () => {
      tree.root.findByType(TextInput).props.onChangeText("Ho abbastanza tempo per studiare.");
    });
    await act(async () => {
      _pressText(tree, "Check");
    });

    await act(async () => {
      tree.update(
        <AnchorRecallScreen
          card={{
            key: "domani",
            translation: "tomorrow",
            anchor_sentence: "Domani lavoro da casa.",
            anchor_sentence_en: "Tomorrow I work from home.",
          }}
          inputMode="text"
          promptId="anchor_recall_1"
          attemptNumber={1}
          onResult={jest.fn()}
          onRipcord={jest.fn()}
        />
      );
    });
    await act(async () => {
      resolveEvaluation({
        grade: "correct",
        evaluation_id: "eval-stale",
        feedback: "Old card feedback.",
      });
      await Promise.resolve();
    });

    const texts = _textValues(tree);
    expect(texts).toContain("Tomorrow I work from home.");
    expect(texts).not.toContain("Old card feedback.");
    expect(texts).not.toContain("Ho abbastanza tempo per studiare.");
  });

  test("falls back to self-grade when evaluation is unavailable", async () => {
    const onResult = jest.fn();
    productionService.evaluate.mockResolvedValue({
      ok: false,
      fallback: "self_grade",
      reason: "network",
    });

    let tree;
    await act(async () => {
      tree = renderer.create(
        <AnchorRecallScreen
          card={_card()}
          inputMode="text"
          promptId="anchor_recall_0"
          attemptNumber={1}
          onResult={onResult}
          onRipcord={jest.fn()}
        />
      );
    });

    await act(async () => {
      tree.root.findByType(TextInput).props.onChangeText("Ho tempo abbastanza per studiare.");
    });
    await act(async () => {
      await _pressText(tree, "Check");
    });
    await act(async () => {
      _pressText(tree, "Correct");
    });

    expect(onResult).toHaveBeenCalledWith(
      expect.objectContaining({
        grade: "correct",
        evaluationSource: "self_grade",
        promptId: "anchor_recall_0",
        retryRequested: false,
      })
    );
  });

  test("falls back to self-grade when evaluator returns an unknown grade", async () => {
    const onResult = jest.fn();
    productionService.evaluate.mockResolvedValue({
      ok: true,
      evaluation_id: "eval-missing-grade",
    });

    let tree;
    await act(async () => {
      tree = renderer.create(
        <AnchorRecallScreen
          card={_card()}
          inputMode="text"
          promptId="anchor_recall_0"
          attemptNumber={1}
          onResult={onResult}
          onRipcord={jest.fn()}
        />
      );
    });

    await act(async () => {
      tree.root.findByType(TextInput).props.onChangeText("Ho abbastanza tempo per studiare.");
    });
    await act(async () => {
      await _pressText(tree, "Check");
    });

    expect(_textValues(tree)).toContain("Evaluator hiccup");

    await act(async () => {
      _pressText(tree, "Correct");
    });

    expect(onResult).toHaveBeenCalledWith(
      expect.objectContaining({
        grade: "correct",
        evaluationSource: "self_grade",
        retryRequested: false,
      })
    );
  });
});
