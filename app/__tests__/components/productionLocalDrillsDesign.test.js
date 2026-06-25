import React from 'react';
import renderer, { act } from 'react-test-renderer';
import { Text, TextInput } from 'react-native';
import ClozeScreen from '../../components/production/ClozeScreen';
import FastPhraseScreen from '../../components/production/FastPhraseScreen';
import useItalianSpeechInput from '../../hooks/useItalianSpeechInput';
import { logError } from '../../services/analytics';

const mockSpeechState = {
  transcript: '',
  isListening: false,
  error: null,
  start: jest.fn(async () => true),
  stop: jest.fn(() => ''),
  reset: jest.fn(),
  getTranscript: jest.fn(() => ''),
};

jest.mock('../../hooks/useItalianSpeechInput', () => jest.fn(() => mockSpeechState));

jest.mock('../../services/analytics', () => ({
  logError: jest.fn(),
}));

function flattenText(value) {
  if (Array.isArray(value)) {
    return value.map(flattenText).join('');
  }
  if (typeof value === 'string' || typeof value === 'number') {
    return String(value);
  }
  return '';
}

function textValues(tree) {
  return tree.root.findAllByType(Text).map((node) => flattenText(node.props.children));
}

function pressByLabel(tree, label) {
  const matches = tree.root.findAll((node) =>
    node.props.accessibilityRole === 'button'
      && node.props.accessibilityLabel === label
      && typeof node.props.onPress === 'function'
  );
  if (matches.length !== 1) {
    throw new Error(`Expected one button for ${label}, found ${matches.length}`);
  }
  return matches[0].props.onPress();
}

describe('production local drill design integration', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    Object.assign(mockSpeechState, {
      transcript: '',
      isListening: false,
      error: null,
      start: jest.fn(async () => true),
      stop: jest.fn(() => ''),
      reset: jest.fn(),
      getTranscript: jest.fn(() => ''),
    });
    useItalianSpeechInput.mockImplementation(() => mockSpeechState);
  });

  test('cloze preserves local grading, retry feedback, continue, and skip actions', () => {
    const onResult = jest.fn();
    const onRipcord = jest.fn();
    let tree;
    act(() => {
      tree = renderer.create(
        <ClozeScreen
          drill={{
            sentence: 'Io ___ al mercato.',
            prompt: 'Present tense of andare.',
            target_word: 'vado',
          }}
          attemptNumber={3}
          onResult={onResult}
          onRipcord={onRipcord}
        />
      );
    });

    expect(textValues(tree)).toEqual(expect.arrayContaining([
      'Fill in the blank',
      'Present tense of andare.',
      'Check',
      'Skip this word',
    ]));

    act(() => {
      tree.root.findByType(TextInput).props.onChangeText('vado');
    });
    act(() => {
      pressByLabel(tree, 'Check');
    });

    expect(textValues(tree)).toEqual(expect.arrayContaining([
      'Correct!',
      'You typed: vado',
      'Answer: vado',
      'Continue',
    ]));

    act(() => {
      pressByLabel(tree, 'Continue');
    });
    expect(onResult).toHaveBeenCalledWith(expect.objectContaining({
      attemptNumber: 3,
      grade: 'correct',
      inputMode: 'text',
      userInput: 'vado',
    }));

    act(() => {
      pressByLabel(tree, 'Skip this word');
    });
    expect(onRipcord).toHaveBeenCalledTimes(1);
  });

  test('fast phrase preserves voice grading and mapped result payload', async () => {
    const onResult = jest.fn();
    Object.assign(mockSpeechState, {
      transcript: 'ciao',
      isListening: true,
      stop: jest.fn(() => 'ciao'),
      getTranscript: jest.fn(() => 'ciao'),
    });

    let tree;
    await act(async () => {
      tree = renderer.create(
        <FastPhraseScreen
          drill={{ prompt: 'Say hello.', target_phrase: 'ciao' }}
          attemptNumber={2}
          onResult={onResult}
          onRipcord={() => {}}
        />
      );
    });

    expect(textValues(tree)).toEqual(expect.arrayContaining([
      'Fast Phrase',
      'Say hello.',
      'Stop and check',
      'ciao',
      'Skip this word',
    ]));

    await act(async () => {
      await pressByLabel(tree, 'Stop and check');
    });

    expect(textValues(tree)).toEqual(expect.arrayContaining([
      'Good!',
      'You said: ciao',
      'Expected: ciao',
      'Continue',
    ]));

    act(() => {
      pressByLabel(tree, 'Continue');
    });
    expect(onResult).toHaveBeenCalledWith(expect.objectContaining({
      attemptNumber: 2,
      grade: 'good',
      inputMode: 'voice',
      userInput: 'ciao',
    }));
  });

  test('fast phrase hides raw speech errors while logging details', async () => {
    Object.assign(mockSpeechState, {
      error: 'Error: /home/example/token.txt failed',
    });

    let tree;
    await act(async () => {
      tree = renderer.create(
        <FastPhraseScreen
          drill={{ prompt: 'Say hello.', target_phrase: 'ciao' }}
          attemptNumber={1}
          onResult={() => {}}
          onRipcord={() => {}}
        />
      );
    });

    const renderedText = JSON.stringify(textValues(tree));
    expect(renderedText).toContain('Voice lookup failed. Please try again.');
    expect(renderedText).not.toContain('/home/example/token.txt');
    expect(logError).toHaveBeenCalledWith(expect.any(Error), { context: 'fast_phrase_speech' });
  });

  test('fast phrase surfaces missing target data without submitting a result', async () => {
    const onResult = jest.fn();
    Object.assign(mockSpeechState, {
      transcript: 'ciao',
      isListening: true,
      stop: jest.fn(() => 'ciao'),
      getTranscript: jest.fn(() => 'ciao'),
    });

    let tree;
    await act(async () => {
      tree = renderer.create(
        <FastPhraseScreen
          drill={{ prompt: 'Say hello.' }}
          attemptNumber={1}
          onResult={onResult}
          onRipcord={() => {}}
        />
      );
    });

    await act(async () => {
      await pressByLabel(tree, 'Stop and check');
    });

    expect(textValues(tree)).toContain('This drill is missing its target phrase. Skip it for now.');
    expect(onResult).not.toHaveBeenCalled();
  });

  test('fast phrase gives local no-speech notice precedence over hook errors', async () => {
    Object.assign(mockSpeechState, {
      error: 'Network request failed',
      isListening: true,
      stop: jest.fn(() => ''),
      getTranscript: jest.fn(() => ''),
    });

    let tree;
    await act(async () => {
      tree = renderer.create(
        <FastPhraseScreen
          drill={{ prompt: 'Say hello.', target_phrase: 'ciao' }}
          attemptNumber={1}
          onResult={() => {}}
          onRipcord={() => {}}
        />
      );
    });

    await act(async () => {
      await pressByLabel(tree, 'Stop and check');
    });

    const renderedText = JSON.stringify(textValues(tree));
    expect(renderedText).toContain("I didn't catch that. Tap Speak and try again.");
    expect(renderedText).not.toContain('Voice lookup needs a working connection. Please try again.');
  });
});
