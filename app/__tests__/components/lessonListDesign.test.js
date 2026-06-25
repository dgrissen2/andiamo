import React from 'react';
import renderer, { act } from 'react-test-renderer';
import { Text } from 'react-native';
import LessonList from '../../components/LessonList';

function pressByText(tree, label) {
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
  const matches = tree.root.findAll((item) =>
    item.props.accessibilityLabel === label
      && item.props.accessibilityRole === 'button'
      && typeof item.props.onPress === 'function'
  );
  if (matches.length !== 1) {
    throw new Error(`Expected one pressable for ${label}, found ${matches.length}`);
  }
  const [node] = matches;
  node.props.onPress();
}

describe('Andiamo lesson list design integration', () => {
  test('renders catalog chrome and routes lesson actions', () => {
    const onSelect = jest.fn();
    const onDownload = jest.fn();
    const onNewLesson = jest.fn();
    const onUnarchive = jest.fn();
    const archivedLesson = { id: 'old', title: 'Archived viaggio', source: 'bundled' };

    let tree;
    act(() => {
      tree = renderer.create(
        <LessonList
          activeLessons={[
            { id: 'bundled', title: 'Caffe al bar', source: 'bundled', isNew: true },
            { id: 'remote', title: 'Remote ascolto', source: 'remote' },
          ]}
          archivedLessons={[archivedLesson]}
          downloadedIds={new Set()}
          onSelect={onSelect}
          onArchive={() => {}}
          onUnarchive={onUnarchive}
          onDelete={() => {}}
          onDownload={onDownload}
          onNewLesson={onNewLesson}
          isLoading={false}
          isGenerating
        />
      );
    });

    const texts = tree.root.findAllByType(Text).map((node) => node.props.children);
    expect(texts).toEqual(expect.arrayContaining([
      'Lessons',
      '2 active / 1 archived',
      'New lesson',
      'Caffe al bar',
      'New',
      'Bundled',
      'Remote ascolto',
      'Download',
      'Generating lesson...',
      'Archived',
      '1',
    ]));

    act(() => {
      pressByText(tree, 'New lesson');
    });
    expect(onNewLesson).toHaveBeenCalledTimes(1);

    act(() => {
      pressByAccessibilityLabel(tree, 'Open Caffe al bar');
    });
    expect(onSelect).toHaveBeenCalledWith(expect.objectContaining({ id: 'bundled' }));

    act(() => {
      pressByAccessibilityLabel(tree, 'Download Remote ascolto');
    });
    expect(onDownload).toHaveBeenCalledWith(expect.objectContaining({ id: 'remote' }));

    act(() => {
      pressByAccessibilityLabel(tree, 'Toggle archived lessons');
    });
    act(() => {
      pressByAccessibilityLabel(tree, 'Restore Archived viaggio');
    });
    expect(onUnarchive).toHaveBeenCalledWith(archivedLesson);
  });

  test('points empty active lists toward the archive when archived lessons exist', () => {
    let tree;
    act(() => {
      tree = renderer.create(
        <LessonList
          activeLessons={[]}
          archivedLessons={[{ id: 'old', title: 'Archived viaggio', source: 'bundled' }]}
          downloadedIds={new Set()}
          onSelect={() => {}}
          onArchive={() => {}}
          onUnarchive={() => {}}
          onDelete={() => {}}
          onDownload={() => {}}
          onNewLesson={() => {}}
          isLoading={false}
          isGenerating={false}
        />
      );
    });

    const texts = tree.root.findAllByType(Text).map((node) => node.props.children);
    expect(texts).toEqual(expect.arrayContaining([
      'No active lessons',
      'Open the archive below to restore a lesson.',
    ]));
  });

  test('keeps failed generation visible from the lesson list', () => {
    const onNewLesson = jest.fn();
    let tree;
    act(() => {
      tree = renderer.create(
        <LessonList
          activeLessons={[]}
          archivedLessons={[]}
          downloadedIds={new Set()}
          onSelect={() => {}}
          onArchive={() => {}}
          onUnarchive={() => {}}
          onDelete={() => {}}
          onDownload={() => {}}
          onNewLesson={onNewLesson}
          isLoading={false}
          isGenerating={false}
          activeGenerationJob={{ status: 'error', topic: 'bar' }}
          generationError="Lesson generation failed. Please try again."
        />
      );
    });

    const texts = tree.root.findAllByType(Text).map((node) => node.props.children);
    expect(texts).toEqual(expect.arrayContaining([
      'Lesson generation failed',
      'Lesson generation failed. Please try again.',
    ]));

    act(() => {
      pressByAccessibilityLabel(tree, 'Open lesson generation error');
    });
    expect(onNewLesson).toHaveBeenCalledTimes(1);
  });
});
