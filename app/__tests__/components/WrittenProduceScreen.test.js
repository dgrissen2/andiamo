import React from "react";
import renderer, { act } from "react-test-renderer";
import { Text, TextInput } from "react-native";
import WrittenProduceScreen from "../../components/produce/WrittenProduceScreen";
import * as writtenProduceService from "../../services/writtenProduceService";
import * as writtenProduceSettings from "../../services/writtenProduceSettings";

jest.mock("../../services/writtenProduceService", () => ({
  getWrittenProduceWordPool: jest.fn(),
}));

jest.mock("../../services/writtenProduceSettings", () => ({
  loadWrittenProduceSettings: jest.fn(),
  saveWrittenProduceSettings: jest.fn(),
}));

async function flush() {
  await act(async () => {
    await Promise.resolve();
    await Promise.resolve();
  });
}

function flattenText(value) {
  if (Array.isArray(value)) return value.map(flattenText).join("");
  if (typeof value === "string" || typeof value === "number") return String(value);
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

const reviewed = (canonical_key, translation, b1_category = "daily_routine") => ({
  canonical_key,
  translation,
  review_count: 2,
  b1_metadata: { b1_category, priority: "B1_CORE" },
});

describe("WrittenProduceScreen", () => {
  beforeEach(() => {
    jest.clearAllMocks();
    jest.spyOn(console, "warn").mockImplementation(() => {});
    writtenProduceSettings.loadWrittenProduceSettings.mockResolvedValue({
      batchSize: 10,
      b1Priorities: ["B1_CORE", "B1_PLUS"],
      categories: [],
      tenses: ["presente"],
    });
    writtenProduceSettings.saveWrittenProduceSettings.mockImplementation(async (settings) => settings);
    writtenProduceService.getWrittenProduceWordPool.mockResolvedValue([
      reviewed("parlare", "to speak"),
      reviewed("amare", "to love"),
    ]);
  });

  afterEach(() => {
    console.warn.mockRestore();
  });

  test("renders a direct written produce exercise and checks verb plus preposition", async () => {
    let tree;
    await act(async () => {
      tree = renderer.create(<WrittenProduceScreen />);
    });
    await flush();

    expect(textValues(tree)).toEqual(expect.arrayContaining([
      "Produce",
      "English target",
      "I speak about my job today.",
      "presente · io",
      "?",
      "Check",
    ]));

    const input = tree.root.findByType(TextInput);
    await act(async () => {
      input.props.onChangeText("parlo");
    });

    await act(async () => {
      pressText(tree, "del");
    });

    await act(async () => {
      pressText(tree, "Check");
    });
    await flush();

    expect(textValues(tree)).toEqual(expect.arrayContaining([
      "Correct",
      "Io parlo del mio lavoro oggi",
      "Verb: parlo · Prep: del",
      "Next",
    ]));
  });

  test("advances through a set with cleared card state and final score", async () => {
    writtenProduceService.getWrittenProduceWordPool.mockResolvedValue([
      reviewed("parlare", "to speak"),
    ]);

    let tree;
    await act(async () => {
      tree = renderer.create(<WrittenProduceScreen />);
    });
    await flush();

    let input = tree.root.findByType(TextInput);
    await act(async () => {
      input.props.onChangeText("parlo");
    });
    await act(async () => {
      pressText(tree, "del");
    });
    await act(async () => {
      pressText(tree, "Check");
    });
    await flush();

    expect(textValues(tree)).toEqual(expect.arrayContaining(["Correct", "Next"]));

    await act(async () => {
      pressText(tree, "Next");
    });
    await flush();

    expect(textValues(tree)).toEqual(expect.arrayContaining(["2/3"]));
    input = tree.root.findByType(TextInput);
    expect(input.props.value).toBe("");

    await act(async () => {
      input.props.onChangeText("parla");
    });
    await act(async () => {
      pressText(tree, "del");
    });
    await act(async () => {
      pressText(tree, "Check");
    });
    await flush();

    await act(async () => {
      pressText(tree, "Next");
    });
    await flush();

    expect(textValues(tree)).toEqual(expect.arrayContaining(["3/3"]));
    input = tree.root.findByType(TextInput);
    expect(input.props.value).toBe("");

    await act(async () => {
      input.props.onChangeText("parliamo");
    });
    await act(async () => {
      pressText(tree, "del");
    });
    await act(async () => {
      pressText(tree, "Check");
    });
    await flush();

    expect(textValues(tree)).toEqual(expect.arrayContaining(["Correct", "Results"]));

    await act(async () => {
      pressText(tree, "Results");
    });
    await flush();

    expect(textValues(tree)).toEqual(expect.arrayContaining([
      "3/3",
      "sentences completed",
      "New set",
    ]));
  });

  test("settings expose batch size, reviewed categories, and tenses", async () => {
    let tree;
    await act(async () => {
      tree = renderer.create(<WrittenProduceScreen />);
    });
    await flush();

    await act(async () => {
      pressText(tree, "Settings");
    });
    await flush();

    expect(textValues(tree)).toEqual(expect.arrayContaining([
      "Produce Settings",
      "Words per set",
      "10",
      "20",
      "40",
      "B1 priority",
      "B1_CORE",
      "B1_PLUS",
      "B1_NA",
      "Vocab categories",
      "Daily Routine (2)",
      "Tenses",
      "presente",
      "passato prossimo",
      "Done",
    ]));
  });
});
