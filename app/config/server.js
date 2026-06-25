const FALLBACK_SERVER_URL = 'http://localhost:8080';

function normalizeServerUrl(rawUrl) {
  const value = String(rawUrl || FALLBACK_SERVER_URL).trim();
  return value.replace(/\/+$/, '');
}

export const SERVER_URL = normalizeServerUrl(
  process.env.EXPO_PUBLIC_ANDIAMO_SERVER_URL
    || process.env.ANDIAMO_SERVER_URL
    || process.env.SERVER_URL
    || FALLBACK_SERVER_URL
);

export const SERVER_PASSCODE = String(
  process.env.EXPO_PUBLIC_ANDIAMO_SERVER_PASSCODE || ''
).trim();

export default SERVER_URL;
