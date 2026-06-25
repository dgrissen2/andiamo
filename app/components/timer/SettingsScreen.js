import React, { useState, useEffect } from 'react';
import {
  View,
  Text,
  ScrollView,
  Switch,
  Alert,
  Share,
  StyleSheet,
  Modal,
} from 'react-native';
import {
  Activity,
  Bell,
  Database,
  FileJson,
  FileText,
  Minus,
  Plus,
  RefreshCw,
  Trash2,
  Volume2,
} from 'lucide-react-native';
import { Button, IconButton } from '../ui';
import { useTimer } from '../../contexts/TimerContext';
import { saveSettings, loadDeletedTasks, saveDeletedTasks } from '../../services/settingsStorage';
import {
  getUniqueTaskNames,
  getAllSessions,
  exportSessionsJSON,
  exportSessionsCSV,
} from '../../services/sessionStorage';
import { colors, radii, spacing, typography } from '../../theme/tokens';
import SettingsDiagnostics from '../SettingsDiagnostics';

function Stepper({ label, value, min, max, onChange }) {
  return (
    <View style={styles.stepperRow}>
      <Text style={styles.stepperLabel}>{label}</Text>
      <View style={styles.stepperControls}>
        <IconButton
          accessibilityLabel={`Decrease ${label}`}
          icon={Minus}
          size="sm"
          variant="solid"
          disabled={value <= min}
          onPress={() => value > min && onChange(value - 1)}
          style={styles.stepperButton}
        />
        <Text style={styles.stepperValue}>{value}</Text>
        <IconButton
          accessibilityLabel={`Increase ${label}`}
          icon={Plus}
          size="sm"
          variant="solid"
          disabled={value >= max}
          onPress={() => value < max && onChange(value + 1)}
          style={styles.stepperButton}
        />
      </View>
    </View>
  );
}

export default function SettingsScreen({ isVisible }) {
  const { state, updateSettings } = useTimer();
  const settings = state.settings;
  const [sessionCount, setSessionCount] = useState(0);
  const [taskNames, setTaskNames] = useState([]);
  const [deletedTasks, setDeletedTasks] = useState([]);
  const [diagnosticsVisible, setDiagnosticsVisible] = useState(false);

  useEffect(() => {
    if (isVisible) {
      getAllSessions().then((s) => setSessionCount(s.length));
      Promise.all([getUniqueTaskNames(), loadDeletedTasks()]).then(([names, deleted]) => {
        const dSet = new Set(deleted);
        setTaskNames(names.filter((n) => !dSet.has(n)));
        setDeletedTasks(deleted);
      });
    }
  }, [isVisible]);

  function update(key, value) {
    const next = { ...settings, [key]: value };
    updateSettings(next);
    saveSettings(next);
  }

  async function handleExportJSON() {
    const all = await getAllSessions();
    if (all.length === 0) {
      Alert.alert('No Data', 'Complete some focus sessions first.');
      return;
    }
    const json = await exportSessionsJSON();
    await Share.share({ message: json, title: 'Focus Sessions (JSON)' });
  }

  async function handleExportCSV() {
    const all = await getAllSessions();
    if (all.length === 0) {
      Alert.alert('No Data', 'Complete some focus sessions first.');
      return;
    }
    const csv = await exportSessionsCSV();
    await Share.share({ message: csv, title: 'Focus Sessions (CSV)' });
  }

  function handleDeleteTask(name) {
    const next = [...deletedTasks, name];
    setDeletedTasks(next);
    setTaskNames(taskNames.filter((t) => t !== name));
    saveDeletedTasks(next);
  }

  return (
    <ScrollView style={styles.container} showsVerticalScrollIndicator={false}>
      <View style={styles.content}>
        <Section title="Timer Settings">
          <Stepper
            label={`Focus Duration: ${settings.focusDurationMinutes} min`}
            value={settings.focusDurationMinutes}
            min={1}
            max={60}
            onChange={(v) => update('focusDurationMinutes', v)}
          />
          <Stepper
            label={`Short Break: ${settings.shortBreakDurationMinutes} min`}
            value={settings.shortBreakDurationMinutes}
            min={1}
            max={30}
            onChange={(v) => update('shortBreakDurationMinutes', v)}
          />
          <Stepper
            label={`Long Break: ${settings.longBreakDurationMinutes} min`}
            value={settings.longBreakDurationMinutes}
            min={5}
            max={60}
            onChange={(v) => update('longBreakDurationMinutes', v)}
          />
          <Stepper
            label={`Sessions until Long Break: ${settings.sessionsUntilLongBreak}`}
            value={settings.sessionsUntilLongBreak}
            min={2}
            max={8}
            onChange={(v) => update('sessionsUntilLongBreak', v)}
          />
          <ToggleRow
            label="Auto-Advance Timer"
            value={settings.autoAdvanceEnabled}
            onValueChange={(v) => update('autoAdvanceEnabled', v)}
            icon={RefreshCw}
          />
        </Section>

        <Section title="Sound Settings">
          <ToggleRow
            label="Ticking Sound"
            value={settings.tickingSoundEnabled}
            onValueChange={(v) => update('tickingSoundEnabled', v)}
            icon={Volume2}
          />
          <ToggleRow
            label="Alarm Sound"
            value={settings.alarmSoundEnabled}
            onValueChange={(v) => update('alarmSoundEnabled', v)}
            icon={Bell}
          />
        </Section>

        <Section title="Diagnostics">
          <Button
            title="View offline-queue diagnostics"
            variant="secondary"
            iconLeft={Activity}
            iconColor={colors.timer.text}
            onPress={() => setDiagnosticsVisible(true)}
            style={styles.darkButton}
            textStyle={styles.darkButtonText}
          />
          <Text style={styles.footnote}>
            Shows queue depth, dropped events, and last replay attempt.
          </Text>
        </Section>

        <Modal
          visible={diagnosticsVisible}
          animationType="slide"
          onRequestClose={() => setDiagnosticsVisible(false)}
        >
          <SettingsDiagnostics onClose={() => setDiagnosticsVisible(false)} />
        </Modal>

        <Section title="Data Export">
          <Button
            title="Export as JSON"
            variant="secondary"
            iconLeft={FileJson}
            iconColor={colors.timer.text}
            onPress={handleExportJSON}
            style={styles.darkButton}
            textStyle={styles.darkButtonText}
          />
          <Button
            title="Export as CSV"
            variant="secondary"
            iconLeft={FileText}
            iconColor={colors.timer.text}
            onPress={handleExportCSV}
            style={styles.darkButton}
            textStyle={styles.darkButtonText}
          />
          <Text style={styles.footnote}>{sessionCount} sessions recorded</Text>
        </Section>

        <Section title="Saved Task Names">
          {taskNames.length === 0 ? (
            <Text style={styles.footnote}>No saved task names</Text>
          ) : (
            taskNames.map((name) => (
              <View key={name} style={styles.taskRow}>
                <Text style={styles.taskName} numberOfLines={1}>{name}</Text>
                <Button
                  title="Delete"
                  variant="secondary"
                  size="sm"
                  iconLeft={Trash2}
                  iconColor={colors.timer.textMuted}
                  onPress={() => handleDeleteTask(name)}
                  style={styles.deleteButton}
                  textStyle={styles.deleteText}
                />
              </View>
            ))
          )}
          <Text style={styles.footnote}>
            Deleting removes from quick-pick but not from session history.
          </Text>
        </Section>

        <View style={styles.card}>
          <View style={styles.aboutRow}>
            <View style={styles.aboutLabel}>
              <Database color={colors.timer.textMuted} size={18} strokeWidth={2} />
              <Text style={styles.toggleLabel}>Version</Text>
            </View>
            <Text style={styles.footnote}>1.0.0</Text>
          </View>
        </View>
      </View>
    </ScrollView>
  );
}

