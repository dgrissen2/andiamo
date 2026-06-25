import React from 'react';
import renderer, { act } from 'react-test-renderer';
import AsyncStorage from '@react-native-async-storage/async-storage';
import {
  ReviewSettingsProvider,
  useReviewSettings,
  INCLUDE_TAGS_KEY,
  FORCE_NEW_TAGS_KEY,
} from '../../contexts/ReviewSettingsContext';

let captured = null;

function Capture() {
  captured = useReviewSettings();
  return null;
}

async function flush() {
  await act(async () => {
    for (let i = 0; i < 6; i += 1) {
      await Promise.resolve();
    }
  });
}

async function mount() {
  await act(async () => {
    renderer.create(
      <ReviewSettingsProvider>
        <Capture />
      </ReviewSettingsProvider>,
    );
  });
  await flush();
}

describe('include tags setting', () => {
  beforeEach(async () => {
    captured = null;
    await AsyncStorage.clear();
  });

  test('toggleIncludeTag persists to its own key, independent of force_new_tags', async () => {
    await mount();

    await act(async () => {
      await captured.toggleIncludeTag('b1');
    });
    await flush();

    expect(JSON.parse(await AsyncStorage.getItem(INCLUDE_TAGS_KEY))).toEqual(['b1']);
    expect(captured.includeTags).toEqual(['b1']);
    // The separate force-new-tags setting is untouched.
    expect(await AsyncStorage.getItem(FORCE_NEW_TAGS_KEY)).toBeNull();
    expect(captured.forceNewTags).toEqual([]);
  });

  test('toggleIncludeTag turns a tag off again', async () => {
    await mount();
    await act(async () => {
      await captured.toggleIncludeTag('b1');
    });
    await flush();
    await act(async () => {
      await captured.toggleIncludeTag('b1');
    });
    await flush();
    expect(captured.includeTags).toEqual([]);
    expect(JSON.parse(await AsyncStorage.getItem(INCLUDE_TAGS_KEY))).toEqual([]);
  });

  test('loads persisted include tags on mount', async () => {
    await AsyncStorage.setItem(INCLUDE_TAGS_KEY, JSON.stringify(['verb']));
    await mount();
    expect(captured.includeTags).toEqual(['verb']);
  });
});
