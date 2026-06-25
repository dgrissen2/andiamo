/**
 * Notice helper for LLM cost-cap fallback (§13.5, D.4).
 *
 * When /evaluate returns 402 LLM_BUDGET_EXCEEDED, the client routes to a
 * self-grade UI and shows the user a brief notice. This module returns
 * the notice text so the screen can render consistent copy.
 */

export const FALLBACK_REASON_BUDGET = 'budget_exceeded';
export const FALLBACK_REASON_NETWORK = 'network';
export const FALLBACK_REASON_EVAL_ERROR = 'evaluator_error';

export function getFallbackNotice(reason) {
  switch (reason) {
    case FALLBACK_REASON_BUDGET:
      return {
        title: 'Daily AI feedback limit reached',
        body: "We've used today's AI feedback budget. Grade yourself for now — full feedback returns tomorrow.",
      };
    case FALLBACK_REASON_NETWORK:
      return {
        title: 'No connection',
        body: "We couldn't reach the evaluator. Grade yourself; we'll sync when you're back online.",
      };
    case FALLBACK_REASON_EVAL_ERROR:
      return {
        title: 'Evaluator hiccup',
        body: "The evaluator returned something we couldn't parse. Grade yourself this time.",
      };
    default:
      return {
        title: 'Self-grade',
        body: 'Please grade yourself.',
      };
  }
}
