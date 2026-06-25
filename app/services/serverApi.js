import * as SecureStore from 'expo-secure-store';
import { SERVER_URL } from '../config/server';

export const SERVER_PASSCODE_STORAGE = 'lesson_api_key';
export const GENERATED_SERVER_PASSCODE_STORAGE = 'lesson_generated_api_key';
export const SERVER_USER_ID_STORAGE = 'production_user_id';
export const DEFAULT_SERVER_USER_ID = 'default_user';

export const SERVER_AUTH_STATUS = Object.freeze({
  ACCEPTED: 'accepted',
  REJECTED: 'rejected',
  UNKNOWN: 'unknown',
});

let serverPasscodeOverride = '';

export function setServerPasscodeOverride(passcode) {
  serverPasscodeOverride = String(passcode || '').trim();
}

export function serverUrl(path = '') {
  const suffix = String(path || '');
  if (/^https?:\/\//i.test(suffix)) {
    throw new Error('serverUrl only accepts relative server paths');
  }
  return `${SERVER_URL}${suffix.startsWith('/') ? suffix : `/${suffix}`}`;
}

export async function getStoredServerPasscode() {
  return (await SecureStore.getItemAsync(SERVER_PASSCODE_STORAGE)) || '';
}

export async function getGeneratedServerPasscode() {
  return (await SecureStore.getItemAsync(GENERATED_SERVER_PASSCODE_STORAGE)) || '';
}

export async function saveServerPasscode(passcode) {
  await SecureStore.setItemAsync(SERVER_PASSCODE_STORAGE, String(passcode || '').trim());
}

export async function saveGeneratedServerPasscode(passcode) {
  await SecureStore.setItemAsync(
    GENERATED_SERVER_PASSCODE_STORAGE,
    String(passcode || '').trim(),
  );
}

export async function getServerUserId() {
  return (await SecureStore.getItemAsync(SERVER_USER_ID_STORAGE)) || DEFAULT_SERVER_USER_ID;
}

export async function serverAuthHeaders(extraHeaders = {}) {
  const passcode = serverPasscodeOverride || (await getStoredServerPasscode()).trim();
  return passcode
    ? { ...extraHeaders, 'X-API-Key': passcode }
    : { ...extraHeaders };
}

export async function serverFetch(path, options = {}) {
  const { headers = {}, ...rest } = options;
  return fetch(serverUrl(path), {
    ...rest,
    headers: await serverAuthHeaders(headers),
  });
}

export async function readServerPayload(response, fallbackPayload = {}) {
  return response.json().catch(() => fallbackPayload);
}

export async function readServerErrorPayload(response, fallbackError = 'Request failed') {
  return readServerPayload(response, { error: fallbackError });
}

export async function serverErrorFromResponse(
  response,
  { fallbackError = 'Request failed', includeMessage = false } = {},
) {
  const payload = await readServerErrorPayload(response, fallbackError);
  const message =
    payload.error ||
    (includeMessage ? payload.message : null) ||
    `HTTP ${response.status}`;
  const error = new Error(message);
  error.status = response.status;
  error.code = payload.code || (response.status === 401 ? 'invalid_server_passcode' : undefined);
  error.payload = payload;
  return error;
}

export async function readServerJson(
  response,
  { fallbackError = 'Request failed', includeMessage = false } = {},
) {
  if (!response.ok) {
    throw await serverErrorFromResponse(response, { fallbackError, includeMessage });
  }
  return response.json();
}

export async function validateServerPasscode(passcode) {
  const trimmed = String(passcode || '').trim();
  if (!trimmed) {
    return SERVER_AUTH_STATUS.REJECTED;
  }
  try {
    const response = await fetch(serverUrl('/health'), {
      headers: { 'X-API-Key': trimmed },
    });
    return response.status === 401
      ? SERVER_AUTH_STATUS.REJECTED
      : SERVER_AUTH_STATUS.ACCEPTED;
  } catch {
    return SERVER_AUTH_STATUS.UNKNOWN;
  }
}
