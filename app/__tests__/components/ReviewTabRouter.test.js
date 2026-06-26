import React from "react";
import { Text } from "react-native";
import renderer, { act } from "react-test-renderer";

import ReviewTabRouter from "../../components/ReviewTabRouter";
import { isEnabled } from "../../utils/featureFlags";

jest.mock("../../utils/featureFlags", () => ({
  isEnabled: jest.fn(),
}));

jest.mock("../../components/ReviewScreen", () => function MockReviewScreen() {
  const React = require("react");
  const { Text } = require("react-native");
  return React.createElement(Text, null, "Recognize Screen");
});

jest.mock("../../components/review/DailyReview", () => function MockDailyReview() {
  const React = require("react");
  const { Text } = require("react-native");
  return React.createElement(Text, null, "Daily Review");
});

jest.mock("../../components/production/ProduceSession", () => function MockProduceSession() {
  const React = require("react");
  const { Text } = require("react-native");
  return React.createElement(Text, null, "Audio Produce");
});

jest.mock("../../components/produce/ConjugationProduceScreen", () => (
  function MockConjugationProduceScreen() {
    const React = require("react");
    const { Text } = require("react-native");
    return React.createElement(Text, null, "Conjugation Produce");
  }
));

function textValues(tree) {
  return tree.root.findAllByType(Text).map((node) => node.props.children);
}

describe("ReviewTabRouter", () => {
  beforeEach(() => {
    jest.clearAllMocks();
    isEnabled.mockImplementation((flag) => flag === "ANCHOR_SESSION_ENABLED");
  });

  test("opens the conjugation Produce screen by default", () => {
    let tree;
    act(() => {
      tree = renderer.create(<ReviewTabRouter />);
    });

    const control = tree.root.findByProps({ accessibilityLabel: "Review mode" });
    act(() => {
      control.props.onChange("produce");
    });

    expect(textValues(tree)).toContain("Conjugation Produce");
    expect(textValues(tree)).not.toContain("Audio Produce");
  });
});
