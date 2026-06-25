import React from 'react';
import { ActivityIndicator, Modal, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { useReviewSettings } from '../../contexts/ReviewSettingsContext';
import { colors, spacing, typography } from '../../theme/tokens';
import ReviewSettingsScreen from './ReviewSettingsScreen';

export default function ReviewSettingsHost() {
  const { isSettingsOpen, closeSettings, settingsReady } = useReviewSettings();

  return (
    <Modal
      animationType="slide"
      onRequestClose={closeSettings}
      presentationStyle="fullScreen"
      visible={isSettingsOpen}
    >
      <SafeAreaView style={styles.container}>
        {settingsReady ? (
          <ReviewSettingsScreen />
        ) : (
          <View style={styles.loading}>
            <ActivityIndicator size="large" color={colors.accent} />
            <Text style={styles.loadingText}>Loading settings...</Text>
          </View>
        )}
      </SafeAreaView>
    </Modal>
  );
}

const styles = StyleSheet.create({
  container: {
    backgroundColor: colors.background,
    flex: 1,
  },
  loading: {
    alignItems: 'center',
    flex: 1,
    justifyContent: 'center',
    padding: spacing[8],
  },
  loadingText: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.base,
    marginTop: spacing[4],
  },
});
