import React, { useEffect, useRef } from 'react';
import { Animated, StyleSheet, Text, View } from 'react-native';
import { Layers } from 'lucide-react-native';
import { Card } from '../ui';
import { colors, spacing, typography } from '../../theme/tokens';

/**
 * ClusterTransition (E.5).
 *
 * Brief animated divider shown between cluster sections. Auto-advances
 * after a short delay. Pure UI sugar — no business logic.
 */
export default function ClusterTransition({ label, onDone, duration = 1200 }) {
  const opacity = useRef(new Animated.Value(0)).current;

  useEffect(() => {
    Animated.sequence([
      Animated.timing(opacity, { toValue: 1, duration: 250, useNativeDriver: true }),
      Animated.delay(duration - 500),
      Animated.timing(opacity, { toValue: 0, duration: 250, useNativeDriver: true }),
    ]).start(({ finished }) => {
      if (finished) onDone?.();
    });
  }, [opacity, duration, onDone]);

  return (
    <View style={styles.container}>
      <Animated.View style={[styles.divider, { opacity }]}>
        <Card variant="overlay" padding="lg" style={styles.card}>
          <Layers color={colors.accent} size={26} strokeWidth={2} />
          <Text style={styles.text}>{label || 'Cluster complete'}</Text>
        </Card>
      </Animated.View>
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    alignItems: 'center',
    flex: 1,
    justifyContent: 'center',
    padding: spacing[8],
  },
  divider: {
    alignItems: 'center',
    width: '100%',
  },
  card: {
    alignItems: 'center',
    gap: spacing[3],
    maxWidth: 320,
    width: '100%',
  },
  text: {
    color: colors.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.xl,
    fontWeight: typography.weight.semibold,
    lineHeight: Math.round(typography.size.xl * typography.lineHeight.snug),
    textAlign: 'center',
  },
});
