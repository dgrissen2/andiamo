import AsyncStorage from '@react-native-async-storage/async-storage';
import { logWarning } from './analytics';

const SETTINGS_KEY = 'timer_settings';

export async function loadSettings() {
  try {
    const raw = await AsyncStorage.getItem(SETTINGS_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

export async function saveSettings(settings) {
  try {
    await AsyncStorage.setItem(SETTINGS_KEY, JSON.stringify(settings));
  } catch (e) {
    logWarning('Failed to save settings: ' + e.message);
  }
}

const DELETED_TASKS_KEY = 'deleted_task_names';

export async function loadDeletedTasks() {
  try {
    const raw = await AsyncStorage.getItem(DELETED_TASKS_KEY);
    return raw ? JSON.parse(raw) : [];
  } catch {
    return [];
  }
}

export async function saveDeletedTasks(tasks) {
  try {
    await AsyncStorage.setItem(DELETED_TASKS_KEY, JSON.stringify(tasks));
  } catch (e) {
    logWarning('Failed to save deleted tasks: ' + e.message);
  }
}
