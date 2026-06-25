import React from 'react';
import renderer, { act } from 'react-test-renderer';
import { StyleSheet, Text } from 'react-native';
import AsyncStorage from '@react-native-async-storage/async-storage';
import ModeToggle from '../../components/ModeToggle';
import AppSettingsGear from '../../components/AppSettingsGear';
import ReviewSettingsHost from '../../components/review/ReviewSettingsHost';
import DailyReview from '../../components/review/DailyReview';
import { ReviewSettingsProvider } from '../../contexts/ReviewSettingsContext';
import * as reviewService from '../../services/reviewService';
import * as productionService from '../../services/productionService';
import { colors } from '../../theme/tokens';

jest.mock('../../services/reviewService', () => ({
  getDueReviews: jest.fn(),
  getSrsStats: jest.fn(),
  getSrsTags: jest.fn(),
  getSrsWords: jest.fn(),
}));

jest.mock('../../services/productionService', () => ({
  getDueWords: jest.fn(),
}));

jest.mock('../../services/unifiedQueue', () => ({
  unifiedCounts: jest.fn((recognitionDue = [], productionDue = []) => {
    if (!Array.isArray(recognitionDue) || !Array.isArray(productionDue)) {
      throw new Error('DailyReview must pass due item arrays to unifiedCounts.');
    }

    return {
      recognition: recognitionDue.length,
      production: productionDue.length,
      total: recognitionDue.length + productionDue.length,
    };
  }),
}));

async function flush() {
  await act(async () => {
    await Promise.resolve();
    await Promise.resolve();
  });
}

function textValues(tree) {
  return tree.root.findAllByType(Text).map((node) => node.props.children);
}

function pressByLabel(tree, label) {
  const node = tree.root
    .findAllByType(Text)
    .find((text) => text.props.children === label);
  if (!node) throw new Error(`Text not found: ${label}`);

  let pressable = node.parent;
  while (pressable && typeof pressable.props.onPress !== 'function') {
    pressable = pressable.parent;
  }
  if (!pressable) throw new Error(`Pressable not found for: ${label}`);
  pressable.props.onPress();
}

function pressByAccessibilityLabel(tree, label) {
  const pressable = tree.root.find(
    (node) => node.props.accessibilityLabel === label
      && typeof node.props.onPress === 'function'
  );
  pressable.props.onPress();
}

describe('Andiamo app shell design integration', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    jest.spyOn(console, 'warn').mockImplementation(() => {});
  });

  afterEach(() => {
    console.warn.mockRestore();
  });

  test('mode toggle renders segmented app modes and capped review badge', () => {
    const onModeChange = jest.fn();
    let tree;
    act(() => {
      tree = renderer.create(
        <ModeToggle
          mode="lessons"
          onModeChange={onModeChange}
          badgeCounts={{ review: 123 }}
        />
      );
    });

    const texts = textValues(tree);
    expect(texts.slice(0, 5)).toEqual(['Lessons', 'Dict', 'Review', '99+', 'Timer']);

    pressByLabel(tree, 'Review');
    expect(onModeChange).toHaveBeenCalledWith('review');
  });

  test('mode toggle hides zero badges and uses dark tone on timer', () => {
    let tree;
    act(() => {
      tree = renderer.create(
        <ModeToggle
          mode="timer"
          onModeChange={() => {}}
          badgeCounts={{ review: 0 }}
        />
      );
    });

    expect(textValues(tree)).not.toContain(0);
    const tablist = tree.root.find(
      (node) => node.props.accessibilityRole === 'tablist'
        && node.props.accessibilityLabel === 'Main app mode'
    );
    expect(StyleSheet.flatten(tablist.props.style).backgroundColor).toBe(colors.timer.surface);
  });

  test('app settings gear opens the app-wide review settings host', async () => {
    await AsyncStorage.clear();
    reviewService.getSrsStats.mockResolvedValue({
      never_reviewed: 2,
      due_now: 1,
      total_words: 3,
    });
    reviewService.getSrsTags.mockResolvedValue({ tags: [] });

    let tree;
    await act(async () => {
      tree = renderer.create(
        <ReviewSettingsProvider>
          <AppSettingsGear />
          <ReviewSettingsHost />
        </ReviewSettingsProvider>
      );
    });
    await flush();

    await act(async () => {
      pressByAccessibilityLabel(tree, 'Open settings');
    });
    await flush();

    expect(reviewService.getSrsStats).toHaveBeenCalledWith(['B1_CORE', 'B1_PLUS']);
    expect(textValues(tree)).toContain('Review Settings');
  });

  test('daily review launchpad uses queue counts and primitive buttons', async () => {
    const onLaunchRecognition = jest.fn();
    const onLaunchProduction = jest.fn();
    reviewService.getDueReviews.mockResolvedValue({ words: [{ id: 'r1' }, { id: 'r2' }], count: 2 });
    productionService.getDueWords.mockResolvedValue({ due: [{ id: 'p1' }] });

    let tree;
    await act(async () => {
      tree = renderer.create(
        <DailyReview
          onLaunchRecognition={onLaunchRecognition}
          onLaunchProduction={onLaunchProduction}
        />
      );
    });
    await flush();

    const texts = textValues(tree);
    expect(texts).toEqual(expect.arrayContaining([
      'Review queue',
      '3 cards waiting',
      2,
      'Recognition',
      1,
      'Production',
      'Start recognition session',
      'Start production session',
    ]));

    pressByLabel(tree, 'Start production session');
    expect(onLaunchProduction).toHaveBeenCalledTimes(1);
    expect(onLaunchRecognition).not.toHaveBeenCalled();
  });

  test('daily review load errors render safe copy instead of empty queues', async () => {
    reviewService.getDueReviews.mockRejectedValueOnce(
      new Error('/home/example/review-due.json failed')
    );
    productionService.getDueWords.mockResolvedValue({ due: [{ id: 'p1' }] });

    let tree;
    await act(async () => {
      tree = renderer.create(
        <DailyReview
          onLaunchRecognition={() => {}}
          onLaunchProduction={() => {}}
        />
      );
    });
    await flush();

    const texts = textValues(tree);
    expect(texts).toEqual(expect.arrayContaining([
      'Review is unavailable',
      'Could not load review queue. Please try again.',
    ]));
    expect(texts).not.toContain('/home/example/review-due.json failed');
    expect(texts).not.toContain('0 cards waiting');
  });
});
