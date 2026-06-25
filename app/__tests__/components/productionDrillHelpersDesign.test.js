import React from 'react';
import renderer, { act } from 'react-test-renderer';
import { Text } from 'react-native';
import RescueRearrangeScreen from '../../components/production/RescueRearrangeScreen';
import ShadowStep from '../../components/production/ShadowStep';

function textValues(tree) {
  return tree.root.findAllByType(Text).map((node) => {
    const { children } = node.props;
    return Array.isArray(children) ? children.join('') : String(children);
  });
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
  matches[0].props.onPress();
}

describe('production drill helper design integration', () => {
  test('shadow step reveal and ready actions remain wired', () => {
    const onComplete = jest.fn();
    let tree;
    act(() => {
      tree = renderer.create(
        <ShadowStep
          card={{
            anchor_sentence: 'Ho tempo.',
            translation: 'I have time.',
          }}
          onComplete={onComplete}
        />
      );
    });

    expect(textValues(tree)).toEqual(expect.arrayContaining([
      'Shadow Step',
      'I have time.',
      'Tap to see Italian',
    ]));

    act(() => {
      pressByLabel(tree, 'Tap to see Italian');
    });
    expect(textValues(tree)).toEqual(expect.arrayContaining([
      'Ho tempo.',
      "I've read it aloud — ready",
    ]));

    act(() => {
      pressByLabel(tree, "I've read it aloud — ready");
    });
    expect(onComplete).toHaveBeenCalledTimes(1);
  });

  test('rescue rearrange preserves ordering, reset, check, and skip actions', () => {
    const onComplete = jest.fn();
    const onRipcord = jest.fn();
    let tree;
    act(() => {
      tree = renderer.create(
        <RescueRearrangeScreen
          targetSentence="ciao"
          onComplete={onComplete}
          onRipcord={onRipcord}
        />
      );
    });

    expect(textValues(tree)).toEqual(expect.arrayContaining([
      'Rescue: rebuild the sentence',
      'Tap the words below in order',
      'ciao',
      'Reset',
      'Check',
      'Skip this rescue',
    ]));

    act(() => {
      pressByLabel(tree, 'Use ciao');
    });
    act(() => {
      pressByLabel(tree, 'Check');
    });
    expect(onComplete).toHaveBeenCalledWith({ correct: true, userOrder: 'ciao' });

    act(() => {
      pressByLabel(tree, 'Reset');
      pressByLabel(tree, 'Skip this rescue');
    });
    expect(onRipcord).toHaveBeenCalledTimes(1);
  });
});
