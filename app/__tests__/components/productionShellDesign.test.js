import React from 'react';
import renderer, { act } from 'react-test-renderer';
import { Text } from 'react-native';
import GuidedClusterScreen from '../../components/production/GuidedClusterScreen';
import RipcordControls from '../../components/production/RipcordControls';
import ScenarioScreen from '../../components/production/ScenarioScreen';
import SessionIntro from '../../components/production/SessionIntro';
import SessionSummary from '../../components/production/SessionSummary';

jest.mock('../../components/production/FlexibleDrillScreen', () => {
  const React = require('react');
  const { Text, View } = require('react-native');
  return function MockFlexibleDrillScreen({ drillType, card, prompt }) {
    return (
      <View>
        <Text>{drillType}</Text>
        <Text>{card?.translation}</Text>
        <Text>{prompt?.target_it}</Text>
      </View>
    );
  };
});

function textValues(tree) {
  return tree.root.findAllByType(Text).map((node) => {
    const { children } = node.props;
    return Array.isArray(children) ? children.join('') : String(children);
  });
}

function pressByLabel(tree, label) {
  const matches = findButtonsByLabel(tree, label);
  if (matches.length !== 1) {
    throw new Error(`Expected one button for ${label}, found ${matches.length}`);
  }
  matches[0].props.onPress();
}

function findButtonsByLabel(tree, label) {
  return tree.root.findAll((node) =>
    node.props.accessibilityRole === 'button'
      && node.props.accessibilityLabel === label
      && typeof node.props.onPress === 'function'
  );
}

describe('production shell design integration', () => {
  test('session intro keeps start/back actions wired through shared buttons', () => {
    const onStart = jest.fn();
    const onBack = jest.fn();
    let tree;
    act(() => {
      tree = renderer.create(
        <SessionIntro dueCount={3} onStart={onStart} onBack={onBack} />
      );
    });

    expect(textValues(tree)).toEqual(expect.arrayContaining([
      'Production Practice',
      '3',
      'words due for practice',
      'Start Session',
      'Back',
    ]));

    act(() => {
      pressByLabel(tree, 'Start Session');
      pressByLabel(tree, 'Back');
    });
    expect(onStart).toHaveBeenCalledTimes(1);
    expect(onBack).toHaveBeenCalledTimes(1);

    let disabledTree;
    act(() => {
      disabledTree = renderer.create(
        <SessionIntro dueCount={0} onStart={() => {}} onBack={() => {}} />
      );
    });
    const startButton = findButtonsByLabel(disabledTree, 'Start Session')[0];
    expect(startButton.props.accessibilityState.disabled).toBe(true);
  });

  test('session summary renders tokenized stat cards and done action', () => {
    const onDone = jest.fn();
    let tree;
    act(() => {
      tree = renderer.create(
        <SessionSummary
          stats={{
            accuracyRate: 0.75,
            attemptCount: 8,
            elapsedMs: 120000,
            uniqueKeys: 4,
          }}
          onDone={onDone}
        />
      );
    });

    expect(textValues(tree)).toEqual(expect.arrayContaining([
      'Session Complete',
      '8',
      'attempts',
      '4',
      'words',
      '75%',
      'accuracy',
      '2',
      'min',
      'Done',
    ]));

    act(() => {
      pressByLabel(tree, 'Done');
    });
    expect(onDone).toHaveBeenCalledTimes(1);
  });

  test('scenario shell preserves scenario production handoff', () => {
    let tree;
    act(() => {
      tree = renderer.create(
        <ScenarioScreen
          cluster={{ cluster_id: 'cluster-1', scenario: 'You are at the ticket office.' }}
          prompt={{ target_it: 'Vorrei un biglietto.' }}
          attemptNumber={1}
          onResult={() => {}}
          onRipcord={() => {}}
        />
      );
    });

    expect(textValues(tree)).toEqual(expect.arrayContaining([
      'Scenario',
      'You are at the ticket office.',
      'scenario_production',
      'Vorrei un biglietto.',
    ]));
  });

  test('guided cluster intro keeps start and skip actions wired', () => {
    const onStart = jest.fn();
    const onSkip = jest.fn();
    let tree;
    act(() => {
      tree = renderer.create(
        <GuidedClusterScreen
          cluster={{
            category: 'daily_routine',
            target_words: ['alzarsi', 'prepararsi'],
          }}
          onStart={onStart}
          onSkip={onSkip}
        />
      );
    });

    expect(textValues(tree)).toEqual(expect.arrayContaining([
      'Related practice',
      'Daily_routine',
      'Practice these 2 overdue words together',
      'alzarsi',
      'prepararsi',
      'Start practice',
      'Skip these words',
    ]));

    act(() => {
      pressByLabel(tree, 'Start practice');
      pressByLabel(tree, 'Skip these words');
    });
    expect(onStart).toHaveBeenCalledTimes(1);
    expect(onSkip).toHaveBeenCalledTimes(1);
  });

  test('ripcord controls preserve action ids and cancel wiring', () => {
    const onAction = jest.fn();
    const onCancel = jest.fn();
    let tree;
    act(() => {
      tree = renderer.create(
        <RipcordControls wordKey="abbastanza" onAction={onAction} onCancel={onCancel} />
      );
    });

    expect(textValues(tree)).toEqual(expect.arrayContaining([
      'What would you like to do?',
      'abbastanza',
      'Skip for now',
      'Practice tomorrow',
      'Need more practice',
      'Cancel',
    ]));

    act(() => {
      pressByLabel(tree, 'Skip for now');
      pressByLabel(tree, 'Practice tomorrow');
      pressByLabel(tree, 'Need more practice');
      pressByLabel(tree, 'Cancel');
    });
    expect(onAction).toHaveBeenCalledWith('skip');
    expect(onAction).toHaveBeenCalledWith('practice_tomorrow');
    expect(onAction).toHaveBeenCalledWith('downgrade');
    expect(onCancel).toHaveBeenCalledTimes(1);
  });
});
