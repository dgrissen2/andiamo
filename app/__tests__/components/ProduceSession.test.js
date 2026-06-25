import React from "react";
import renderer, { act } from "react-test-renderer";
import { Alert, Text } from "react-native";
import ProduceSession from "../../components/production/ProduceSession";
import * as productionService from "../../services/productionService";
import * as productionSettings from "../../services/productionSettings";

jest.mock("../../services/sessionBuilder", () => ({
  buildSession: jest.fn((dueWords) =>
    dueWords.map((word) => ({ type: "word", payload: word }))
  ),
}));

jest.mock("../../services/productionSettings", () => ({
  loadActiveTenses: jest.fn(async () => [
    "presente",
    "passato prossimo",
    "imperfetto",
    "futuro",
  ]),
}));

jest.mock("../../services/productionService", () => ({
  getDueWords: jest.fn(),
  getBaseline: jest.fn(),
  getReadyCard: jest.fn(),
  isReadyProductionCard: jest.fn(),
  recordAttempt: jest.fn(),
  ripcord: jest.fn(),
}));

jest.mock("../../services/analyticsService", () => ({
  incrementCounter: jest.fn(async () => {}),
}));

jest.mock("../../services/analytics", () => ({
  logError: jest.fn(),
}));

jest.mock("@jamsch/expo-speech-recognition", () => ({
  ExpoSpeechRecognitionModule: {
    requestPermissionsAsync: jest.fn(async () => ({ granted: true })),
    start: jest.fn(),
    stop: jest.fn(),
  },
  useSpeechRecognitionEvent: jest.fn(),
}));

jest.mock("../../components/production/AnchorRecallScreen", () => {
  const React = require("react");
  const { View, Text, TouchableOpacity } = require("react-native");
  return function MockAnchorRecallScreen({
    card,
    inputMode,
    attemptNumber,
    onResult,
    onRipcord,
  }) {
    return (
      <View>
        <Text>Sentence Recall</Text>
        <Text>Say this sentence in Italian:</Text>
        <Text>{card?.anchor_sentence_en}</Text>
        <Text>{`Attempt ${attemptNumber}`}</Text>
        <TouchableOpacity
          onPress={() =>
            onResult({
              grade: "again",
              inputMode,
              attemptNumber,
              latencyMs: 10,
              userInput: `wrong-${attemptNumber}`,
            })
          }
        >
          <Text>Mock Fail</Text>
        </TouchableOpacity>
        <TouchableOpacity
          onPress={() =>
            onResult({
              grade: "good",
              inputMode,
              attemptNumber,
              latencyMs: 10,
              userInput: "Ho abbastanza tempo per studiare.",
            })
          }
        >
          <Text>Mock Pass</Text>
        </TouchableOpacity>
        <TouchableOpacity onPress={onRipcord}>
          <Text>Skip this word</Text>
        </TouchableOpacity>
      </View>
    );
  };
});

jest.mock("../../components/production/VariationScreen", () => {
  const React = require("react");
  const { View, Text, TouchableOpacity } = require("react-native");
  return function MockVariationScreen({
    prompt,
    promptId,
    inputMode,
    attemptNumber,
    onResult,
    onRipcord,
  }) {
    return (
      <View>
        <Text>Variation</Text>
        <Text>{prompt?.prompt_en}</Text>
        <Text>{`Variation attempt ${attemptNumber}`}</Text>
        <TouchableOpacity
          onPress={() =>
            onResult({
              grade: "again",
              inputMode,
              attemptNumber,
              latencyMs: 12,
              userInput: "wrong variation",
              promptId,
            })
          }
        >
          <Text>Mock Variation Fail</Text>
        </TouchableOpacity>
        <TouchableOpacity
          onPress={() =>
            onResult({
              grade: inputMode === "voice" ? "good" : "correct",
              inputMode,
              attemptNumber,
              latencyMs: 12,
              userInput: prompt?.target_it,
              promptId,
            })
          }
        >
          <Text>Mock Variation Pass</Text>
        </TouchableOpacity>
        <TouchableOpacity onPress={onRipcord}>
          <Text>Skip this word</Text>
        </TouchableOpacity>
      </View>
    );
  };
});

