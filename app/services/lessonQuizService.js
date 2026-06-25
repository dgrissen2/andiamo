/**
 * Lesson quiz service.
 *
 * The quiz is generated lazily on the server (once) and cached. POST returns 200
 * with the cached exercises/answers markdown, or 202 pending while a background
 * job runs. `warmLessonQuiz` is a fire-and-forget trigger (first audio play);
 * `getLessonQuiz` polls until the quiz is ready (Quiz-tab open).
 */

import { readServerErrorPayload, serverFetch } from './serverApi';

const defaultSleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

/**
 * Single request. Returns { ready: true, exercises, answers } on 200,
 * { ready: false } on 202 (pending), or throws on any other status.
 */
export async function fetchLessonQuiz(lessonId, tenses = []) {
  const resp = await serverFetch(`/lessons/${encodeURIComponent(lessonId)}/quiz`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ tenses }),
  });
  if (resp.status === 200) {
    const data = await resp.json();
    return { ready: true, exercises: data.exercises || '', answers: data.answers || '' };
  }
  if (resp.status === 202) {
    return { ready: false };
  }
  const err = await readServerErrorPayload(resp, '');
  throw new Error(err.error || `Quiz request failed: ${resp.status}`);
}

/** Fire-and-forget warm trigger; swallows errors (first audio play). */
export function warmLessonQuiz(lessonId, tenses = []) {
  fetchLessonQuiz(lessonId, tenses).catch(() => {});
}

/**
 * Poll until the quiz is ready. Resolves to { exercises, answers }.
 * Throws on a request error or if it stays pending past maxAttempts.
 */
export async function getLessonQuiz(
  lessonId,
  tenses = [],
  { pollMs = 2500, maxAttempts = 30, sleep = defaultSleep } = {},
) {
  for (let attempt = 0; attempt < maxAttempts; attempt += 1) {
    const result = await fetchLessonQuiz(lessonId, tenses);
    if (result.ready) {
      return { exercises: result.exercises, answers: result.answers };
    }
    await sleep(pollMs);
  }
  throw new Error('Quiz is taking too long. Please try again.');
}
