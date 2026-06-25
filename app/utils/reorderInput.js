export const MAX_REORDER_PROMPT_CHARS = 2000;
export const MAX_REORDER_CHIP_COUNT = 40;
export const MAX_REORDER_TOKEN_CHARS = 80;

export function getReorderTokens(text, options = {}) {
  const rawText = String(text || '');
  const maxPromptChars = getPositiveLimit(options.maxPromptChars, MAX_REORDER_PROMPT_CHARS);
  const maxTokens = getPositiveLimit(options.maxTokens, MAX_REORDER_CHIP_COUNT);
  const maxTokenChars = getPositiveLimit(options.maxTokenChars, MAX_REORDER_TOKEN_CHARS);

  if (rawText.length > maxPromptChars) return [];

  const parts = rawText.split('/');
  if (parts.length > maxTokens) return [];

  return parts.reduce((tokens, token) => {
    if (tokens === null) return null;
    return pushToken(tokens, token, maxTokens, maxTokenChars) ? tokens : null;
  }, []) || [];
}

export function insertTokenAtSelection(answer, selection, token) {
  const current = String(answer || '');
  const cleanToken = String(token || '').trim();
  if (!cleanToken || codePointLength(cleanToken) > MAX_REORDER_TOKEN_CHARS) {
    return {
      answer: current,
      selection: normalizeSelection(selection, current.length),
    };
  }

  const { start, end } = normalizeSelection(selection, current.length);
  const before = current.slice(0, start);
  const after = current.slice(end);
  const spaceBefore = before.length > 0 && !before.endsWith(' ') ? ' ' : '';
  const spaceAfter = after.length > 0 && !after.startsWith(' ') ? ' ' : '';
  const nextAnswer = before + spaceBefore + cleanToken + spaceAfter + after;
  const cursor = before.length + spaceBefore.length + cleanToken.length + spaceAfter.length;

  return {
    answer: nextAnswer,
    selection: { start: cursor, end: cursor },
  };
}

function normalizeSelection(selection, answerLength) {
  const start = Number.isFinite(selection?.start) ? selection.start : answerLength;
  const end = Number.isFinite(selection?.end) ? selection.end : start;
  const boundedStart = Math.max(0, Math.min(answerLength, start));
  const boundedEnd = Math.max(0, Math.min(answerLength, end));

  return {
    start: Math.min(boundedStart, boundedEnd),
    end: Math.max(boundedStart, boundedEnd),
  };
}

function pushToken(tokens, token, maxTokens, maxTokenChars) {
  const cleanToken = token.trim();
  if (!cleanToken) return true;
  if (codePointLength(cleanToken) > maxTokenChars) return false;
  if (tokens.length >= maxTokens) return false;
  tokens.push(cleanToken);
  return true;
}

function getPositiveLimit(value, fallback) {
  return Number.isFinite(value) && value > 0 ? Math.floor(value) : fallback;
}

function codePointLength(value) {
  return Array.from(value).length;
}
