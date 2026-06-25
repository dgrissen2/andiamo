import React from 'react';
import { View, Text, StyleSheet } from 'react-native';
import { MapPinned } from 'lucide-react-native';
import { Card, Chip } from '../ui';
import { colors, spacing, typography } from '../../theme/tokens';
import FlexibleDrillScreen from './FlexibleDrillScreen';

/**
 * ScenarioScreen (§11.8, E.5).
 *
 * Wraps FlexibleDrillScreen with a scenario shell — adds context framing
 * (e.g., "You're at the train station ticket window. The clerk says...").
 *
 * For NEW clusters this screen is gated by featureFlags.READING_BOOST_GATE_AVAILABLE
 * (false until Milestone F ships). The parent ProduceSession does the gating;
 * this component just renders.
 */
export default function ScenarioScreen({ cluster, prompt, attemptNumber, onResult, onRipcord }) {
  const scenarioText = prompt?.scenario || cluster?.scenario || 'Use the cluster words in a short response.';

  return (
    <View style={styles.container}>
      <Card variant="overlay" padding="md" style={styles.scenarioBanner}>
        <Chip label="Scenario" icon={MapPinned} variant="warning" />
        <Text style={styles.scenarioText}>{scenarioText}</Text>
      </Card>
      <FlexibleDrillScreen
        drillType="scenario_production"
        card={{
          key: cluster?.cluster_id,
          translation: scenarioText,
          target_it_example: prompt?.target_it,
        }}
        prompt={prompt}
        attemptNumber={attemptNumber}
        onResult={onResult}
        onRipcord={onRipcord}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1 },
  scenarioBanner: {
    gap: spacing[3],
    margin: spacing[4],
  },
  scenarioText: {
    color: colors.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.md,
    lineHeight: Math.round(typography.size.md * typography.lineHeight.normal),
  },
});
