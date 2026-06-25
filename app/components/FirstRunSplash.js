import React, { useEffect } from 'react';
import { StatusBar } from 'expo-status-bar';
import { Image, Pressable, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { colors, spacing, typography } from '../theme/tokens';

const AUTO_DISMISS_MS = 1600;

export default function FirstRunSplash({ onDone }) {
  useEffect(() => {
    const id = setTimeout(onDone, AUTO_DISMISS_MS);
    return () => clearTimeout(id);
  }, [onDone]);

  return (
    <SafeAreaView style={styles.safeArea}>
      <StatusBar style="light" />
      <Pressable
        accessibilityRole="button"
        accessibilityLabel="Continue to Andiamo"
        onPress={onDone}
        style={styles.container}
      >
        <View style={styles.content}>
          <Image source={require('../assets/icon.png')} style={styles.mark} />
          <Text style={styles.title}>Andiamo</Text>
          <Text style={styles.subtitle}>Ascolta. Ripeti. Produci.</Text>
        </View>
        <Text style={styles.action}>Continue</Text>
      </Pressable>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safeArea: {
    backgroundColor: colors.inverse,
    flex: 1,
  },
  container: {
    alignItems: 'center',
    flex: 1,
    justifyContent: 'center',
    padding: spacing[7],
  },
  content: {
    alignItems: 'center',
    gap: spacing[4],
  },
  mark: {
    borderRadius: 24,
    height: 96,
    width: 96,
  },
  title: {
    color: colors.textInverse,
    fontFamily: typography.fontFamily.serif,
    fontSize: typography.size['4xl'],
    fontWeight: typography.weight.bold,
  },
  subtitle: {
    color: colors.textInverseMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.md,
    fontWeight: typography.weight.semibold,
    textAlign: 'center',
  },
  action: {
    alignSelf: 'center',
    bottom: spacing[10],
    color: colors.textInverseMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
    fontWeight: typography.weight.semibold,
    position: 'absolute',
  },
});
