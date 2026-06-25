import React from 'react';
import renderer, { act } from 'react-test-renderer';
import { Text, TextInput } from 'react-native';
import DictionaryScreen from '../../components/DictionaryScreen';
import TappableText from '../../components/TappableText';
import TranslationPopup from '../../components/TranslationPopup';
import TranslationResult from '../../components/TranslationResult';
import { analyzeWord, markB1Priority, saveWord } from '../../services/translationService';
import { logError } from '../../services/analytics';
import useItalianSpeechInput from '../../hooks/useItalianSpeechInput';
import { colors } from '../../theme/tokens';

const mockSpeechState = {
  error: null,
  getTranscript: jest.fn(() => ''),
  isListening: false,
  start: jest.fn(),
  stop: jest.fn(() => ''),
};

jest.mock('../../services/translationService', () => {
  const actual = jest.requireActual('../../services/translationService');
  return {
    analyzeWord: jest.fn(),
    saveWord: jest.fn(),
    markB1Priority: jest.fn(),
    priorityFromAnalysis: actual.priorityFromAnalysis,
    priorityFromSaveResult: actual.priorityFromSaveResult,
    reviewFlagMessageFromSaveResult: actual.reviewFlagMessageFromSaveResult,
  };
});

jest.mock('../../hooks/useItalianSpeechInput', () => jest.fn(() => mockSpeechState));

jest.mock('../../services/analytics', () => ({
  logError: jest.fn(),
}));

const analysis = {
  translation: 'we go',
  example_sentence: 'Andiamo al mercato.',
  example_translation: 'We are going to the market.',
  verb_analysis: {
    is_verb: true,
    infinitive: 'andare',
    tense_description: 'present indicative',
    past_participle: 'andato',
    passato_prossimo_auxiliary: 'essere',
    passato_prossimo_example: 'siamo andati',
  },
};

