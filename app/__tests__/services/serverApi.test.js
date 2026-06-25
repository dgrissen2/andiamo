import * as SecureStore from 'expo-secure-store';
import {
  SERVER_AUTH_STATUS,
  readServerErrorPayload,
  readServerJson,
  saveGeneratedServerPasscode,
  saveServerPasscode,
  serverErrorFromResponse,
  serverAuthHeaders,
  serverFetch,
  serverUrl,
  setServerPasscodeOverride,
  validateServerPasscode,
} from '../../services/serverApi';

beforeEach(() => {
  jest.clearAllMocks();
  setServerPasscodeOverride('');
  global.fetch = jest.fn();
});

describe('serverApi', () => {
  test('serverUrl joins relative paths to the configured server URL', () => {
    expect(serverUrl('/health')).toMatch(/\/health$/);
    expect(serverUrl('health')).toMatch(/\/health$/);
    expect(() => serverUrl('https://example.test/health')).toThrow(/relative/);
  });

  test('serverAuthHeaders adds the stored passcode without dropping caller headers', async () => {
    SecureStore.getItemAsync.mockResolvedValueOnce('test-key');
    await expect(serverAuthHeaders({ Accept: 'application/json' })).resolves.toEqual({
      Accept: 'application/json',
      'X-API-Key': 'test-key',
    });
  });

  test('serverFetch sends authenticated requests through the shared helper', async () => {
    SecureStore.getItemAsync.mockResolvedValueOnce('test-key');
    global.fetch.mockResolvedValueOnce({ status: 200 });

    await serverFetch('/review/due', { headers: { Accept: 'application/json' } });

    expect(global.fetch).toHaveBeenCalledWith(
      expect.stringMatching(/\/review\/due$/),
      expect.objectContaining({
        headers: {
          Accept: 'application/json',
          'X-API-Key': 'test-key',
        },
      }),
    );
  });

  test('serverFetch uses the in-memory passcode override when set', async () => {
    setServerPasscodeOverride('override-key');
    global.fetch.mockResolvedValueOnce({ status: 200 });

    await serverFetch('/lessons/generate', { method: 'POST' });

    expect(SecureStore.getItemAsync).not.toHaveBeenCalled();
    expect(global.fetch.mock.calls[0][1].headers['X-API-Key']).toBe('override-key');
  });

  test('validateServerPasscode distinguishes accepted, rejected, and unknown states', async () => {
    global.fetch.mockResolvedValueOnce({ status: 200 });
    await expect(validateServerPasscode('good')).resolves.toBe(SERVER_AUTH_STATUS.ACCEPTED);

    global.fetch.mockResolvedValueOnce({ status: 401 });
    await expect(validateServerPasscode('bad')).resolves.toBe(SERVER_AUTH_STATUS.REJECTED);

    global.fetch.mockRejectedValueOnce(new TypeError('Network request failed'));
    await expect(validateServerPasscode('maybe')).resolves.toBe(SERVER_AUTH_STATUS.UNKNOWN);
  });

  test('save helpers trim passcodes before writing secure storage', async () => {
    await saveServerPasscode('  current  ');
    await saveGeneratedServerPasscode('  generated  ');

    expect(SecureStore.setItemAsync).toHaveBeenCalledWith('lesson_api_key', 'current');
    expect(SecureStore.setItemAsync).toHaveBeenCalledWith(
      'lesson_generated_api_key',
      'generated',
    );
  });

  test('readServerJson returns JSON for ok responses', async () => {
    const response = {
      ok: true,
      status: 200,
      json: jest.fn().mockResolvedValue({ ok: true }),
    };

    await expect(readServerJson(response)).resolves.toEqual({ ok: true });
  });

  test('serverErrorFromResponse preserves status, code, and fallback message', async () => {
    const response = {
      ok: false,
      status: 401,
      json: jest.fn().mockResolvedValue({ code: 'invalid_server_passcode' }),
    };

    const error = await serverErrorFromResponse(response);

    expect(error.message).toBe('HTTP 401');
    expect(error.status).toBe(401);
    expect(error.code).toBe('invalid_server_passcode');
  });

  test('readServerErrorPayload falls back when error JSON is unreadable', async () => {
    const response = {
      json: jest.fn().mockRejectedValue(new Error('not json')),
    };

    await expect(readServerErrorPayload(response, 'nope')).resolves.toEqual({ error: 'nope' });
  });
});