jest.mock("../../utils/idempotency", () => ({
  rotateSessionId: jest.fn(async () => "session-1"),
  freshAttemptId: jest.fn(() => "attempt-1"),
}));

function _dueWord(key = "abbastanza") {
  return {
    key,
    translation: "enough",
    production_status: "weak",
    due_reason: "scheduled review",
    next_due_at: "2026-05-01T10:00:00Z",
    production_srs: { consecutive_correct: 0 },
    b1_category: "daily_routine",
    cluster_id: "daily_routine",
  };
}

function _readyCard() {
  return {
    key: "abbastanza",
    translation: "enough",
    anchor_sentence: "Ho abbastanza tempo per studiare.",
    anchor_sentence_en: "I have enough time to study.",
    production_prompts: [
      {
        type: "variation",
        prompt_en: "Say that you have enough time today.",
        target_it: "Ho abbastanza tempo oggi.",
        tense: "presente",
        person: "1st_person_singular",
      },
      {
        type: "variation",
        prompt_en: "Say that he had enough time yesterday.",
        target_it: "Ha avuto abbastanza tempo ieri.",
        tense: "passato prossimo",
        person: "3rd_person_singular",
      },
      {
        type: "variation",
        prompt_en: "Say that we had enough time before.",
        target_it: "Avevamo abbastanza tempo prima.",
        tense: "imperfetto",
        person: "1st_person_plural",
      },
      {
        type: "variation",
        prompt_en: "Say that you will have enough time tomorrow.",
        target_it: "Avro abbastanza tempo domani.",
        tense: "futuro",
        person: "1st_person_singular",
      },
    ],
    generation_status: "complete",
    ready: true,
  };
}

async function _flush() {
  await act(async () => {
    await Promise.resolve();
  });
}

function _textValues(tree) {
  return tree.root.findAllByType(Text).map((node) => node.props.children);
}

function _pressText(tree, label) {
  const node = tree.root.findAllByType(Text).find((text) => text.props.children === label);
  if (!node) throw new Error(`Text not found: ${label}`);
  let pressable = node.parent;
  while (pressable && typeof pressable.props.onPress !== "function") {
    pressable = pressable.parent;
  }
  if (!pressable) throw new Error(`Pressable not found for: ${label}`);
  pressable.props.onPress();
}

