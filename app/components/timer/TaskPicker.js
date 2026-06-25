import React, { useState, useEffect } from 'react';
import {
  View,
  Text,
  TextInput,
  Pressable,
  Modal,
  FlatList,
  StyleSheet,
  KeyboardAvoidingView,
  Platform,
} from 'react-native';
import { ArrowLeft, Plus, PlayCircle, Tag, X } from 'lucide-react-native';
import { Button } from '../ui';
import { colors, radii, spacing, typography } from '../../theme/tokens';
import { getUniqueTaskNames } from '../../services/sessionStorage';
import { loadDeletedTasks } from '../../services/settingsStorage';

export default function TaskPicker({ visible, onSelect, onCancel }) {
  const [recentTasks, setRecentTasks] = useState([]);
  const [isCreating, setIsCreating] = useState(false);
  const [newName, setNewName] = useState('');

  useEffect(() => {
    if (visible) {
      Promise.all([getUniqueTaskNames(), loadDeletedTasks()]).then(
        ([tasks, deleted]) => {
          const deletedSet = new Set(deleted);
          setRecentTasks(tasks.filter((t) => !deletedSet.has(t)));
        }
      );
      setIsCreating(false);
      setNewName('');
    }
  }, [visible]);

  function handleCreate() {
    if (newName.trim()) onSelect(newName.trim());
  }

  function renderItem({ item }) {
    if (item.key === '__new__') {
      return (
        <TaskRow
          icon={Plus}
          label={item.label}
          onPress={() => setIsCreating(true)}
        />
      );
    }
    if (item.key === '__skip__') {
      return (
        <TaskRow
          icon={PlayCircle}
          label={item.label}
          muted
          onPress={() => onSelect('Untitled')}
        />
      );
    }
    return (
      <TaskRow
        icon={Tag}
        label={item.label}
        onPress={() => onSelect(item.label)}
      />
    );
  }

  return (
    <Modal visible={visible} animationType="slide" transparent>
      <KeyboardAvoidingView
        style={styles.overlay}
        behavior={Platform.OS === 'ios' ? 'padding' : 'height'}
      >
        <View style={styles.sheet}>
          <View style={styles.header}>
            <View style={styles.headerSide}>
              <Button
                title="Cancel"
                variant="secondary"
                iconLeft={X}
                iconColor={colors.timer.text}
                size="sm"
                onPress={onCancel}
                style={styles.secondaryButton}
                textStyle={styles.secondaryButtonText}
              />
            </View>
            <Text style={styles.title}>Select Task</Text>
            <View style={styles.headerSide} />
          </View>

          {isCreating ? (
            <View style={styles.createSection}>
              <Text style={styles.createLabel}>What are you working on?</Text>
              <TextInput
                style={styles.input}
                placeholder="e.g., Italian workbook"
                placeholderTextColor={colors.timer.textMuted}
                value={newName}
                onChangeText={setNewName}
                onSubmitEditing={handleCreate}
                autoFocus
                returnKeyType="done"
                accessibilityLabel="New task name"
              />
              <View style={styles.createButtons}>
                <Button
                  title="Back"
                  variant="secondary"
                  iconLeft={ArrowLeft}
                  iconColor={colors.timer.text}
                  onPress={() => setIsCreating(false)}
                  style={styles.secondaryButton}
                  textStyle={styles.secondaryButtonText}
                />
                <Button
                  title="Start"
                  variant="accent"
                  iconLeft={PlayCircle}
                  onPress={handleCreate}
                  disabled={!newName.trim()}
                  style={styles.startButton}
                />
              </View>
            </View>
          ) : (
            <FlatList
              data={[
                { key: '__new__', label: 'Create new task' },
                ...recentTasks.map((t) => ({ key: t, label: t })),
                { key: '__skip__', label: 'Start without task name' },
              ]}
              keyExtractor={(item) => item.key}
              renderItem={renderItem}
            />
          )}
        </View>
      </KeyboardAvoidingView>
    </Modal>
  );
}

function TaskRow({ icon: Icon, label, muted = false, onPress }) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      onPress={onPress}
      style={({ pressed }) => [
        styles.listItem,
        pressed && styles.listItemPressed,
      ]}
    >
      <Icon
        color={muted ? colors.timer.textMuted : colors.timer.accent}
        size={18}
        strokeWidth={2}
      />
      <Text style={[styles.itemText, muted && styles.itemTextMuted]} numberOfLines={1}>
        {label}
      </Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  overlay: {
    backgroundColor: colors.scrim,
    flex: 1,
    justifyContent: 'flex-end',
  },
  sheet: {
    backgroundColor: colors.timer.background,
    borderTopLeftRadius: radii.xl,
    borderTopRightRadius: radii.xl,
    maxHeight: '70%',
    paddingBottom: spacing[9],
  },
  header: {
    alignItems: 'center',
    borderBottomColor: colors.timer.border,
    borderBottomWidth: 1,
    flexDirection: 'row',
    gap: spacing[3],
    paddingHorizontal: spacing[4],
    paddingVertical: spacing[3],
  },
  headerSide: {
    flex: 1,
  },
  title: {
    color: colors.timer.text,
    flex: 1,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.lg,
    fontWeight: typography.weight.semibold,
    lineHeight: Math.round(typography.size.lg * typography.lineHeight.snug),
    textAlign: 'center',
  },
  listItem: {
    alignItems: 'center',
    borderBottomColor: colors.timer.border,
    borderBottomWidth: 1,
    flexDirection: 'row',
    gap: spacing[3],
    minHeight: 56,
    paddingHorizontal: spacing[5],
  },
  listItemPressed: {
    backgroundColor: colors.timer.surface,
  },
  itemText: {
    color: colors.timer.text,
    flex: 1,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.base,
    lineHeight: Math.round(typography.size.base * typography.lineHeight.normal),
  },
  itemTextMuted: {
    color: colors.timer.textMuted,
  },
  createSection: {
    gap: spacing[5],
    padding: spacing[6],
  },
  createLabel: {
    color: colors.timer.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.lg,
    fontWeight: typography.weight.semibold,
    lineHeight: Math.round(typography.size.lg * typography.lineHeight.snug),
    textAlign: 'center',
  },
  input: {
    backgroundColor: colors.timer.surface,
    borderColor: colors.timer.border,
    borderRadius: radii.lg,
    borderWidth: 1,
    color: colors.timer.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.lg,
    minHeight: 52,
    paddingHorizontal: spacing[5],
    textAlign: 'center',
  },
  createButtons: {
    alignItems: 'center',
    flexDirection: 'row',
    gap: spacing[4],
    justifyContent: 'center',
  },
  secondaryButton: {
    backgroundColor: colors.timer.surface,
    borderColor: colors.timer.border,
  },
  secondaryButtonText: {
    color: colors.timer.text,
  },
  startButton: {
    backgroundColor: colors.timer.accent,
    borderColor: colors.timer.accent,
  },
});
