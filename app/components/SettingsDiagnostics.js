import React, { useEffect, useState, useCallback } from 'react';
import { View, Text, ScrollView, StyleSheet } from 'react-native';
import { RefreshCw, RotateCcw, X } from 'lucide-react-native';
import { Button } from './ui';
import { colors, radii, spacing, typography } from '../theme/tokens';
import * as diagnostics from '../services/diagnosticsService';

const DIAGNOSTICS_LOAD_ERROR = 'Could not load diagnostics. Please try again.';

/**
 * SettingsDiagnostics (P.2).
 *
 * Renders the offline-queue diagnostics object: depth, dropped count,
 * total bytes, last replay time. Reset button clears the counters.
 */
export default function SettingsDiagnostics({ onClose }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);

  const refresh = useCallback(async () => {
    try {
      setError(null);
      setData(await diagnostics.getDiagnostics());
    } catch (e) {
      console.warn('Failed to load diagnostics', e);
      setError(DIAGNOSTICS_LOAD_ERROR);
    }
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  const handleReset = useCallback(async () => {
    await diagnostics.resetDiagnostics();
    await refresh();
  }, [refresh]);

  if (error) {
    return (
      <View style={styles.center}>
        <Text style={styles.error}>{error}</Text>
      </View>
    );
  }

  if (!data) {
    return (
      <View style={styles.center}>
        <Text style={styles.dim}>Loading…</Text>
      </View>
    );
  }

  return (
    <ScrollView style={styles.container} contentContainerStyle={styles.content}>
      <Text style={styles.title}>Diagnostics</Text>
      <Text style={styles.subtitle}>Local offline-queue health</Text>

      <View style={styles.card}>
        <Row label="Queue depth" value={String(data.queueDepth)} />
        <Row label="Total bytes" value={_formatBytes(data.totalBytes)} />
        <Row label="Dropped events" value={String(data.droppedCount)} />
        <Row label="Last replay" value={data.lastReplayAt || '—'} />
      </View>

      <View style={styles.buttonRow}>
        <Button
          title="Refresh"
          variant="accent"
          iconLeft={RefreshCw}
          onPress={refresh}
          style={styles.accentButton}
        />
        <Button
          title="Reset counters"
          variant="secondary"
          iconLeft={RotateCcw}
          iconColor={colors.timer.text}
          onPress={handleReset}
          style={styles.secondaryButton}
          textStyle={styles.secondaryButtonText}
        />
      </View>

      {onClose && (
        <Button
          title="Close"
          variant="ghost"
          iconLeft={X}
          iconColor={colors.timer.textMuted}
          onPress={onClose}
          textStyle={styles.closeText}
        />
      )}
    </ScrollView>
  );
}

function Row({ label, value }) {
  return (
    <View style={styles.row}>
      <Text style={styles.rowLabel}>{label}</Text>
      <Text style={styles.rowValue}>{value}</Text>
    </View>
  );
}

function _formatBytes(b) {
  if (!b) return '0 B';
  if (b < 1024) return `${b} B`;
  if (b < 1024 * 1024) return `${(b / 1024).toFixed(1)} KB`;
  return `${(b / (1024 * 1024)).toFixed(2)} MB`;
}

const styles = StyleSheet.create({
  container: {
    backgroundColor: colors.timer.background,
    flex: 1,
  },
  content: {
    gap: spacing[5],
    padding: spacing[6],
  },
  center: {
    alignItems: 'center',
    backgroundColor: colors.timer.background,
    flex: 1,
    justifyContent: 'center',
    padding: spacing[6],
  },
  title: {
    color: colors.timer.text,
    fontFamily: typography.fontFamily.serif,
    fontSize: typography.size['3xl'],
    fontWeight: typography.weight.bold,
    lineHeight: Math.round(typography.size['3xl'] * typography.lineHeight.snug),
  },
  subtitle: {
    color: colors.timer.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.base,
    lineHeight: Math.round(typography.size.base * typography.lineHeight.normal),
  },
  card: {
    backgroundColor: colors.timer.surface,
    borderColor: colors.timer.border,
    borderRadius: radii.lg,
    borderWidth: 1,
  },
  row: {
    borderBottomColor: colors.timer.border,
    borderBottomWidth: 1,
    flexDirection: 'row',
    justifyContent: 'space-between',
    paddingHorizontal: spacing[5],
    paddingVertical: spacing[4],
  },
  rowLabel: {
    color: colors.timer.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.base,
  },
  rowValue: {
    color: colors.timer.accent,
    fontFamily: typography.fontFamily.mono,
    fontSize: typography.size.base,
    fontVariant: ['tabular-nums'],
  },
  buttonRow: {
    flexDirection: 'row',
    gap: spacing[3],
  },
  accentButton: {
    backgroundColor: colors.timer.accent,
    borderColor: colors.timer.accent,
    flex: 1,
  },
  secondaryButton: {
    backgroundColor: colors.timer.surface,
    borderColor: colors.timer.border,
    flex: 1,
  },
  secondaryButtonText: {
    color: colors.timer.text,
  },
  closeText: {
    color: colors.timer.textMuted,
  },
  error: {
    color: colors.dangerSoft,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.base,
  },
  dim: {
    color: colors.timer.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.base,
  },
});
