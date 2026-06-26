import React from 'react';
import renderer, { act } from 'react-test-renderer';
import { Alert, ScrollView, Text, TextInput } from 'react-native';
import * as SecureStore from 'expo-secure-store';
import * as DocumentPicker from 'expo-document-picker';
import NewLessonScreen from '../../components/NewLessonScreen';
import {
  fetchPlidaScenarioCategories,
  requestAudioImport,
  requestLessonGeneration,
  setServerPasscode,
} from '../../services/lessonGenerator';

jest.mock('expo-secure-store', () => ({
  getItemAsync: jest.fn(),
  setItemAsync: jest.fn(),
}));

jest.mock('expo-document-picker', () => ({
  getDocumentAsync: jest.fn(),
}));

jest.mock('../../services/lessonGenerator', () => ({
  DEFAULT_LEVEL_INSTRUCTIONS: 'Use B1 Italian.',
  VOICES: [
    { name: 'Luca', gender: 'M' },
    { name: 'Giulia', gender: 'F' },
  ],
  fetchPlidaScenarioCategories: jest.fn(),
  requestAudioImport: jest.fn(),
  requestLessonGeneration: jest.fn(),
  setServerPasscode: jest.fn(),
}));

jest.mock('../../services/analytics', () => ({
  logError: jest.fn(),
  trackLessonGenerationRequested: jest.fn(),
}));

jest.mock('../../contexts/ReviewSettingsContext', () => ({
  useReviewSettings: () => ({
    includeTags: [],
    tenses: ['passato prossimo', 'futuro semplice'],
  }),
}));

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
  const uniqueMatches = matches.filter((match, index) =>
    matches.findIndex((item) => item.props.onPress === match.props.onPress) === index
  );
  if (uniqueMatches.length !== 1) {
    throw new Error(`Expected one button for ${label}, found ${uniqueMatches.length}`);
  }
  return uniqueMatches[0].props.onPress();
}

function inputByPlaceholder(tree, placeholder) {
  return tree.root.findAllByType(TextInput).find(
    (input) => input.props.placeholder === placeholder
  );
}

function textValues(tree) {
  return tree.root.findAllByType(Text).map((node) => node.props.children);
}

