import React from 'react';
import renderer, { act } from 'react-test-renderer';
import { Text, TextInput } from 'react-native';
import { setAudioModeAsync } from 'expo-audio';
import LessonPlayer from '../../components/LessonPlayer';
import { trackExerciseViewed } from '../../services/analytics';
import { getLessonQuiz, warmLessonQuiz } from '../../services/lessonQuizService';
import { colors } from '../../theme/tokens';

const mockPlayer = {
  pause: jest.fn(),
  play: jest.fn(),
  seekTo: jest.fn(),
  setPlaybackRate: jest.fn(),
  setActiveForLockScreen: jest.fn(),
  currentTime: 0,
};
let mockStatus;

jest.mock('expo-audio', () => ({
  setAudioModeAsync: jest.fn(async () => {}),
  useAudioPlayer: jest.fn(() => mockPlayer),
  useAudioPlayerStatus: jest.fn(() => mockStatus),
}));

jest.mock('../../audioAssets', () => ({
  getAudioAsset: jest.fn(() => ({ uri: 'mock-audio' })),
}));

jest.mock('../../services/lessonStorage', () => ({
  getCachedAudioUri: jest.fn((lessonId) => `file:///mock/${lessonId}.mp3`),
}));

jest.mock('../../services/analytics', () => ({
  logError: jest.fn(),
  trackExerciseViewed: jest.fn(),
}));

jest.mock('../../contexts/ReviewSettingsContext', () => ({
  useReviewSettings: () => ({ refs: { tensesRef: { current: ['passato prossimo'] } } }),
}));

jest.mock('../../services/lessonQuizService', () => ({
  warmLessonQuiz: jest.fn(),
  getLessonQuiz: jest.fn(),
}));

const lesson = {
  id: 'lesson-1',
  title: 'Caffe al bar',
  source: 'bundled',
  audioSha256: 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',
  audioDurationMs: 4000,
  captionCueCount: 1,
  captionSchemaVersion: 'srt_sync_v1',
  captionsSha256: 'd431c4d474ef526d7f11d71ab2a3cef85258b8ba7791805cc2f490c8508ae71e',
  lastCaptionEndMs: 4000,
  captions: [
    '1',
    '00:00:00,000 --> 00:00:04,000',
    'Ciao, vorrei un caffe.',
  ].join('\n'),
  exercises: [
    '## Esercizio 1: Comprensione',
    '1. Cosa vuole ordinare?',
    'A) Un caffe',
    'B) Un treno',
    '2. Completa la frase.',
    'Io _____ un caffe.',
    '   Hint: tense: condizionale presente · person: io',
  ].join('\n'),
  answers: [
    '## Esercizio 1:',
    '1. A',
    '2. vorrei',
  ].join('\n'),
};

function pressByAccessibilityLabel(tree, label, role = 'button') {
  const matches = tree.root.findAll((item) =>
    item.props.accessibilityLabel === label
      && item.props.accessibilityRole === role
      && typeof item.props.onPress === 'function'
  );
  if (matches.length !== 1) {
    throw new Error(`Expected one ${role} for ${label}, found ${matches.length}`);
  }
  return matches[0].props.onPress();
}

function pressFirstByAccessibilityLabel(tree, label, role = 'button') {
  const matches = tree.root.findAll((item) =>
    item.props.accessibilityLabel === label
      && item.props.accessibilityRole === role
      && typeof item.props.onPress === 'function'
  );
  if (matches.length < 1) {
    throw new Error(`Expected at least one ${role} for ${label}`);
  }
  return matches[0].props.onPress();
}

function textValues(tree) {
  return tree.root.findAllByType(Text).map((node) => node.props.children);
}

