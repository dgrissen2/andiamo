import React from "react";
import renderer, { act } from "react-test-renderer";
import useItalianSpeechInput from "../../hooks/useItalianSpeechInput";
import { ExpoSpeechRecognitionModule } from "@jamsch/expo-speech-recognition";

const mockHandlers = {};

jest.mock("@jamsch/expo-speech-recognition", () => ({
  ExpoSpeechRecognitionModule: {
    requestPermissionsAsync: jest.fn(async () => ({ granted: true })),
    start: jest.fn(),
    stop: jest.fn(),
  },
  useSpeechRecognitionEvent: jest.fn((event, handler) => {
    mockHandlers[event] = handler;
  }),
}));

let speech;

function Harness({ options }) {
  speech = useItalianSpeechInput(options);
  return null;
}

async function renderHarness(options) {
  await act(async () => {
    renderer.create(<Harness options={options} />);
  });
}

describe("useItalianSpeechInput", () => {
  beforeEach(() => {
    jest.clearAllMocks();
    Object.keys(mockHandlers).forEach((key) => delete mockHandlers[key]);
    speech = null;
  });

  test("manual mode does not submit on native final results", async () => {
    const onFinal = jest.fn();
    const onResult = jest.fn();
    await renderHarness({ onFinal, onResult, submitOnFinal: false });

    await act(async () => {
      await speech.start();
    });
    act(() => {
      mockHandlers.result({
        isFinal: true,
        results: [{ transcript: "Ho rimandato" }],
      });
    });
    act(() => {
      mockHandlers.result({
        isFinal: true,
        results: [{ transcript: "comunque l'appuntamento" }],
      });
    });

    expect(onFinal).not.toHaveBeenCalled();
    expect(onResult).toHaveBeenLastCalledWith(
      "Ho rimandato comunque l'appuntamento",
      true
    );
    expect(speech.getTranscript()).toBe("Ho rimandato comunque l'appuntamento");
  });

  test("start passes dictation options for long-form Produce speech", async () => {
    await renderHarness({
      submitOnFinal: false,
      continuous: true,
      restartOnEnd: true,
      iosTaskHint: "dictation",
      androidLanguageModel: "free_form",
    });

    await act(async () => {
      await speech.start();
    });

    expect(ExpoSpeechRecognitionModule.start).toHaveBeenCalledWith(
      expect.objectContaining({
        lang: "it-IT",
        interimResults: true,
        continuous: true,
        iosTaskHint: "dictation",
        androidIntentOptions: { EXTRA_LANGUAGE_MODEL: "free_form" },
      })
    );
  });

  test("default mode still submits native final results", async () => {
    const onFinal = jest.fn();
    await renderHarness({ onFinal });

    act(() => {
      mockHandlers.result({
        isFinal: true,
        results: [{ transcript: "abbastanza" }],
      });
    });

    expect(onFinal).toHaveBeenCalledWith("abbastanza");
  });
});