describe('NewLessonScreen design integration', () => {
  let mountedTrees;

  beforeEach(() => {
    jest.clearAllMocks();
    mountedTrees = [];
    SecureStore.getItemAsync.mockResolvedValue(null);
    fetchPlidaScenarioCategories.mockResolvedValue({
      categories: [
        {
          category_id: 'telephone_calls',
          label: 'Telephone calls',
          tier: 'tier_1_extremely_common',
          description: 'Calls',
          subcategory_count: 5,
        },
      ],
    });
    requestLessonGeneration.mockResolvedValue({ job_id: 'job-1' });
    requestAudioImport.mockResolvedValue({ job_id: 'job-2' });
    DocumentPicker.getDocumentAsync.mockResolvedValue({
      canceled: false,
      assets: [{
        uri: 'file:///radio.mp3',
        name: 'radio.mp3',
        mimeType: 'audio/mpeg',
        size: 2048,
      }],
    });
  });

  afterEach(() => {
    act(() => {
      mountedTrees.forEach((tree) => tree.unmount());
    });
  });

  test('saves server passcode and starts lesson generation from the tokenized form', async () => {
    const onStartGeneration = jest.fn();
    let tree;

    await act(async () => {
      tree = renderer.create(
        <NewLessonScreen
          onBack={() => {}}
          onComplete={() => {}}
          activeJob={null}
          generatorError={null}
          onStartGeneration={onStartGeneration}
          onClearJob={() => {}}
        />
      );
    });
    mountedTrees.push(tree);
    await flush();

    await act(async () => {
      inputByPlaceholder(tree, 'Enter your server passcode').props.onChangeText('sk-test');
    });
    await act(async () => {
      await pressByLabel(tree, 'Save Passcode');
    });
    expect(setServerPasscode).toHaveBeenCalledWith('sk-test');

    await act(async () => {
      inputByPlaceholder(tree, 'e.g., ordering coffee at a bar').props.onChangeText('bar');
    });
    await act(async () => {
      await pressByLabel(tree, 'Generate Lesson');
    });

    expect(requestLessonGeneration).toHaveBeenCalledWith(expect.objectContaining({
      topic: 'bar',
      durationMinutes: 2,
      vocabDays: 0,
      voices: [],
    }));
    expect(onStartGeneration).toHaveBeenCalledWith('job-1', 'bar', 'generate');
  });

  test('starts lesson generation from a PLIDA category without a typed topic', async () => {
    SecureStore.getItemAsync.mockResolvedValue('sk-test');
    const onStartGeneration = jest.fn();
    let tree;

    await act(async () => {
      tree = renderer.create(
        <NewLessonScreen
          onBack={() => {}}
          onComplete={() => {}}
          activeJob={null}
          generatorError={null}
          onStartGeneration={onStartGeneration}
          onClearJob={() => {}}
        />
      );
    });
    mountedTrees.push(tree);
    await flush();

    await act(async () => {
      pressByLabel(tree, 'Use PLIDA category mode');
    });
    await act(async () => {
      pressByLabel(tree, 'Open PLIDA category menu');
    });
    await act(async () => {
      pressByLabel(tree, 'Select PLIDA category Telephone calls');
    });
    await act(async () => {
      await pressByLabel(tree, 'Generate Lesson');
    });

    expect(requestLessonGeneration).toHaveBeenCalledWith(expect.objectContaining({
      topic: '',
      description: '',
      plidaScenarioCategoryId: 'telephone_calls',
    }));
    expect(onStartGeneration).toHaveBeenCalledWith('job-1', 'Telephone calls', 'generate');
  });

  test('starts an imported audio lesson from a picked track', async () => {
    SecureStore.getItemAsync.mockResolvedValue('sk-test');
    const onStartGeneration = jest.fn();
    let tree;

    await act(async () => {
      tree = renderer.create(
        <NewLessonScreen
          onBack={() => {}}
          onComplete={() => {}}
          activeJob={null}
          generatorError={null}
          onStartGeneration={onStartGeneration}
          onClearJob={() => {}}
        />
      );
    });
    mountedTrees.push(tree);
    await flush();

    await act(async () => {
      pressByLabel(tree, 'Use audio import mode');
    });
    await act(async () => {
      await pressByLabel(tree, 'Choose audio file');
    });
    await act(async () => {
      await pressByLabel(tree, 'Import Audio Lesson');
    });

    expect(DocumentPicker.getDocumentAsync).toHaveBeenCalledWith(expect.objectContaining({
      copyToCacheDirectory: true,
      multiple: false,
    }));
    expect(requestAudioImport).toHaveBeenCalledWith(expect.objectContaining({
      audio: expect.objectContaining({ uri: 'file:///radio.mp3' }),
      title: 'radio',
      speakerCount: 1,
      quizTenses: ['passato prossimo', 'futuro semplice'],
    }));
    expect(onStartGeneration).toHaveBeenCalledWith('job-2', 'radio', 'import-audio');
  });

  test('starts an imported audio lesson from a podcast link', async () => {
    SecureStore.getItemAsync.mockResolvedValue('sk-test');
    const onStartGeneration = jest.fn();
    let tree;

    await act(async () => {
      tree = renderer.create(
        <NewLessonScreen
          onBack={() => {}}
          onComplete={() => {}}
          activeJob={null}
          generatorError={null}
          onStartGeneration={onStartGeneration}
          onClearJob={() => {}}
        />
      );
    });
    mountedTrees.push(tree);
    await flush();

    await act(async () => {
      pressByLabel(tree, 'Use audio import mode');
    });
    await act(async () => {
      pressByLabel(tree, 'Use podcast link import');
    });
    await act(async () => {
      inputByPlaceholder(tree, 'https://example.com/episode.mp3 or podcast RSS')
        .props.onChangeText('https://example.com/feed.xml');
      inputByPlaceholder(tree, 'e.g., Radio Locale interview')
        .props.onChangeText('Podcast puntata');
    });
    await act(async () => {
      await pressByLabel(tree, 'Import Audio Lesson');
    });

    expect(DocumentPicker.getDocumentAsync).not.toHaveBeenCalled();
    expect(requestAudioImport).toHaveBeenCalledWith(expect.objectContaining({
      audio: null,
      audioUrl: 'https://example.com/feed.xml',
      title: 'Podcast puntata',
      speakerCount: 1,
      quizTenses: ['passato prossimo', 'futuro semplice'],
    }));
    expect(onStartGeneration).toHaveBeenCalledWith(
      'job-2',
      'Podcast puntata',
      'import-audio'
    );
  });

  test('disables category generation when PLIDA categories cannot be loaded', async () => {
    SecureStore.getItemAsync.mockResolvedValue('sk-test');
    fetchPlidaScenarioCategories.mockRejectedValueOnce(new Error('unavailable'));
    let tree;

    await act(async () => {
      tree = renderer.create(
        <NewLessonScreen
          onBack={() => {}}
          onComplete={() => {}}
          activeJob={null}
          generatorError={null}
          onStartGeneration={() => {}}
          onClearJob={() => {}}
        />
      );
    });
    mountedTrees.push(tree);
    await flush();

    await act(async () => {
      pressByLabel(tree, 'Use PLIDA category mode');
    });

    const buttonText = tree.root.findAllByType(Text).find(
      (node) => node.props.children === 'Generate Lesson'
    );
    let current = buttonText;
    while (current && current.props.accessibilityRole !== 'button') {
      current = current.parent;
    }
    expect(current.props.accessibilityState.disabled).toBe(true);
    expect(textValues(tree)).toEqual(expect.arrayContaining(['PLIDA categories unavailable.']));
  });

  test('keeps custom content collapse tappable while editing text', async () => {
    SecureStore.getItemAsync.mockResolvedValue('sk-test');
    let tree;

    await act(async () => {
      tree = renderer.create(
        <NewLessonScreen
          onBack={() => {}}
          onComplete={() => {}}
          activeJob={null}
          generatorError={null}
          onStartGeneration={() => {}}
          onClearJob={() => {}}
        />
      );
    });
    mountedTrees.push(tree);
    await flush();

    expect(tree.root.findByType(ScrollView).props.keyboardShouldPersistTaps).toBe('always');

    await act(async () => {
      pressByLabel(tree, 'Toggle custom content');
    });
    expect(textValues(tree)).toEqual(expect.arrayContaining(['Story / Guide', 'Word List']));

    await act(async () => {
      pressByLabel(tree, 'Toggle custom content');
    });
    expect(textValues(tree)).not.toEqual(expect.arrayContaining(['Story / Guide', 'Word List']));
  });

  test('renders complete and error states with shared action buttons', async () => {
    let completeTree;
    await act(async () => {
      completeTree = renderer.create(
        <NewLessonScreen
          onBack={() => {}}
          onComplete={() => {}}
          activeJob={{ status: 'complete', topic: 'bar', lessonId: 'lesson-1' }}
          generatorError={null}
          onStartGeneration={() => {}}
          onClearJob={() => {}}
        />
      );
    });
    mountedTrees.push(completeTree);
    await flush();
    expect(textValues(completeTree)).toEqual(expect.arrayContaining([
      'Lesson Created!',
      'bar',
      'View Lesson',
      'Back to Lessons',
    ]));

    let errorTree;
    await act(async () => {
      errorTree = renderer.create(
        <NewLessonScreen
          onBack={() => {}}
          onComplete={() => {}}
          activeJob={{ status: 'error', error: '/home/example/lesson-job.log failed' }}
          generatorError={null}
          onStartGeneration={() => {}}
          onClearJob={() => {}}
        />
      );
    });
    mountedTrees.push(errorTree);
    await flush();
    expect(textValues(errorTree)).toEqual(expect.arrayContaining([
      'Generation Failed',
      'Lesson generation failed. Please try again.',
      'Try Again',
      'Back to Lessons',
    ]));
    expect(textValues(errorTree)).not.toContain('/home/example/lesson-job.log failed');
  });

  test('shows safe copy when lesson generation request fails', async () => {
    SecureStore.getItemAsync.mockResolvedValue('sk-test');
    requestLessonGeneration.mockRejectedValueOnce(new Error('/home/example/sandbox/job.log failed'));
    const alertSpy = jest.spyOn(Alert, 'alert').mockImplementation(() => {});
    const onStartGeneration = jest.fn();
    let tree;

    await act(async () => {
      tree = renderer.create(
        <NewLessonScreen
          onBack={() => {}}
          onComplete={() => {}}
          activeJob={null}
          generatorError={null}
          onStartGeneration={onStartGeneration}
          onClearJob={() => {}}
        />
      );
    });
    mountedTrees.push(tree);
    await flush();

    await act(async () => {
      inputByPlaceholder(tree, 'e.g., ordering coffee at a bar').props.onChangeText('bar');
    });
    await act(async () => {
      await pressByLabel(tree, 'Generate Lesson');
    });

    expect(alertSpy).toHaveBeenCalledWith(
      'Generation Failed',
      'Lesson generation failed. Please try again.'
    );
    expect(alertSpy).not.toHaveBeenCalledWith(
      'Generation Failed',
      '/home/example/sandbox/job.log failed'
    );
    expect(onStartGeneration).not.toHaveBeenCalled();
    alertSpy.mockRestore();
  });
});
