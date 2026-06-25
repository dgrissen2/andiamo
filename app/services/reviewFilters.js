import AsyncStorage from '@react-native-async-storage/async-storage';

export const B1_PRIORITY_OPTIONS = ['B1_CORE', 'B1_PLUS', 'B1_NA'];
export const DEFAULT_ACTIVE_B1_PRIORITIES = ['B1_CORE', 'B1_PLUS'];
export const B1_PRIORITY_STORAGE_KEY = '@review_b1_priorities';

function _normalizeB1PriorityValue(value) {
  const normalized = String(value || '').trim().toUpperCase();
  return B1_PRIORITY_OPTIONS.includes(normalized) ? normalized : null;
}

export function normalizeB1Priorities(value, fallback = DEFAULT_ACTIVE_B1_PRIORITIES) {
  if (!Array.isArray(value)) return [...fallback];
  const allowed = new Set(B1_PRIORITY_OPTIONS);
  const normalized = value
    .map((priority) => String(priority || '').trim().toUpperCase())
    .filter((priority, index, all) => allowed.has(priority) && all.indexOf(priority) === index);
  return normalized.length > 0 ? normalized : [...fallback];
}

export async function loadActiveB1Priorities() {
  try {
    const raw = await AsyncStorage.getItem(B1_PRIORITY_STORAGE_KEY);
    if (!raw) return [...DEFAULT_ACTIVE_B1_PRIORITIES];
    return normalizeB1Priorities(JSON.parse(raw));
  } catch {
    return [...DEFAULT_ACTIVE_B1_PRIORITIES];
  }
}

export async function saveActiveB1Priorities(priorities) {
  const normalized = normalizeB1Priorities(priorities);
  await AsyncStorage.setItem(B1_PRIORITY_STORAGE_KEY, JSON.stringify(normalized));
  return normalized;
}

export function getWordB1Priority(word) {
  if (!word || typeof word !== 'object') return null;
  const metadata = word.b1_metadata && typeof word.b1_metadata === 'object'
    ? word.b1_metadata
    : {};
  for (const priority of [
    word.priority,
    metadata.priority,
    word.b1_difficulty_tag,
    metadata.b1_difficulty_tag,
  ]) {
    const normalized = _normalizeB1PriorityValue(priority);
    if (normalized) return normalized;
  }
  return null;
}

export function filterWordsByB1Priorities(words, priorities) {
  if (!Array.isArray(words)) return [];
  const normalized = normalizeB1Priorities(priorities, []);
  if (normalized.length === 0) return [...words];
  return words.filter((word) => normalized.includes(getWordB1Priority(word)));
}

export function b1PriorityQuery(priorities) {
  const normalized = normalizeB1Priorities(priorities, []);
  if (normalized.length === 0) return '';
  return `b1_priorities=${encodeURIComponent(normalized.join(','))}`;
}
