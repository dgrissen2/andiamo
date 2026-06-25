import React, { useEffect, useState } from 'react';
import {
  ActivityIndicator,
  KeyboardAvoidingView,
  Platform,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { KeyRound } from 'lucide-react-native';
import { setServerPasscode } from '../services/lessonGenerator';
import { SERVER_PASSCODE } from '../config/server';
import {
  SERVER_AUTH_STATUS,
  getGeneratedServerPasscode,
  getStoredServerPasscode,
  saveGeneratedServerPasscode,
  saveServerPasscode,
  validateServerPasscode,
} from '../services/serverApi';
import { Button } from './ui';
import { colors, radii, spacing, typography } from '../theme/tokens';

export default function ServerPasscodeGate({ children }) {
  const [ready, setReady] = useState(false);
  const [needsPasscode, setNeedsPasscode] = useState(false);
  const [passcode, setPasscode] = useState('');
  const [message, setMessage] = useState('');
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    let cancelled = false;

    async function boot() {
      const [storedPasscodeRaw, generatedPasscodeRaw] = await Promise.all([
        getStoredServerPasscode(),
        getGeneratedServerPasscode(),
      ]);
      const storedPasscode = storedPasscodeRaw || '';
      const generatedPasscode = generatedPasscodeRaw || '';
      const bundledPasscode = SERVER_PASSCODE.trim();
      const shouldUseBundledPasscode = Boolean(
        bundledPasscode && bundledPasscode !== generatedPasscode.trim()
      );
      const candidatePasscode = shouldUseBundledPasscode
        ? bundledPasscode
        : storedPasscode.trim() || bundledPasscode;
      if (cancelled) return;
      if (!candidatePasscode) {
        setNeedsPasscode(true);
        setReady(true);
        return;
      }

      setServerPasscode(candidatePasscode);
      const authStatus = await validateServerPasscode(candidatePasscode);
      if (cancelled) return;
      if (authStatus === SERVER_AUTH_STATUS.REJECTED) {
        if (shouldUseBundledPasscode) {
          await saveGeneratedServerPasscode(bundledPasscode);
        }
        setPasscode(candidatePasscode);
        setMessage('The saved server passcode was rejected.');
        setNeedsPasscode(true);
      } else if (
        authStatus === SERVER_AUTH_STATUS.ACCEPTED
        && (shouldUseBundledPasscode || candidatePasscode !== storedPasscode.trim())
      ) {
        await Promise.all([
          saveServerPasscode(candidatePasscode),
          shouldUseBundledPasscode
            ? saveGeneratedServerPasscode(candidatePasscode)
            : Promise.resolve(),
        ]);
      }
      setReady(true);
    }

    boot();
    return () => {
      cancelled = true;
    };
  }, []);

  async function savePasscode() {
    const trimmed = passcode.trim();
    if (!trimmed) {
      setMessage('Enter your server passcode.');
      return;
    }

    setSaving(true);
    setMessage('');
    const authStatus = await validateServerPasscode(trimmed);
    if (authStatus === SERVER_AUTH_STATUS.REJECTED) {
      setSaving(false);
      setMessage('That passcode was rejected by the server.');
      return;
    }
    if (authStatus === SERVER_AUTH_STATUS.UNKNOWN) {
      setSaving(false);
      setMessage('Could not reach the server. Check your connection and try again.');
      return;
    }

    await saveServerPasscode(trimmed);
    setServerPasscode(trimmed);
    setNeedsPasscode(false);
    setSaving(false);
  }

  if (!ready) {
    return (
      <SafeAreaView style={styles.loading}>
        <ActivityIndicator color={colors.accent} />
      </SafeAreaView>
    );
  }

  if (needsPasscode) {
    return (
      <SafeAreaView style={styles.safeArea}>
        <KeyboardAvoidingView
          behavior={Platform.OS === 'ios' ? 'padding' : undefined}
          style={styles.container}
        >
          <View style={styles.panel}>
            <View style={styles.iconWrap}>
              <KeyRound color={colors.textInverse} size={24} strokeWidth={2.2} />
            </View>
            <Text style={styles.title}>Server Passcode</Text>
            <Text style={styles.subtitle}>
              Use the same passcode configured on the Andiamo server.
            </Text>
            <TextInput
              accessibilityLabel="Server passcode"
              autoCapitalize="none"
              autoCorrect={false}
              onChangeText={setPasscode}
              placeholder="Enter server passcode"
              placeholderTextColor={colors.textSubtle}
              secureTextEntry
              style={styles.input}
              value={passcode}
            />
            {message ? <Text style={styles.message}>{message}</Text> : null}
            <Button
              accessibilityLabel="Save server passcode"
              disabled={saving}
              fullWidth
              loading={saving}
              onPress={savePasscode}
              title="Save"
            />
          </View>
        </KeyboardAvoidingView>
      </SafeAreaView>
    );
  }

  return children;
}

const styles = StyleSheet.create({
  safeArea: {
    backgroundColor: colors.background,
    flex: 1,
  },
  loading: {
    alignItems: 'center',
    backgroundColor: colors.background,
    flex: 1,
    justifyContent: 'center',
  },
  container: {
    alignItems: 'center',
    flex: 1,
    justifyContent: 'center',
    padding: spacing[6],
  },
  panel: {
    alignItems: 'stretch',
    backgroundColor: colors.surface,
    borderColor: colors.border,
    borderRadius: radii.lg,
    borderWidth: 1,
    gap: spacing[5],
    maxWidth: 420,
    padding: spacing[7],
    width: '100%',
  },
  iconWrap: {
    alignItems: 'center',
    alignSelf: 'center',
    backgroundColor: colors.inverse,
    borderRadius: radii.full,
    height: 52,
    justifyContent: 'center',
    width: 52,
  },
  title: {
    color: colors.text,
    fontFamily: typography.fontFamily.serif,
    fontSize: typography.size['2xl'],
    fontWeight: typography.weight.bold,
    textAlign: 'center',
  },
  subtitle: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.base,
    lineHeight: Math.round(typography.size.base * typography.lineHeight.normal),
    textAlign: 'center',
  },
  input: {
    backgroundColor: colors.overlay,
    borderColor: colors.border,
    borderRadius: radii.md,
    borderWidth: 1,
    color: colors.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.md,
    minHeight: 50,
    paddingHorizontal: spacing[5],
  },
  message: {
    color: colors.danger,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
    fontWeight: typography.weight.semibold,
    textAlign: 'center',
  },
});
