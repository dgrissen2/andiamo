import React, { useState, useCallback } from 'react';
import { View, StyleSheet } from 'react-native';
import { isEnabled } from '../utils/featureFlags';
import ReviewScreen from './ReviewScreen';
import ProduceSession from './production/ProduceSession';
import WrittenProduceScreen from './produce/WrittenProduceScreen';
import ConjugationProduceScreen from './produce/ConjugationProduceScreen';
import DailyReview from './review/DailyReview';
import { SegmentedControl } from './ui';
import { colors, spacing } from '../theme/tokens';

// Which experience the Produce tab launches:
//  'conjugation' — verbecc-backed conjugation drill (server /review/production/conjugation)
//  'written'     — WIP client-generated written-produce screen; not fully functioning yet
//  'audio'       — audio ProduceSession (kept, not removed)
const PRODUCE_VARIANT = 'conjugation';

function renderProduce(onExit) {
  if (PRODUCE_VARIANT === 'written') return <WrittenProduceScreen />;
  if (PRODUCE_VARIANT === 'audio') return <ProduceSession onExit={onExit} />;
  return <ConjugationProduceScreen onExit={onExit} />;
}

const DAILY_TAB = { id: 'daily', label: 'Daily' };
const TABS_WITHOUT_DAILY = [
  { id: 'recognize', label: 'Recognize' },
  { id: 'produce', label: 'Produce' },
];

function _tabsForFlag() {
  if (isEnabled('DAILY_REVIEW_HYBRID_ENABLED')) {
    return [DAILY_TAB, ...TABS_WITHOUT_DAILY];
  }
  return TABS_WITHOUT_DAILY;
}

const TABS = _tabsForFlag();

export default function ReviewTabRouter() {
  // G.4: default flips from Recognize → Daily Review when the flag is on.
  const [activeTab, setActiveTab] = useState(
    isEnabled('DAILY_REVIEW_HYBRID_ENABLED') ? 'daily' : 'recognize'
  );
  const [inSession, setInSession] = useState(false);

  const handleExitProduction = useCallback(() => {
    // Actually leave Produce (Back / summary Done) — land on Daily (if enabled) or
    // Recognize, instead of immediately re-rendering the Produce screen.
    setInSession(false);
    setActiveTab(isEnabled('DAILY_REVIEW_HYBRID_ENABLED') ? 'daily' : 'recognize');
  }, []);

  if (activeTab === 'produce' && inSession) {
    return renderProduce(handleExitProduction);
  }

  return (
    <View style={styles.container}>
      <SegmentedControl
        accessibilityLabel="Review mode"
        value={activeTab}
        onChange={(tabId) => {
          setActiveTab(tabId);
          setInSession(false);
        }}
        options={TABS.filter(
          (tab) => tab.id !== 'produce' || isEnabled('ANCHOR_SESSION_ENABLED')
        ).map((tab) => ({ value: tab.id, label: tab.label }))}
        style={styles.tabBar}
      />

      <View style={styles.content}>
        {activeTab === 'daily' && (
          <DailyReview
            onLaunchRecognition={() => setActiveTab('recognize')}
            onLaunchProduction={() => {
              setActiveTab('produce');
              setInSession(true);
            }}
          />
        )}
        {activeTab === 'recognize' && <ReviewScreen isVisible={activeTab === 'recognize'} />}
        {activeTab === 'produce' && renderProduce(handleExitProduction)}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    backgroundColor: colors.background,
  },
  tabBar: {
    marginHorizontal: spacing[5],
    marginTop: spacing[3],
    marginBottom: spacing[4],
  },
  content: {
    flex: 1,
  },
});
