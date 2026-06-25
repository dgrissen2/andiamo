/**
 * Client-side analytics counter relay (P.1 instrumentation).
 *
 * Posts allow-listed counter increments to /internal/analytics/incr.
 * Errors are swallowed: analytics must never block real user flows.
 */

import { serverFetch } from './serverApi';

const ALLOWED_COUNTERS = new Set([
  'session_started',
  'session_offered',
  'session_fatigue_trigger_count',
  'dropped_events_count',
  'user_complaint_count',
  'badge_confusion_incidents',
]);

export async function incrementCounter(counter, delta = 1) {
  if (!ALLOWED_COUNTERS.has(counter)) return { ok: false, reason: 'not_allowed' };
  if (!Number.isInteger(delta) || delta <= 0 || delta > 1000) {
    return { ok: false, reason: 'invalid_delta' };
  }
  try {
    const resp = await serverFetch('/internal/analytics/incr', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({ counter, delta }),
    });
    return { ok: resp.ok };
  } catch {
    return { ok: false, reason: 'network' };
  }
}

export const _allowedForTest = ALLOWED_COUNTERS;