describe('LessonPlayer design integration', () => {
  let mountedTrees;

  beforeEach(() => {
    jest.clearAllMocks();
    mockPlayer.currentTime = 0;
    mockStatus = {
      currentTime: 0,
      duration: 4,
      didJustFinish: false,
      isLoaded: true,
      playbackState: 'readyToPlay',
      playing: false,
    };
    mountedTrees = [];
    warmLessonQuiz.mockReset();
    // The quiz now comes from the server; by default resolve with the lesson's
    // own exercises/answers so the existing exercise assertions still hold.
    getLessonQuiz.mockReset();
    getLessonQuiz.mockResolvedValue({ exercises: lesson.exercises, answers: lesson.answers });
  });

  afterEach(() => {
    act(() => {
      mountedTrees.forEach((tree) => tree.unmount());
    });
  });

  test('renders audio controls and preserves playback interactions', async () => {
    let tree;
    act(() => {
      tree = renderer.create(<LessonPlayer lesson={lesson} onBack={() => {}} />);
    });
    mountedTrees.push(tree);

    expect(textValues(tree)).toEqual(expect.arrayContaining([
      'Caffe al bar',
      'Audio',
      'Exercises',
      'Ciao,',
      'vorrei',
      'Speed:',
      '1x',
    ]));
    expect(setAudioModeAsync).toHaveBeenCalledWith({
      playsInSilentMode: true,
      shouldPlayInBackground: true,
      interruptionMode: 'doNotMix',
    });
    expect(mockPlayer.setActiveForLockScreen).toHaveBeenCalledWith(
      true,
      expect.objectContaining({
        title: 'Caffe al bar',
        artist: 'Andiamo',
        albumTitle: 'Italian Lessons',
      })
    );

    await act(async () => {
      await pressByAccessibilityLabel(tree, 'Play lesson audio');
    });
    expect(mockPlayer.play).toHaveBeenCalledTimes(1);

    act(() => {
      pressByAccessibilityLabel(tree, 'Forward 10 seconds');
    });
    expect(mockPlayer.seekTo).toHaveBeenCalledWith(4);

    act(() => {
      pressByAccessibilityLabel(tree, '0.75x');
    });
    expect(mockPlayer.setPlaybackRate).toHaveBeenCalledWith(0.75, 'high');
  });

  test('restarts from the beginning before playing when the track finishes', async () => {
    let resolveRestartSeek;
    const restartSeek = new Promise((resolve) => {
      resolveRestartSeek = resolve;
    });
    mockPlayer.seekTo.mockReturnValueOnce(restartSeek);
    mockPlayer.currentTime = 4;
    mockStatus = {
      ...mockStatus,
      currentTime: 4,
      didJustFinish: true,
      playing: false,
    };

    let tree;
    act(() => {
      tree = renderer.create(<LessonPlayer lesson={lesson} onBack={() => {}} />);
    });
    mountedTrees.push(tree);

    let pressPromise;
    await act(async () => {
      pressPromise = pressByAccessibilityLabel(tree, 'Play lesson audio');
      await Promise.resolve();
    });

    expect(mockPlayer.seekTo).toHaveBeenCalledWith(0);
    expect(mockPlayer.seekTo).toHaveBeenCalledTimes(1);
    expect(mockPlayer.play).not.toHaveBeenCalled();

    await act(async () => {
      await pressByAccessibilityLabel(tree, 'Play lesson audio');
    });
    expect(mockPlayer.seekTo).toHaveBeenCalledTimes(1);
    expect(mockPlayer.play).not.toHaveBeenCalled();

    await act(async () => {
      resolveRestartSeek();
      await pressPromise;
    });

    expect(mockPlayer.play).toHaveBeenCalledTimes(1);
  });

  test('resumes a near-end pause without restarting before native completion', async () => {
    mockPlayer.currentTime = 3.9;
    mockStatus = {
      ...mockStatus,
      currentTime: 3.9,
      didJustFinish: false,
      playbackState: 'readyToPlay',
      playing: false,
    };

    let tree;
    act(() => {
      tree = renderer.create(<LessonPlayer lesson={lesson} onBack={() => {}} />);
    });
    mountedTrees.push(tree);

    await act(async () => {
      await pressByAccessibilityLabel(tree, 'Play lesson audio');
    });

    expect(mockPlayer.seekTo).not.toHaveBeenCalledWith(0);
    expect(mockPlayer.play).toHaveBeenCalledTimes(1);
  });

  test('exercise tab fires analytics on each press and keeps submit/reset controls wired', async () => {
    let tree;
    act(() => {
      tree = renderer.create(<LessonPlayer lesson={lesson} onBack={() => {}} />);
    });
    mountedTrees.push(tree);

    await act(async () => {
      pressByAccessibilityLabel(tree, 'Exercises', 'tab');
    });
    await act(async () => {
      pressByAccessibilityLabel(tree, 'Exercises', 'tab');
    });
    expect(trackExerciseViewed).toHaveBeenCalledTimes(2);
    expect(trackExerciseViewed).toHaveBeenCalledWith('lesson-1');

    expect(textValues(tree)).toEqual(expect.arrayContaining([
      'Comprensione',
      'A) Un caffe',
      'Check Answers',
    ]));
    expect(textValues(tree)).not.toContain('tense: condizionale presente · person: io');

    act(() => {
      pressByAccessibilityLabel(tree, 'Show hint for exercise 1 question 2');
    });
    expect(textValues(tree)).toContain('tense: condizionale presente · person: io');

    act(() => {
      pressByAccessibilityLabel(tree, 'Hide hint for exercise 1 question 2');
    });
    expect(textValues(tree)).not.toContain('tense: condizionale presente · person: io');

    const input = tree.root.findByType(TextInput);
    expect(input.props.placeholderTextColor).toBe(colors.textSubtle);

    act(() => {
      pressByAccessibilityLabel(tree, 'Check Answers');
    });
    expect(textValues(tree)).toContain('Try Again');

    act(() => {
      pressByAccessibilityLabel(tree, 'Try Again');
    });
    expect(textValues(tree)).toContain('Check Answers');
  });

  test('renders inline reorder lesson prompts as tappable chips', async () => {
    const reorderExercises = [
      '## Esercizio 4: Riordina la Frase',
      '',
      '1. Riordina la frase: domani / andiamo / al / mercato',
    ].join('\n');
    const reorderAnswers = [
      '## Esercizio 4: Riordina la Frase',
      '',
      '1. Domani andiamo al mercato.',
    ].join('\n');
    const reorderLesson = {
      ...lesson,
      exercises: reorderExercises,
      answers: reorderAnswers,
    };
    getLessonQuiz.mockResolvedValue({ exercises: reorderExercises, answers: reorderAnswers });

    let tree;
    act(() => {
      tree = renderer.create(<LessonPlayer lesson={reorderLesson} onBack={() => {}} />);
    });
    mountedTrees.push(tree);

    await act(async () => {
      pressByAccessibilityLabel(tree, 'Exercises', 'tab');
    });
    expect(textValues(tree)).toContain('Riordina la Frase');

    act(() => {
      pressFirstByAccessibilityLabel(tree, 'Add domani to answer');
    });
    expect(tree.root.findByType(TextInput).props.value).toBe('domani');
  });

  test('warms quiz generation on first audio play', async () => {
    mockStatus = { ...mockStatus, playing: true };
    let tree;
    await act(async () => {
      tree = renderer.create(<LessonPlayer lesson={lesson} onBack={() => {}} />);
    });
    mountedTrees.push(tree);
    expect(warmLessonQuiz).toHaveBeenCalledWith('lesson-1', ['passato prossimo']);
  });

  test('shows a loading state while the quiz is generating', async () => {
    getLessonQuiz.mockReturnValue(new Promise(() => {})); // never resolves
    let tree;
    act(() => {
      tree = renderer.create(<LessonPlayer lesson={lesson} onBack={() => {}} />);
    });
    mountedTrees.push(tree);

    await act(async () => {
      pressByAccessibilityLabel(tree, 'Exercises', 'tab');
    });
    expect(textValues(tree)).toContain('Generating your quiz…');
  });

  test('shows an error with retry when quiz generation fails (no static fallback)', async () => {
    getLessonQuiz.mockRejectedValue(new Error('llm down'));
    let tree;
    act(() => {
      tree = renderer.create(<LessonPlayer lesson={lesson} onBack={() => {}} />);
    });
    mountedTrees.push(tree);

    await act(async () => {
      pressByAccessibilityLabel(tree, 'Exercises', 'tab');
    });
    expect(textValues(tree)).toContain("Couldn't load the quiz");
    // Retry re-invokes generation; the static lesson exercises are never shown.
    expect(getLessonQuiz).toHaveBeenCalledTimes(1);
    await act(async () => {
      pressByAccessibilityLabel(tree, 'Retry');
    });
    expect(getLessonQuiz).toHaveBeenCalledTimes(2);
  });
});