describe("ProduceSession card preparation", () => {
  beforeEach(() => {
    jest.clearAllMocks();
    jest.spyOn(Alert, "alert").mockImplementation(() => {});
    jest.spyOn(console, "warn").mockImplementation(() => {});
    productionSettings.loadActiveTenses.mockResolvedValue([
      "presente",
      "passato prossimo",
      "imperfetto",
      "futuro",
    ]);
    productionService.getDueWords.mockResolvedValue({ due: [_dueWord()] });
    productionService.getBaseline.mockResolvedValue({});
    productionService.recordAttempt.mockResolvedValue({ ok: true });
    productionService.getReadyCard.mockResolvedValue({
      key: "abbastanza",
      translation: "enough",
      generation_status: "pending",
      ready: false,
    });
    productionService.isReadyProductionCard.mockReturnValue(false);
  });

  afterEach(() => {
    Alert.alert.mockRestore();
    console.warn.mockRestore();
  });

  test("unready cards block with retry instead of ending a zero-attempt session", async () => {
    let tree;
    await act(async () => {
      tree = renderer.create(<ProduceSession onExit={jest.fn()} />);
    });
    await _flush();

    await act(async () => {
      _pressText(tree, "Start Session");
    });
    await _flush();

    const texts = _textValues(tree);
    expect(texts).toContain("Practice sentence is still being prepared.");
    expect(texts).not.toContain("Practice sentence for abbastanza is still being prepared.");
    expect(texts).toContain("Try again");
    expect(texts).toContain("Skip this word");
    expect(texts).not.toContain("Session Complete");
  });

  test("initial load errors render a safe retry state", async () => {
    const onExit = jest.fn();
    productionService.getDueWords.mockRejectedValueOnce(
      new Error("/home/example/production-due.json failed")
    );

    let tree;
    await act(async () => {
      tree = renderer.create(<ProduceSession onExit={onExit} />);
    });
    await _flush();

    const texts = _textValues(tree);
    expect(texts).toContain("Production practice unavailable");
    expect(texts).toContain("Could not load production practice. Please try again.");
    expect(texts).toContain("Try again");
    expect(texts).toContain("Back");
    expect(texts).not.toContain("/home/example/production-due.json failed");

    act(() => {
      _pressText(tree, "Back");
    });
    expect(onExit).toHaveBeenCalledTimes(1);
  });

  test("retrying an unready card advances to retrieval-first recall", async () => {
    productionService.getReadyCard
      .mockResolvedValueOnce({
        key: "abbastanza",
        translation: "enough",
        generation_status: "pending",
        ready: false,
      })
      .mockResolvedValueOnce({
        key: "abbastanza",
        translation: "enough",
        anchor_sentence: "Ho abbastanza tempo per studiare.",
        anchor_sentence_en: "I have enough time to study.",
        production_prompts: [
          {
            prompt_en: "Say that you have enough time to study.",
            target_it: "Ho abbastanza tempo per studiare.",
          },
        ],
        generation_status: "complete",
        ready: true,
      });
    productionService.isReadyProductionCard
      .mockReturnValueOnce(false)
      .mockReturnValueOnce(true);

    let tree;
    await act(async () => {
      tree = renderer.create(<ProduceSession onExit={jest.fn()} />);
    });
    await _flush();

    await act(async () => {
      _pressText(tree, "Start Session");
    });
    await _flush();

    await act(async () => {
      _pressText(tree, "Try again");
    });
    await _flush();

    const texts = _textValues(tree);
    expect(texts).toContain("Sentence Recall");
    expect(texts).toContain("Say this sentence in Italian:");
    expect(texts).toContain("I have enough time to study.");
    expect(texts).not.toContain("Ho abbastanza tempo per studiare.");
    expect(texts).not.toContain("Session Complete");
  });

  test("card preparation errors hide raw backend details", async () => {
    productionService.getReadyCard.mockRejectedValueOnce(
      new Error("/home/example/prod-card.json traceback")
    );

    let tree;
    await act(async () => {
      tree = renderer.create(<ProduceSession onExit={jest.fn()} />);
    });
    await _flush();

    await act(async () => {
      _pressText(tree, "Start Session");
    });
    await _flush();

    const texts = _textValues(tree);
    expect(texts).toContain("Could not prepare practice. Please try again.");
    expect(texts).not.toContain("/home/example/prod-card.json traceback");
  });

  test("attempt recording errors hide raw backend details", async () => {
    productionService.getReadyCard.mockResolvedValue(_readyCard());
    productionService.isReadyProductionCard.mockReturnValue(true);
    productionService.recordAttempt.mockRejectedValueOnce(
      new Error("Traceback: /tmp/attempts.jsonl failed")
    );

    let tree;
    await act(async () => {
      tree = renderer.create(<ProduceSession onExit={jest.fn()} />);
    });
    await _flush();

    await act(async () => {
      _pressText(tree, "Start Session");
    });
    await _flush();

    await act(async () => {
      await _pressText(tree, "Mock Pass");
    });
    await _flush();

    const texts = _textValues(tree);
    expect(texts).not.toContain("Traceback: /tmp/attempts.jsonl failed");
    expect(Alert.alert).toHaveBeenCalledWith(
      "Attempt not recorded",
      "Could not record this attempt. Please try again."
    );
  });

  test("failed attempts keep retrying with monotonic attempt numbers", async () => {
    productionService.getReadyCard.mockResolvedValue(_readyCard());
    productionService.isReadyProductionCard.mockReturnValue(true);

    let tree;
    await act(async () => {
      tree = renderer.create(<ProduceSession onExit={jest.fn()} />);
    });
    await _flush();

    await act(async () => {
      _pressText(tree, "Start Session");
    });
    await _flush();

    await act(async () => {
      await _pressText(tree, "Mock Fail");
    });
    await act(async () => {
      await _pressText(tree, "Mock Fail");
    });
    await act(async () => {
      await _pressText(tree, "Mock Fail");
    });

    expect(_textValues(tree)).toContain("Sentence Recall");
    expect(productionService.recordAttempt.mock.calls.map(([payload]) => payload.attemptNumber))
      .toEqual([1, 2, 3]);
    expect(productionService.recordAttempt.mock.calls.map(([payload]) => payload.grade))
      .toEqual(["again", "again", "again"]);
  });

  test("base success starts three variation prompts without resetting attempt numbers", async () => {
    productionService.getReadyCard.mockResolvedValue(_readyCard());
    productionService.isReadyProductionCard.mockReturnValue(true);

    let tree;
    await act(async () => {
      tree = renderer.create(<ProduceSession onExit={jest.fn()} />);
    });
    await _flush();

    await act(async () => {
      _pressText(tree, "Start Session");
    });
    await _flush();

    await act(async () => {
      await _pressText(tree, "Mock Pass");
    });
    expect(_textValues(tree)).toContain("Say that you have enough time today.");

    await act(async () => {
      await _pressText(tree, "Mock Variation Pass");
    });
    expect(_textValues(tree)).toContain("Say that he had enough time yesterday.");

    await act(async () => {
      await _pressText(tree, "Mock Variation Pass");
    });
    expect(_textValues(tree)).toContain("Say that we had enough time before.");

    await act(async () => {
      await _pressText(tree, "Mock Variation Pass");
    });

    expect(productionService.recordAttempt.mock.calls.map(([payload]) => payload.attemptNumber))
      .toEqual([1, 2, 3, 4]);
    expect(productionService.recordAttempt.mock.calls.map(([payload]) => payload.promptType))
      .toEqual(["anchor_recall", "variation", "variation", "variation"]);
  });

  test("variation prompts respect active tense settings and exclude untagged prompts", async () => {
    productionSettings.loadActiveTenses.mockResolvedValue(["passato prossimo"]);
    productionService.getReadyCard.mockResolvedValue({
      ..._readyCard(),
      production_prompts: [
        {
          type: "variation",
          prompt_en: "Say that you have enough time today.",
          target_it: "Ho abbastanza tempo oggi.",
          person: "1st_person_singular",
        },
        {
          type: "variation",
          prompt_en: "Say that you have enough time now.",
          target_it: "Ho abbastanza tempo adesso.",
          tense: "presente",
          person: "1st_person_singular",
        },
        {
          type: "variation",
          prompt_en: "Say that he had enough time yesterday.",
          target_it: "Ha avuto abbastanza tempo ieri.",
          tense: "passato prossimo",
          person: "3rd_person_singular",
        },
      ],
    });
    productionService.isReadyProductionCard.mockReturnValue(true);

    let tree;
    await act(async () => {
      tree = renderer.create(<ProduceSession onExit={jest.fn()} />);
    });
    await _flush();

    await act(async () => {
      _pressText(tree, "Start Session");
    });
    await _flush();

    await act(async () => {
      await _pressText(tree, "Mock Pass");
    });

    const texts = _textValues(tree);
    expect(texts).toContain("Say that he had enough time yesterday.");
    expect(texts).not.toContain("Say that you have enough time today.");
    expect(texts).not.toContain("Say that you have enough time now.");
  });

  test("skipping during variation advances without recording a variation pass", async () => {
    productionService.getReadyCard.mockResolvedValue(_readyCard());
    productionService.isReadyProductionCard.mockReturnValue(true);

    let tree;
    await act(async () => {
      tree = renderer.create(<ProduceSession onExit={jest.fn()} />);
    });
    await _flush();

    await act(async () => {
      _pressText(tree, "Start Session");
    });
    await _flush();

    await act(async () => {
      await _pressText(tree, "Mock Pass");
    });
    await act(async () => {
      _pressText(tree, "Skip this word");
    });
    await _flush();

    expect(productionService.recordAttempt).toHaveBeenCalledTimes(1);
    expect(_textValues(tree)).toContain("Session Complete");
  });
});
