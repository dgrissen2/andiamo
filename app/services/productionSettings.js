import AsyncStorage from '@react-native-async-storage/async-storage';

export const DEFAULT_ACTIVE_TENSES = [
  'passato prossimo',
  'imperfetto',
  'futuro semplice',
  'condizionale presente',
  'trapassato prossimo',
  'imperativo',
];

const TENSE_STORAGE_KEY = '@review_tenses';

export async function loadActiveTenses() {
  try {
    const raw = await AsyncStorage.getItem(TENSE_STORAGE_KEY);
    if (!raw) return [...DEFAULT_ACTIVE_TENSES];
    const saved = JSON.parse(raw);
    if (Array.isArray(saved) && saved.length > 0 && saved.every((t) => typeof t === 'string')) {
      return saved;
    }
  } catch {
    // Fall through to default.
  }
  return [...DEFAULT_ACTIVE_TENSES];
}
