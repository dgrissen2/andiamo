import React, { useState } from 'react';
import { View, StyleSheet } from 'react-native';
import { BarChart3, Settings, Timer } from 'lucide-react-native';
import { TimerProvider } from '../../contexts/TimerContext';
import { colors, spacing } from '../../theme/tokens';
import { SegmentedControl } from '../ui';
import TimerScreen from './TimerScreen';
import StatisticsScreen from './StatisticsScreen';
import SettingsScreen from './SettingsScreen';

const TABS = [
  { value: 'timer', label: 'Timer', icon: Timer },
  { value: 'stats', label: 'Stats', icon: BarChart3 },
  { value: 'settings', label: 'Settings', icon: Settings },
];

function TimerAppInner() {
  const [activeTab, setActiveTab] = useState('timer');

  return (
    <View style={styles.container}>
      <View style={styles.content}>
        {activeTab === 'timer' && <TimerScreen />}
        {activeTab === 'stats' && <StatisticsScreen isVisible={activeTab === 'stats'} />}
        {activeTab === 'settings' && <SettingsScreen isVisible={activeTab === 'settings'} />}
      </View>

      <View style={styles.tabBar}>
        <SegmentedControl
          accessibilityLabel="Timer sections"
          options={TABS}
          value={activeTab}
          onChange={setActiveTab}
          tone="dark"
        />
      </View>
    </View>
  );
}

export default function TimerApp() {
  return (
    <TimerProvider>
      <TimerAppInner />
    </TimerProvider>
  );
}

const styles = StyleSheet.create({
  container: {
    backgroundColor: colors.timer.background,
    flex: 1,
  },
  content: {
    flex: 1,
  },
  tabBar: {
    backgroundColor: colors.timer.background,
    borderTopColor: colors.timer.border,
    borderTopWidth: 1,
    paddingBottom: spacing[7],
    paddingHorizontal: spacing[5],
    paddingTop: spacing[3],
  },
});
