import React from 'react';
import { Alert, Share, Text } from 'react-native';
import renderer, { act } from 'react-test-renderer';
import SettingsDiagnostics from '../../components/SettingsDiagnostics';
import SettingsScreen from '../../components/timer/SettingsScreen';
import StatisticsScreen from '../../components/timer/StatisticsScreen';
import { useTimer } from '../../contexts/TimerContext';
import * as diagnostics from '../../services/diagnosticsService';
import {
  exportSessionsCSV,
  exportSessionsJSON,
  getAllSessions,
  getUniqueTaskNames,
} from '../../services/sessionStorage';
import { loadDeletedTasks, saveDeletedTasks, saveSettings } from '../../services/settingsStorage';

jest.mock('../../contexts/TimerContext', () => ({
  useTimer: jest.fn(),
}));

jest.mock('../../services/sessionStorage', () => ({
  exportSessionsCSV: jest.fn(),
  exportSessionsJSON: jest.fn(),
  getAllSessions: jest.fn(),
  getUniqueTaskNames: jest.fn(),
}));

jest.mock('../../services/settingsStorage', () => ({
  loadDeletedTasks: jest.fn(),
  saveDeletedTasks: jest.fn(),
  saveSettings: jest.fn(),
}));

jest.mock('../../services/diagnosticsService', () => ({
  getDiagnostics: jest.fn(),
  resetDiagnostics: jest.fn(),
}));

const now = Date.now();
const sessions = [
  {
    id: 1,
    phase: 'focus',
    completed: 1,
    duration_seconds: 1500,
    start_time: now,
    task_name: 'Italian review',
  },
  {
    id: 2,
    phase: 'shortBreak',
    completed: 1,
    duration_seconds: 300,
    start_time: now,
    task_name: 'Italian review',
  },
];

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

async function flush() {
  await act(async () => {
    await Promise.resolve();
    await Promise.resolve();
  });
}

describe('timer stats and settings design integration', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    jest.spyOn(Alert, 'alert').mockImplementation(() => {});
    jest.spyOn(Share, 'share').mockResolvedValue({});
    jest.spyOn(console, 'warn').mockImplementation(() => {});
    getAllSessions.mockResolvedValue(sessions);
    getUniqueTaskNames.mockResolvedValue(['Italian review', 'Inbox zero']);
    loadDeletedTasks.mockResolvedValue(['Inbox zero']);
    exportSessionsJSON.mockResolvedValue('{"ok":true}');
    exportSessionsCSV.mockResolvedValue('id,taskName\n1,Italian review\n');
    diagnostics.getDiagnostics.mockResolvedValue({
      queueDepth: 2,
      totalBytes: 1536,
      droppedCount: 1,
      lastReplayAt: '2026-05-25T09:00:00Z',
    });
    diagnostics.resetDiagnostics.mockResolvedValue();
    useTimer.mockReturnValue({
      state: {
        settings: {
          focusDurationMinutes: 25,
          shortBreakDurationMinutes: 5,
          longBreakDurationMinutes: 15,
          sessionsUntilLongBreak: 4,
          autoAdvanceEnabled: true,
          tickingSoundEnabled: false,
          alarmSoundEnabled: true,
        },
      },
      updateSettings: jest.fn(),
    });
  });

  afterEach(() => {
    Alert.alert.mockRestore();
    Share.share.mockRestore();
    console.warn.mockRestore();
  });

  test('statistics screen renders focus summary and task breakdown from sessions', async () => {
    let tree;
    await act(async () => {
      tree = renderer.create(<StatisticsScreen isVisible />);
    });
    await flush();

    expect(textValues(tree)).toEqual(expect.arrayContaining([
      'Focus Summary',
      '25m',
      'Focused',
      'Focus by Task',
      'Italian review',
      '25m',
      'The Pattern of Your Focus',
    ]));
  });

  test('settings updates timer values, filters deleted tasks, and exports data', async () => {
    const updateSettings = jest.fn();
    useTimer.mockReturnValue({
      state: {
        settings: {
          focusDurationMinutes: 25,
          shortBreakDurationMinutes: 5,
          longBreakDurationMinutes: 15,
          sessionsUntilLongBreak: 4,
          autoAdvanceEnabled: true,
          tickingSoundEnabled: false,
          alarmSoundEnabled: true,
        },
      },
      updateSettings,
    });

    let tree;
    await act(async () => {
      tree = renderer.create(<SettingsScreen isVisible />);
    });
    await flush();

    expect(textValues(tree)).toEqual(expect.arrayContaining([
      'Timer Settings',
      'Focus Duration: 25 min',
      'Data Export',
      '2 sessions recorded',
      'Saved Task Names',
      'Italian review',
    ]));
    expect(textValues(tree)).not.toContain('Inbox zero');

    act(() => {
      pressByLabel(tree, 'Increase Focus Duration: 25 min');
    });
    expect(updateSettings).toHaveBeenCalledWith(expect.objectContaining({
      focusDurationMinutes: 26,
    }));
    expect(saveSettings).toHaveBeenCalledWith(expect.objectContaining({
      focusDurationMinutes: 26,
    }));

    await act(async () => {
      await pressByLabel(tree, 'Export as JSON');
    });
    expect(exportSessionsJSON).toHaveBeenCalledTimes(1);
    expect(Share.share).toHaveBeenCalledWith({
      message: '{"ok":true}',
      title: 'Focus Sessions (JSON)',
    });

    act(() => {
      pressByLabel(tree, 'Delete');
    });
    expect(saveDeletedTasks).toHaveBeenCalledWith(['Inbox zero', 'Italian review']);
  });

  test('diagnostics surface refreshes, resets counters, and closes', async () => {
    const onClose = jest.fn();
    let tree;
    await act(async () => {
      tree = renderer.create(<SettingsDiagnostics onClose={onClose} />);
    });
    await flush();

    expect(textValues(tree)).toEqual(expect.arrayContaining([
      'Diagnostics',
      'Local offline-queue health',
      'Queue depth',
      '2',
      'Total bytes',
      '1.5 KB',
      'Dropped events',
      '1',
      'Last replay',
      '2026-05-25T09:00:00Z',
    ]));

    await act(async () => {
      await pressByLabel(tree, 'Reset counters');
    });
    expect(diagnostics.resetDiagnostics).toHaveBeenCalledTimes(1);
    expect(diagnostics.getDiagnostics).toHaveBeenCalledTimes(2);

    act(() => {
      pressByLabel(tree, 'Close');
    });
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  test('diagnostics load errors hide native exception details', async () => {
    diagnostics.getDiagnostics.mockRejectedValueOnce(
      new Error('/home/example/offline-queue.sqlite failed')
    );

    let tree;
    await act(async () => {
      tree = renderer.create(<SettingsDiagnostics onClose={() => {}} />);
    });
    await flush();

    expect(textValues(tree)).toContain('Could not load diagnostics. Please try again.');
    expect(textValues(tree)).not.toContain('/home/example/offline-queue.sqlite failed');
    expect(console.warn).toHaveBeenCalledWith(
      'Failed to load diagnostics',
      expect.any(Error)
    );
  });
});
