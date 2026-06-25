import React from 'react';
import renderer, { act } from 'react-test-renderer';
import { Text, TextInput } from 'react-native';
import TimerScreen from '../../components/timer/TimerScreen';
import TaskPicker from '../../components/timer/TaskPicker';
import { useTimer } from '../../contexts/TimerContext';
import { requestNotificationPermission } from '../../services/notificationService';
import { getUniqueTaskNames } from '../../services/sessionStorage';
import { loadDeletedTasks } from '../../services/settingsStorage';

jest.mock('../../contexts/TimerContext', () => ({
  useTimer: jest.fn(),
}));

jest.mock('../../services/notificationService', () => ({
  requestNotificationPermission: jest.fn(),
}));

jest.mock('../../services/sessionStorage', () => ({
  getUniqueTaskNames: jest.fn(),
}));

jest.mock('../../services/settingsStorage', () => ({
  loadDeletedTasks: jest.fn(),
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

describe('timer core design integration', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    getUniqueTaskNames.mockResolvedValue(['Italian review', 'Inbox zero']);
    loadDeletedTasks.mockResolvedValue(['Inbox zero']);
  });

  test('timer controls remain wired through tokenized icon buttons', () => {
    const reset = jest.fn();
    const togglePlayPause = jest.fn();
    const skip = jest.fn();

    useTimer.mockReturnValue({
      state: {
        status: 'running',
        phase: 'focus',
        remainingSeconds: 1500,
        currentTaskName: 'Italian review',
        currentRound: 2,
        completedSessionsToday: 3,
        settings: {
          focusDurationMinutes: 25,
          shortBreakDurationMinutes: 5,
          longBreakDurationMinutes: 15,
          sessionsUntilLongBreak: 4,
        },
      },
      start: jest.fn(),
      togglePlayPause,
      skip,
      reset,
      setTask: jest.fn(),
    });

    let tree;
    act(() => {
      tree = renderer.create(<TimerScreen />);
    });

    expect(textValues(tree)).toEqual(expect.arrayContaining([
      'Italian review',
      'Session',
      '4',
      'Round',
      '2/4',
    ]));

    act(() => {
      pressByLabel(tree, 'Reset timer');
      pressByLabel(tree, 'Pause timer');
      pressByLabel(tree, 'Skip phase');
    });

    expect(reset).toHaveBeenCalledTimes(1);
    expect(togglePlayPause).toHaveBeenCalledTimes(1);
    expect(skip).toHaveBeenCalledTimes(1);
  });

  test('task picker filters deleted tasks and preserves create/select actions', async () => {
    const onSelect = jest.fn();
    let tree;
    await act(async () => {
      tree = renderer.create(
        <TaskPicker visible onSelect={onSelect} onCancel={() => {}} />
      );
      await Promise.resolve();
    });

    expect(textValues(tree)).toEqual(expect.arrayContaining([
      'Select Task',
      'Create new task',
      'Italian review',
      'Start without task name',
    ]));
    expect(textValues(tree)).not.toContain('Inbox zero');

    act(() => {
      pressByLabel(tree, 'Italian review');
    });
    expect(onSelect).toHaveBeenCalledWith('Italian review');

    act(() => {
      pressByLabel(tree, 'Create new task');
    });
    act(() => {
      tree.root.findByType(TextInput).props.onChangeText('Reading practice');
    });
    act(() => {
      pressByLabel(tree, 'Start');
    });
    expect(onSelect).toHaveBeenCalledWith('Reading practice');
  });

  test('idle timer starts from task picker selection', async () => {
    const start = jest.fn();
    const setTask = jest.fn();

    useTimer.mockReturnValue({
      state: {
        status: 'idle',
        phase: 'focus',
        remainingSeconds: 1500,
        currentTaskName: null,
        currentRound: 1,
        completedSessionsToday: 0,
        settings: {
          focusDurationMinutes: 25,
          shortBreakDurationMinutes: 5,
          longBreakDurationMinutes: 15,
          sessionsUntilLongBreak: 4,
        },
      },
      start,
      togglePlayPause: jest.fn(),
      skip: jest.fn(),
      reset: jest.fn(),
      setTask,
    });

    let tree;
    await act(async () => {
      tree = renderer.create(<TimerScreen />);
      await Promise.resolve();
    });
    await act(async () => {
      pressByLabel(tree, 'Start timer');
      await Promise.resolve();
    });
    act(() => {
      pressByLabel(tree, 'Italian review');
    });

    expect(setTask).toHaveBeenCalledWith('Italian review');
    expect(requestNotificationPermission).toHaveBeenCalledTimes(1);
    expect(start).toHaveBeenCalledTimes(1);
  });
});
