/**
 * Client-side Recovered grade detection (§1.5.6, ADR-003).
 *
 * A "recovered" attempt occurs when a learner fails their first attempt
 * (grade=again, attempt_number=1) on a specific prompt, then succeeds
 * on the second attempt within the same session. This module tracks
 * first-attempt fails per prompt_id and detects when a follow-up should
 * be promoted from a normal grade to "recovered".
 *
 * The server validates Recovered with the same rules (§1.5.6) and rejects
 * invalid claims with RECOVERED_INVALID, so detection here is best-effort —
 * never fabricate a recovered claim without a prior recorded fail.
 */

export function createTracker() {
  return {
    failedFirstAttempts: new Set(),
  };
}

export function recordFirstAttemptFail(tracker, promptId) {
  if (!promptId) return tracker;
  const next = new Set(tracker.failedFirstAttempts);
  next.add(promptId);
  return { ...tracker, failedFirstAttempts: next };
}

export function clearPrompt(tracker, promptId) {
  if (!promptId) return tracker;
  if (!tracker.failedFirstAttempts.has(promptId)) return tracker;
  const next = new Set(tracker.failedFirstAttempts);
  next.delete(promptId);
  return { ...tracker, failedFirstAttempts: next };
}

/**
 * Decide whether the current attempt should be promoted to "recovered".
 *
 * Returns { grade, attemptNumber, promoted } — the caller passes these
 * to the record API. Returns the original grade if no promotion applies.
 *
 * Rules (mirroring §1.5.6):
 *   - Only promote if the original grade is a non-failure (not "again").
 *   - Only on attempt_number === 2.
 *   - Only if the same prompt_id had a recorded first-attempt fail.
 */
export function detectRecovered(
  tracker,
  { promptId, grade, attemptNumber }
) {
  if (!promptId || !grade) return { grade, attemptNumber, promoted: false };
  if (attemptNumber !== 2) return { grade, attemptNumber, promoted: false };
  if (grade === "again") return { grade, attemptNumber, promoted: false };
  if (!tracker.failedFirstAttempts.has(promptId)) {
    return { grade, attemptNumber, promoted: false };
  }
  return { grade: "recovered", attemptNumber: 2, promoted: true };
}
