import React from 'react';
import renderer, { act } from 'react-test-renderer';
import { Text, TextInput } from 'react-native';
import AnchorRecallScreen from '../../components/production/AnchorRecallScreen';
import FlexibleDrillScreen from '../../components/production/FlexibleDrillScreen';
import useItalianSpeechInput from '../../hooks/useItalianSpeechInput';
import * as productionService from '../../services/productionService';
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

jest.mock('../../services/productionService', () => ({
  evaluate: jest.fn(),
}));

jest.mock('../../utils/idempotency', () => ({
  freshAttemptId: jest.fn(() => 'attempt-1'),
  freshEvaluationId: jest.fn(() => 'eval-1'),
}));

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

describe('production evaluator drill design integration', () => {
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

  test('anchor recall preserves text evaluation, continue payload, and skip action', async () => {
    const onResult = jest.fn();
    const onRipcord = jest.fn();
    productionService.evaluate.mockResolvedValue({
      grade: 'correct',
      evaluation_id: 'eval-anchor',
      feedback: 'That works.',
    });
    let tree;
    await act(async () => {
      tree = renderer.create(
        <AnchorRecallScreen
          card={{
            key: 'andare',
            anchor_sentence: 'Vado al mercato.',
            anchor_sentence_en: 'I go to the market.',
            translation: 'to go',
          }}
          inputMode="text"
          attemptNumber={4}
          onResult={onResult}
          onRipcord={onRipcord}
        />
      );
    });

    expect(textValues(tree)).toEqual(expect.arrayContaining([
      'Sentence Recall',
      'Say this sentence in Italian:',
      'I go to the market.',
      'Check',
      'Skip this word',
    ]));

    await act(async () => {
      tree.root.findByType(TextInput).props.onChangeText('Vado al mercato.');
    });
    await act(async () => {
      await pressByLabel(tree, 'Check');
    });

    expect(productionService.evaluate).toHaveBeenCalledWith(expect.objectContaining({
      inputMode: 'text',
      userAnswer: 'Vado al mercato.',
      promptText: 'I go to the market.',
      targetIt: 'Vado al mercato.',
    }));

    expect(textValues(tree)).toEqual(expect.arrayContaining([
      'Correct!',
      'You wrote: Vado al mercato.',
      'That works.',
      'Sample answer: Vado al mercato.',
      'Continue',
    ]));

    await act(async () => {
      pressByLabel(tree, 'Continue');
    });
    expect(onResult).toHaveBeenCalledWith(expect.objectContaining({
      attemptNumber: 4,
      evaluationId: 'eval-anchor',
      evaluationSource: 'llm',
      grade: 'correct',
      inputMode: 'text',
      retryRequested: false,
      userInput: 'Vado al mercato.',
    }));

    await act(async () => {
      pressByLabel(tree, 'Skip this word');
    });
    expect(onRipcord).toHaveBeenCalledTimes(1);
  });

  test('anchor recall hides raw speech errors while logging details', async () => {
    Object.assign(mockSpeechState, {
      error: 'Error: /home/example/token.txt failed',
    });

    let tree;
    await act(async () => {
      tree = renderer.create(
        <AnchorRecallScreen
          card={{
            key: 'andare',
            anchor_sentence: 'Vado.',
            translation: 'I go.',
          }}
          inputMode="voice"
          attemptNumber={1}
          onResult={() => {}}
          onRipcord={() => {}}
        />
      );
    });

    const renderedText = JSON.stringify(textValues(tree));
    expect(renderedText).toContain('Voice lookup failed. Please try again.');
    expect(renderedText).not.toContain('/home/example/token.txt');
    expect(logError).toHaveBeenCalledWith(expect.any(Error), { context: 'anchor_recall_speech' });
  });

  test('flexible drill preserves LLM text evaluation and continue payload', async () => {
    const onResult = jest.fn();
    productionService.evaluate.mockResolvedValue({
      grade: 'correct',
      evaluation_id: 'eval-1',
      feedback: 'Natural answer.',
    });

    let tree;
    await act(async () => {
      tree = renderer.create(
        <FlexibleDrillScreen
          drillType="variation"
          card={{ key: 'rimandare', translation: 'to postpone' }}
          prompt={{
            prompt_en: 'Say that you postponed the meeting.',
            target_it: 'Ho rimandato la riunione.',
          }}
          attemptNumber={3}
          onResult={onResult}
          onRipcord={() => {}}
        />
      );
    });

    expect(textValues(tree)).toEqual(expect.arrayContaining([
      'Variation',
      'Say that you postponed the meeting.',
      'Write the English cue in Italian. Keep the tense, subject, and facts.',
      'Submit',
      'Skip this word',
    ]));

    await act(async () => {
      tree.root.findByType(TextInput).props.onChangeText('Ho rimandato la riunione.');
    });
    await act(async () => {
      await pressByLabel(tree, 'Submit');
    });

    expect(productionService.evaluate).toHaveBeenCalledWith(expect.objectContaining({
      inputMode: 'text',
      userAnswer: 'Ho rimandato la riunione.',
      promptText: 'Say that you postponed the meeting.',
      targetIt: 'Ho rimandato la riunione.',
    }));
    expect(textValues(tree)).toEqual(expect.arrayContaining([
      'Correct!',
      'You wrote: Ho rimandato la riunione.',
      'Natural answer.',
      'Continue',
    ]));

    act(() => {
      pressByLabel(tree, 'Continue');
    });
    expect(onResult).toHaveBeenCalledWith(expect.objectContaining({
      attemptNumber: 3,
      evaluationId: 'eval-1',
      evaluationSource: 'llm',
      grade: 'correct',
      inputMode: 'text',
      retryRequested: false,
    }));
  });
});