async function flush() {
  await act(async () => {
    await Promise.resolve();
    await Promise.resolve();
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

function pressByLabel(tree, label) {
  const matches = Array.from(new Set(tree.root
    .findAll((node) => node.props.accessibilityLabel === label)
    .map((node) => {
      let current = node;
      while (current && typeof current.props.onPress !== 'function') {
        current = current.parent;
      }
      return current?.props.accessibilityRole === 'button' ? current : null;
    })
    .filter(Boolean)));
  if (matches.length !== 1) {
    throw new Error(`Expected one button for ${label}, found ${matches.length}`);
  }
  return matches[0].props.onPress();
}

function textValues(tree) {
  return tree.root.findAllByType(Text).map((node) => node.props.children);
}

describe('dictionary and translation design integration', () => {
  let mountedTrees;

  beforeEach(() => {
    jest.clearAllMocks();
    mountedTrees = [];
    analyzeWord.mockResolvedValue(analysis);
    saveWord.mockResolvedValue({ srs: { lookup_count: 2 } });
    useItalianSpeechInput.mockImplementation(() => mockSpeechState);
  });

  afterEach(() => {
    act(() => {
      mountedTrees.forEach((tree) => tree.unmount());
    });
  });

  test('translates and saves from the tokenized dictionary surface', async () => {
    let tree;
    await act(async () => {
      tree = renderer.create(<DictionaryScreen />);
    });
    mountedTrees.push(tree);

    const input = tree.root.findByType(TextInput);
    await act(async () => {
      input.props.onChangeText('andiamo');
    });
    await act(async () => {
      await pressByLabel(tree, 'Translate');
    });
    await flush();

    expect(analyzeWord).toHaveBeenCalledWith('andiamo');
    expect(textValues(tree)).toEqual(expect.arrayContaining([
      'we go',
      'Example',
      'Andiamo al mercato.',
      'Save to Vocabulary',
    ]));

    await act(async () => {
      await pressByLabel(tree, 'Save to Vocabulary');
    });
    await flush();

    expect(saveWord).toHaveBeenCalledWith(analysis, 'andiamo');
    expect(textValues(tree)).toEqual(expect.arrayContaining([
      'Saved',
      'Looked up 2x — flagged for review',
    ]));
  });

  test('popup preserves selected-word lookup, save, and close actions', async () => {
    const onClose = jest.fn();
    let tree;
    await act(async () => {
      tree = renderer.create(
        <TranslationPopup word="andiamo" visible onClose={onClose} />
      );
    });
    mountedTrees.push(tree);
    await flush();

    expect(analyzeWord).toHaveBeenCalledWith('andiamo');
    expect(textValues(tree)).toEqual(expect.arrayContaining([
      'andiamo',
      'we go',
      'Save to Vocabulary',
    ]));

    await act(async () => {
      await pressByLabel(tree, 'Save to Vocabulary');
    });
    expect(saveWord).toHaveBeenCalledWith(analysis, 'andiamo');
    expect(textValues(tree)).toEqual(expect.arrayContaining([
      'Saved',
      'Looked up 2x — flagged for review',
    ]));

    act(() => {
      pressByLabel(tree, 'Close translation');
    });
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  test('B1 priority buttons show on lookup and tapping saves then marks', async () => {
    saveWord.mockResolvedValueOnce({
      srs: {
        canonical_key: 'andiamo',
        priority: 'B1_CORE',
        b1_metadata: { priority: 'B1_CORE' },
      },
    });
    markB1Priority.mockResolvedValueOnce({ status: 'updated', priority: 'B1_PLUS' });

    let tree;
    await act(async () => {
      tree = renderer.create(
        <TranslationPopup word="andiamo" visible onClose={() => {}} />
      );
    });
    mountedTrees.push(tree);
    await flush();

    // Buttons appear immediately on lookup, before any save.
    expect(textValues(tree)).toEqual(expect.arrayContaining([
      'B1 priority',
      'Core',
      'Plus',
      'N/A',
    ]));
    expect(saveWord).not.toHaveBeenCalled();

    // Tapping a priority saves the word first (to create the SRS entry), then marks it.
    await act(async () => {
      await pressByLabel(tree, 'Mark as B1 Plus');
    });
    await flush();

    expect(saveWord).toHaveBeenCalledWith(analysis, 'andiamo');
    expect(markB1Priority).toHaveBeenCalledWith('andiamo', 'B1_PLUS');
  });

  test('dictionary lookup errors are logged without exposing raw backend text', async () => {
    analyzeWord.mockRejectedValueOnce(new Error('Error: /home/example/token.txt failed'));
    let tree;
    await act(async () => {
      tree = renderer.create(<DictionaryScreen />);
    });
    mountedTrees.push(tree);

    const input = tree.root.findByType(TextInput);
    await act(async () => {
      input.props.onChangeText('andiamo');
    });
    await act(async () => {
      await pressByLabel(tree, 'Translate');
    });
    await flush();

    const renderedText = JSON.stringify(textValues(tree));
    expect(renderedText).toContain('Translation failed. Please try again.');
    expect(renderedText).not.toContain('/home/example/token.txt');
    expect(logError).toHaveBeenCalledWith(expect.any(Error), { context: 'dictionary_lookup' });
  });

  test('speech permission errors keep an actionable safe message', async () => {
    useItalianSpeechInput.mockImplementationOnce(() => ({
      ...mockSpeechState,
      error: 'Microphone permission required',
    }));
    let tree;
    await act(async () => {
      tree = renderer.create(<DictionaryScreen />);
    });
    mountedTrees.push(tree);
    await flush();

    expect(textValues(tree)).toContain('Microphone permission is required for voice lookup.');
    expect(logError).toHaveBeenCalledWith(expect.any(Error), { context: 'dictionary_speech' });
  });

  test('translation errors do not expose raw backend exception text', async () => {
    let tree;
    act(() => {
      tree = renderer.create(
        <TranslationResult
          error={new Error('Error: /home/example/token.txt failed at analyzeWord')}
          onRetry={() => {}}
        />
      );
    });
    mountedTrees.push(tree);

    const renderedText = JSON.stringify(textValues(tree));
    expect(renderedText).toContain('Something went wrong. Please try again.');
    expect(renderedText).not.toContain('/home/example/token.txt');
    expect(textValues(tree)).toContain('Retry');
  });

  test('selected tappable words use the Andiamo highlight token', () => {
    const onWordPress = jest.fn();
    let tree;
    act(() => {
      tree = renderer.create(
        <TappableText text="ciao mondo" selectedIndices={[1]} onWordPress={onWordPress} />
      );
    });
    mountedTrees.push(tree);

    const mondo = tree.root.findAllByType(Text).find(
      (node) => node.props.children === 'mondo'
    );
    expect(mondo.props.style).toEqual(expect.objectContaining({
      backgroundColor: colors.infoSoft,
    }));

    act(() => {
      mondo.props.onPress();
    });
    expect(onWordPress).toHaveBeenCalledWith(1);
  });
});
