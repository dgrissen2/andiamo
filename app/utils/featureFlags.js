// Feature flags for progressive rollout of production mode features.
// Defaults represent the currently shipped runtime surface.

const DEFAULT_FLAGS = {
  // Milestone A: core infrastructure (always on once A ships)
  PRODUCTION_RECORD_ENABLED: true,
  PRODUCTION_DUE_ENABLED: true,

  // Milestone B: anchor session + UI
  ANCHOR_SESSION_ENABLED: true,
  CLOZE_SCREEN_ENABLED: true,
  FAST_PHRASE_SCREEN_ENABLED: true,

  // Milestone C: SRS advancement + fatigue
  PRODUCTION_SRS_ENABLED: false,
  SESSION_FATIGUE_ENABLED: false,

  // Milestone D: LLM evaluation
  LLM_EVALUATION_ENABLED: false,

  // Milestone E/F: scenarios for overdue/weak clusters, plus Reading Boost
  // before new-cluster scenarios.
  READING_BOOST_ENABLED: true,
  SCENARIO_PRODUCTION_ENABLED: true,
  // Milestone F: Reading Boost gate before new-cluster scenarios.
  READING_BOOST_GATE_AVAILABLE: true,

  // Milestone F: cluster precomputation
  CLUSTER_PRECOMPUTE_ENABLED: false,

  // Milestone G: daily review hybrid
  DAILY_REVIEW_HYBRID_ENABLED: false,
};

const FLAGS = { ...DEFAULT_FLAGS };

export function isEnabled(flagName) {
  return FLAGS[flagName] === true;
}

export function getAll() {
  return { ...FLAGS };
}

// For testing only
export function _setFlag(flagName, value) {
  if (flagName in FLAGS) {
    FLAGS[flagName] = value;
  }
}

export function _resetAll() {
  Object.keys(FLAGS).forEach((k) => {
    FLAGS[k] = DEFAULT_FLAGS[k] === true;
  });
}
