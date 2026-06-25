import { logError } from '../services/analytics';

export const TRANSLATION_LOOKUP_ERROR_MESSAGE = 'Translation failed. Please try again.';
export const TRANSLATION_SAVE_ERROR_MESSAGE = 'Save failed. Please try again.';
export const TRANSLATION_SPEECH_ERROR_MESSAGE = 'Voice lookup failed. Please try again.';
export const TRANSLATION_B1_MARK_ERROR_MESSAGE = "Couldn't update B1 category. Please try again.";

const FALLBACK_ERROR_MESSAGE = 'Something went wrong. Please try again.';
const INTERNAL_ERROR_PATTERN = /(traceback|\/users\/|\/home\/|\/var\/|\/tmp\/|https?:\/\/|\bat\s+\S+\s+\()/i;

export function reportTranslationError(error, context) {
  const normalizedError = error instanceof Error
    ? error
    : new Error(String(error || 'Unknown translation error'));
  logError(normalizedError, { context });
}

export function getVisibleTranslationError(error) {
  const message = error instanceof Error
    ? error.message.trim()
    : (typeof error === 'string' ? error.trim() : '');
  if (!message || INTERNAL_ERROR_PATTERN.test(message)) {
    return FALLBACK_ERROR_MESSAGE;
  }
  return message;
}

export function getVisibleSpeechError(error) {
  const message = getVisibleTranslationError(error);
  if (/microphone|permission/i.test(message)) {
    return 'Microphone permission is required for voice lookup.';
  }
  if (/network|offline|connection/i.test(message)) {
    return 'Voice lookup needs a working connection. Please try again.';
  }
  return TRANSLATION_SPEECH_ERROR_MESSAGE;
}
