import AsyncStorage from '@react-native-async-storage/async-storage';
import {
  DEFAULT_ACTIVE_B1_PRIORITIES,
  normalizeB1Priorities,
} from './reviewFilters';
import {
  DEFAULT_WRITTEN_PRODUCE_BATCH_SIZE,
  DEFAULT_WRITTEN_PRODUCE_TENSES,
  normalizeBatchSize,
  normalizeTenses,
} from '../utils/writtenProduceGenerator';

const WRITTEN_PRODUCE_SETTINGS_KEY = '@written_produce_settings';

export async function loadWrittenProduceSettings() {
  try {
    const raw = await AsyncStorage.getItem(WRITTEN_PRODUCE_SETTINGS_KEY);
    if (!raw) return defaultWrittenProduceSettings();
    const parsed = JSON.parse(raw);
    return normalizeWrittenProduceSettings(parsed);
  } catch {
    return defaultWrittenProduceSettings();
  }
}

export async function saveWrittenProduceSettings(settings) {
  const normalized = normalizeWrittenProduceSettings(settings);
  await AsyncStorage.setItem(WRITTEN_PRODUCE_SETTINGS_KEY, JSON.stringify(normalized));
  return normalized;
}

export function defaultWrittenProduceSettings() {
  return {
    batchSize: DEFAULT_WRITTEN_PRODUCE_BATCH_SIZE,
    b1Priorities: [...DEFAULT_ACTIVE_B1_PRIORITIES],
    categories: [],
    tenses: [...DEFAULT_WRITTEN_PRODUCE_TENSES],
  };
}

export function normalizeWrittenProduceSettings(settings = {}) {
  return {
    batchSize: normalizeBatchSize(settings.batchSize),
    b1Priorities: normalizeB1Priorities(
      settings.b1Priorities,
      DEFAULT_ACTIVE_B1_PRIORITIES
    ),
    categories: Array.isArray(settings.categories)
      ? settings.categories.filter((category) => typeof category === 'string' && category)
      : [],
    tenses: normalizeTenses(settings.tenses),
  };
}
