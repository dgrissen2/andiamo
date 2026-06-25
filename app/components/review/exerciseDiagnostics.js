import React, { useState } from 'react';
import { Text, TouchableOpacity, View } from 'react-native';
import { styles } from './reviewStyles';

const REVIEW_EXERCISE_LOG_PREFIX = '[ReviewExercises]';

export function logReviewExerciseStep(event, payload = {}) {
  try {
    console.log(REVIEW_EXERCISE_LOG_PREFIX, event, JSON.stringify(payload));
  } catch (e) {
    console.log(REVIEW_EXERCISE_LOG_PREFIX, event, payload);
  }
}

function skipCounts(skipped = []) {
  return skipped.reduce((acc, skip) => {
    const stage = skip?.stage || 'unknown';
    const reason = skip?.reason_code || 'unknown';
    const key = `${stage}:${reason}`;
    acc[key] = (acc[key] || 0) + 1;
    return acc;
  }, {});
}

function generatedExerciseKeys(exercises = []) {
  return exercises
    .map((exercise) => exercise?.canonical_key || exercise?.word)
    .filter(Boolean);
}

export function buildExerciseDiagnostics(data = {}, reviewedKeys = []) {
  const exercises = data.exercises || [];
  const skipped = data.skipped || [];
  return {
    client_trace_id: data.client_trace_id || null,
    server_trace_id: data.trace_id || null,
    reviewed_count: reviewedKeys.length,
    reviewed_keys: reviewedKeys,
    requested_count: data.requested_count ?? reviewedKeys.length,
    requested_target_count: data.requested_target_count ?? null,
    target_count: data.target_count ?? null,
    target_count_clamped: Boolean(data.target_count_clamped),
    eligible_count: data.eligible_count ?? reviewedKeys.length,
    generated_count: data.generated_count ?? exercises.length,
    generated_keys: generatedExerciseKeys(exercises),
    skipped,
    skip_counts: skipCounts(skipped),
    debug_traces: data.debug_traces || [],
  };
}

export function shouldShowExerciseDiagnostics(diagnostics) {
  if (!diagnostics) return false;
  const generated = Number(diagnostics.generated_count || 0);
  const requested = Number(diagnostics.requested_count || diagnostics.reviewed_count || 0);
  return (diagnostics.skipped || []).length > 0 || generated < requested;
}

function formatCountMap(counts = {}) {
  const entries = Object.entries(counts).sort((a, b) => b[1] - a[1]);
  if (entries.length === 0) return 'none';
  return entries.map(([key, count]) => `${key} x${count}`).join(', ');
}

function formatKeyList(keys = [], limit = 8) {
  if (!keys.length) return 'none';
  const visible = keys.slice(0, limit).join(', ');
  const hidden = keys.length - limit;
  return hidden > 0 ? `${visible}, +${hidden} more` : visible;
}

function formatSkippedExamples(skipped = [], limit = 5) {
  if (!skipped.length) return 'none';
  const visible = skipped.slice(0, limit).map((skip) => {
    const key = skip?.canonical_key || skip?.word || 'unknown';
    const reason = [skip?.stage, skip?.reason_code].filter(Boolean).join(':') || 'unknown';
    const field = skip?.field ? ` (${skip.field})` : '';
    return `${key} - ${reason}${field}`;
  });
  const hidden = skipped.length - limit;
  return hidden > 0 ? `${visible.join('; ')}; +${hidden} more` : visible.join('; ');
}

function formatServerSteps(debugTraces = [], limit = 8) {
  const events = [];
  (debugTraces || []).forEach((trace) => {
    const event = trace?.event;
    if (event && events[events.length - 1] !== event) {
      events.push(event);
    }
  });
  if (events.length === 0) return null;
  const visible = events.slice(0, limit).join(' > ');
  const hidden = events.length - limit;
  return hidden > 0 ? `${visible} > +${hidden} more` : visible;
}

export function ExerciseDiagnosticsPanel({ diagnostics, compact = false }) {
  const [expanded, setExpanded] = useState(false);
  if (!shouldShowExerciseDiagnostics(diagnostics)) return null;

  const skippedCount = diagnostics.skipped?.length || 0;
  const serverSteps = formatServerSteps(diagnostics.debug_traces);
  const traceLine = [
    diagnostics.client_trace_id || 'no-client-trace',
    diagnostics.server_trace_id || 'no-server-trace',
  ].join(' / ');

  return (
    <View style={[styles.diagnosticsPanel, compact && styles.diagnosticsPanelCompact]}>
      <TouchableOpacity
        accessibilityRole="button"
        accessibilityLabel={expanded ? 'Nascondi trace' : 'Mostra trace'}
        onPress={() => setExpanded((v) => !v)}
        hitSlop={{ top: 8, bottom: 8, left: 8, right: 8 }}
        style={styles.diagnosticsHeaderRow}
      >
        <Text style={styles.diagnosticsTitle}>
          {`${expanded ? '▾' : '▸'} Review exercise trace`}
        </Text>
      </TouchableOpacity>
      {expanded && (
        <>
          <Text style={styles.diagnosticsCode}>Trace {traceLine}</Text>
          <Text style={styles.diagnosticsText}>
            Reviewed {diagnostics.reviewed_count} | Requested {diagnostics.requested_count} |
            Eligible {diagnostics.eligible_count} | Generated {diagnostics.generated_count} |
            Skipped {skippedCount}
          </Text>
          {diagnostics.target_count !== null && (
            <Text style={styles.diagnosticsText}>
              Target {diagnostics.target_count}
              {diagnostics.target_count_clamped ? ' (clamped)' : ''}
              {diagnostics.requested_target_count !== null
                ? ` | Requested target ${diagnostics.requested_target_count}`
                : ''}
            </Text>
          )}
          <Text style={styles.diagnosticsText}>
            Generated keys: {formatKeyList(diagnostics.generated_keys)}
          </Text>
          <Text style={styles.diagnosticsText}>
            Skip counts: {formatCountMap(diagnostics.skip_counts)}
          </Text>
          <Text style={styles.diagnosticsText}>
            Skipped examples: {formatSkippedExamples(diagnostics.skipped)}
          </Text>
          {serverSteps && (
            <Text style={styles.diagnosticsMuted}>Server steps: {serverSteps}</Text>
          )}
        </>
      )}
    </View>
  );
}
