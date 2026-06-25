import AsyncStorage from '@react-native-async-storage/async-storage';

const SESSION_KEY = '@production_session_id';

function uuidv4() {
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    const v = c === 'x' ? r : (r & 0x3) | 0x8;
    return v.toString(16);
  });
}

let _cachedSessionId = null;

export async function getSessionId() {
  if (_cachedSessionId) return _cachedSessionId;
  let id = await AsyncStorage.getItem(SESSION_KEY);
  if (!id) {
    id = uuidv4();
    await AsyncStorage.setItem(SESSION_KEY, id);
  }
  _cachedSessionId = id;
  return id;
}

export async function rotateSessionId() {
  const id = uuidv4();
  await AsyncStorage.setItem(SESSION_KEY, id);
  _cachedSessionId = id;
  return id;
}

export function freshAttemptId() {
  return uuidv4();
}

export function freshEvaluationId() {
  return uuidv4();
}

export function _resetForTest() {
  _cachedSessionId = null;
}