function Section({ title, children }) {
  return (
    <View style={styles.section}>
      <Text style={styles.sectionTitle}>{title}</Text>
      <View style={styles.card}>{children}</View>
    </View>
  );
}

function ToggleRow({ label, value, onValueChange, icon: Icon = Bell }) {
  return (
    <View style={styles.toggleRow}>
      <View style={styles.toggleLabelRow}>
        <Icon color={colors.timer.textMuted} size={17} strokeWidth={2} />
        <Text style={styles.toggleLabel}>{label}</Text>
      </View>
      <Switch
        value={value}
        onValueChange={onValueChange}
        trackColor={{ false: colors.timer.border, true: colors.timer.accent }}
        thumbColor={colors.timer.text}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
  },
  content: {
    gap: spacing[6],
    padding: spacing[5],
    paddingBottom: spacing[9],
  },
  section: {
    gap: spacing[3],
  },
  sectionTitle: {
    color: colors.timer.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
    fontWeight: typography.weight.semibold,
    paddingLeft: spacing[2],
  },
  card: {
    backgroundColor: colors.timer.surface,
    borderColor: colors.timer.border,
    borderRadius: radii.lg,
    borderWidth: 1,
    gap: spacing[4],
    padding: spacing[5],
  },
  stepperRow: {
    gap: spacing[3],
  },
  stepperLabel: {
    color: colors.timer.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.md,
  },
  stepperControls: {
    alignItems: 'center',
    flexDirection: 'row',
    gap: spacing[5],
  },
  stepperButton: {
    backgroundColor: colors.timer.surfaceElevated,
  },
  stepperValue: {
    color: colors.timer.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.lg,
    fontVariant: ['tabular-nums'],
    fontWeight: typography.weight.semibold,
    minWidth: 30,
    textAlign: 'center',
  },
  toggleRow: {
    alignItems: 'center',
    flexDirection: 'row',
    justifyContent: 'space-between',
  },
  toggleLabelRow: {
    alignItems: 'center',
    flexDirection: 'row',
    gap: spacing[3],
  },
  toggleLabel: {
    color: colors.timer.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.md,
  },
  darkButton: {
    backgroundColor: colors.timer.surfaceElevated,
    borderColor: colors.timer.border,
  },
  darkButtonText: {
    color: colors.timer.text,
  },
  footnote: {
    color: colors.timer.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
    fontStyle: 'italic',
    lineHeight: Math.round(typography.size.sm * typography.lineHeight.normal),
  },
  taskRow: {
    alignItems: 'center',
    flexDirection: 'row',
    gap: spacing[3],
    justifyContent: 'space-between',
  },
  taskName: {
    color: colors.timer.text,
    flex: 1,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.md,
  },
  deleteButton: {
    backgroundColor: colors.timer.surfaceElevated,
    borderColor: colors.timer.border,
  },
  deleteText: {
    color: colors.timer.textMuted,
  },
  aboutRow: {
    alignItems: 'center',
    flexDirection: 'row',
    justifyContent: 'space-between',
  },
  aboutLabel: {
    alignItems: 'center',
    flexDirection: 'row',
    gap: spacing[3],
  },
});
