import React, { useState, useCallback, useEffect, useRef } from 'react';
import { View, Text, ActivityIndicator, StyleSheet, Alert } from 'react-native';
import { RefreshCw, SkipForward } from 'lucide-react-native';
import * as productionService from '../../services/productionService';
import { loadActiveTenses } from '../../services/productionSettings';
import {
  createSessionState,
  recordAttempt as recordFatigue,
  shouldEndSession,
  getSessionStats,
  selectDrillType,
  setBaseline,
  isFatigueBoostActive,
} from '../../utils/sessionFatigue';
import { rotateSessionId } from '../../utils/idempotency';
import { isEnabled } from '../../utils/featureFlags';
import { buildSession } from '../../services/sessionBuilder';
import * as clustersSeen from '../../services/clustersSeen';
import { productionPromptKey } from '../../utils/productionPrompts';
import {
  createTracker as createRecoveredTracker,
  recordFirstAttemptFail,
  clearPrompt as clearRecoveredPrompt,
  detectRecovered,
} from '../../utils/recoveredDetection';
import SessionIntro from './SessionIntro';
import AnchorRecallScreen from './AnchorRecallScreen';
import ClozeScreen from './ClozeScreen';
import ParaphraseScreen from './ParaphraseScreen';
import RoleCardScreen from './RoleCardScreen';
import VariationScreen from './VariationScreen';
import GuidedClusterScreen from './GuidedClusterScreen';
import ScenarioScreen from './ScenarioScreen';
import RipcordControls from './RipcordControls';
import SessionSummary from './SessionSummary';
import ReadingBoostScreen from '../review/reading-boost/ReadingBoostScreen';
import { Button } from '../ui';
import { colors, spacing, typography } from '../../theme/tokens';

const PHASES = {
  LOADING: 'loading',
  INTRO: 'intro',
  CLUSTER_INTRO: 'cluster_intro',
  READING_BOOST: 'reading_boost',
  DRILL: 'drill',
  SCENARIO: 'scenario',
  RIPCORD: 'ripcord',
  SUMMARY: 'summary',
};
const PRACTICE_PREP_ERROR = 'Could not prepare practice. Please try again.';
const ATTEMPT_RECORD_ERROR = 'Could not record this attempt. Please try again.';
const PRODUCTION_LOAD_ERROR = 'Could not load production practice. Please try again.';
const SCENARIO_PREP_ERROR = 'Could not prepare scenario practice. Skipping ahead.';

export default function ProduceSession({ onExit }) {
  const [phase, setPhase] = useState(PHASES.LOADING);
  const [dueWords, setDueWords] = useState([]);
  const [sessionItems, setSessionItems] = useState([]);
  const [currentIndex, setCurrentIndex] = useState(0);
  const [currentCard, setCurrentCard] = useState(null);
  const [currentCluster, setCurrentCluster] = useState(null);
  const [scenarioPrompt, setScenarioPrompt] = useState(null);
  const [drillType, setDrillType] = useState('anchor_recall');
  const [attemptNumber, setAttemptNumber] = useState(1);
  const [error, setError] = useState(null);
  const [loadingMessage, setLoadingMessage] = useState('Loading production review...');
  const [loadingRetryable, setLoadingRetryable] = useState(true);
  const [activeTenses, setActiveTenses] = useState([]);
  const [variationLoop, setVariationLoop] = useState(_emptyVariationLoop);
  const activeTensesRef = useRef([]);
  const fatigue = useRef(createSessionState());
  const recoveredTracker = useRef(createRecoveredTracker());
  // Track whether we have already counted a fatigue trigger event for this
  // session — so P.1 §22.1 counts at most once per session, not once per drill.
  const fatigueTriggerReported = useRef(false);
  const readingBoostPassedClusters = useRef(new Set());

  const loadDue = useCallback(async () => {
    try {
      setError(null);
      loadActiveTenses()
        .then((tenses) => {
          activeTensesRef.current = tenses;
          setActiveTenses(tenses);
        })
        .catch(() => {});
      const result = await productionService.getDueWords();
      const due = result.due || [];
      setDueWords(due);
      // P.1/G.5: count session_offered when intro renders with at least one card.
      if (due.length > 0) {
        try {
          const analytics = require('../../services/analyticsService');
          analytics.incrementCounter('session_offered', 1).catch(() => {});
        } catch {
          // ignore
        }
      }
      setPhase(PHASES.INTRO);
    } catch (e) {
      console.warn('Failed to load production practice', e);
      setLoadingMessage('Production practice unavailable');
      setLoadingRetryable(true);
      setError(PRODUCTION_LOAD_ERROR);
      setPhase(PHASES.LOADING);
    }
  }, []);

  useEffect(() => {
    loadDue();
  }, [loadDue]);

  const startSession = useCallback(async () => {
    await rotateSessionId();
    const tenses = await loadActiveTenses();
    activeTensesRef.current = tenses;
    setActiveTenses(tenses);
    setCurrentIndex(0);
    setAttemptNumber(1);
    setVariationLoop(_emptyVariationLoop());
    const items = buildSession(dueWords, {
      nowMs: Date.now(),
      userId: 'default_user',
      readingBoostGateAvailable: isEnabled('READING_BOOST_GATE_AVAILABLE'),
      scenarioProductionEnabled: isEnabled('SCENARIO_PRODUCTION_ENABLED'),
    });
    setSessionItems(items);
    fatigue.current = createSessionState();
    recoveredTracker.current = createRecoveredTracker();
    fatigueTriggerReported.current = false;
    readingBoostPassedClusters.current = new Set();
    if (isEnabled('READING_BOOST_ENABLED')) {
      clustersSeen.fetchAndCache().catch(() => {});
    }
    // P.1/G.5 §22.1 — count session_started for the start-rate metric.
    try {
      const analytics = require('../../services/analyticsService');
      analytics.incrementCounter('session_started', 1).catch(() => {});
    } catch {
      // ignore — analytics is best-effort
    }
    try {
      const baseline = await productionService.getBaseline('voice');
      if (baseline && baseline.baseline_ms) {
        fatigue.current = setBaseline(fatigue.current, baseline.baseline_ms);
      }
    } catch {
      // baseline fetch is best-effort; default fatigue ramp still applies
    }
    loadItem(0, items);
  }, [dueWords]);

  const loadItem = useCallback(
    async (index, itemsOverride = null) => {
      const items = itemsOverride || sessionItems;
      if (index >= items.length) {
        setPhase(PHASES.SUMMARY);
        return;
      }
      const item = items[index];
      setCurrentIndex(index);
      setCurrentCard(null);
      setCurrentCluster(null);
      setScenarioPrompt(null);
      setVariationLoop(_emptyVariationLoop());
      setError(null);
      setLoadingRetryable(true);

      if (item.type === 'cluster_intro') {
        setCurrentCluster(item.payload);
        setPhase(PHASES.CLUSTER_INTRO);
        return;
      }

      if (item.type === 'scenario') {
        if (!isEnabled('SCENARIO_PRODUCTION_ENABLED')) {
          loadItem(index + 1, items);
          return;
        }
        const cluster = item.payload;
        const boostKey = _readingBoostLocalKey(cluster);
        const needsReadingBoost =
          cluster?.is_new_cluster &&
          isEnabled('READING_BOOST_ENABLED') &&
          isEnabled('READING_BOOST_GATE_AVAILABLE') &&
          !readingBoostPassedClusters.current.has(boostKey);
        if (needsReadingBoost) {
          setCurrentCluster(cluster);
          setPhase(PHASES.READING_BOOST);
          return;
        }
        try {
          const tenses = cluster.active_tenses || activeTensesRef.current;
          const result = await productionService.getCluster({
            targetWords: cluster.target_words,
            clusterType: 'scenario',
            category: cluster.category,
            activeTenses: tenses,
            sync: true,
          });
          const generated = result.cluster || {};
          const prompt = productionService.pickScenarioPrompt(generated);
          if (
            !result.ready ||
            !productionService.isReadyScenarioCluster(generated) ||
            !prompt
          ) {
            loadItem(index + 1, items);
            return;
          }
          setCurrentCluster({
            ...cluster,
            ...generated,
            scenario_cluster_id: result.cache_key,
          });
          setScenarioPrompt({
            ...prompt,
            type: 'scenario_production',
            scenario: prompt.scenario || generated.scenario,
            tagged_words: prompt.tagged_words || cluster.target_words,
          });
          setDrillType('scenario_production');
          setPhase(PHASES.SCENARIO);
          return;
        } catch (e) {
          console.warn('Failed to prepare production scenario', e);
          setError(SCENARIO_PREP_ERROR);
          loadItem(index + 1, items);
          return;
        }
      }

      const word = item.payload;
      const wordKey = word?.key;
      if (!wordKey) {
        setLoadingMessage('Preparing B1 practice...');
        setError('This practice item is missing a word key.');
        setLoadingRetryable(false);
        setPhase(PHASES.LOADING);
        return;
      }
      try {
        setLoadingMessage('Preparing B1 practice...');
        setPhase(PHASES.LOADING);
        const card = await productionService.getReadyCard(wordKey, {
          activeTenses: activeTensesRef.current,
        });
        if (!productionService.isReadyProductionCard(card)) {
          setError('Practice sentence is still being prepared.');
          return;
        }
        setCurrentCard(card);
        const prompts = card.production_prompts || [];
        const hasCloze = prompts.some((p) => p.sentence && p.target_word);
        const hasParaphrase = prompts.some((p) => p.type === 'paraphrase');
        const hasRoleCard = prompts.some((p) => p.type === 'role_card');
        // A prompt with prompt_en/text + target_it but no cloze sentence is a variation.
        const available = ['anchor_recall'];
        if (hasCloze) available.push('cloze');
        if (hasParaphrase) available.push('paraphrase');
        if (hasRoleCard) available.push('role_card');
        const type = selectDrillType(fatigue.current, available);
        setDrillType(type || 'anchor_recall');
        setPhase(PHASES.DRILL);
      } catch (e) {
        console.warn('Failed to prepare production practice card', e);
        setLoadingMessage('Preparing B1 practice...');
        setError(PRACTICE_PREP_ERROR);
        setPhase(PHASES.LOADING);
      }
    },
    [sessionItems, activeTenses]
  );

  const handleDrillResult = useCallback(
    async (result) => {
      const item = sessionItems[currentIndex];
      const isScenario = item?.type === 'scenario';
      const clusterWords = currentCluster?.words || [];
      const wordTargets = isScenario ? clusterWords : [item?.payload].filter(Boolean);
      if (wordTargets.length === 0) return;
      const primaryTarget = wordTargets[0];

      const activeVariationPrompt = variationLoop.active
        ? variationLoop.prompts[variationLoop.index]
        : null;
      const activeDrillType = variationLoop.active ? 'variation' : drillType;
      const promptId = result.promptId || (variationLoop.active
        ? _variationPromptId(currentIndex, variationLoop.index, activeVariationPrompt)
        : isScenario
        ? `scenario_${currentCluster?.scenario_cluster_id || currentCluster?.cluster_id || currentIndex}`
        : `${drillType}_${currentIndex}`);
      const resultAttemptNumber = result.attemptNumber ?? attemptNumber;
      const detection = result.retryRequested
        ? { grade: result.grade, attemptNumber: resultAttemptNumber }
        : detectRecovered(recoveredTracker.current, {
            promptId,
            grade: result.grade,
            attemptNumber: resultAttemptNumber,
          });
      const submittedGrade = detection.grade;

      fatigue.current = recordFatigue(fatigue.current, {
        key: primaryTarget.key,
        grade: result.grade,
        drillType: activeDrillType,
        latencyMs: result.latencyMs,
      });

      // P.1 §22.1 — count session_fatigue_trigger_count once per session
      // when latency-based boost first fires.
      if (!fatigueTriggerReported.current && isFatigueBoostActive(fatigue.current)) {
        fatigueTriggerReported.current = true;
        try {
          const analytics = require('../../services/analyticsService');
          analytics.incrementCounter('session_fatigue_trigger_count', 1).catch(() => {});
        } catch {
          // ignore
        }
      }

      let recordFailed = false;
      try {
        for (const target of wordTargets) {
          const recordResult = await productionService.recordAttempt({
            key: target.key,
            promptId,
            promptType: isScenario ? 'scenario_production' : activeDrillType,
            grade: submittedGrade,
            inputMode: result.inputMode,
            attemptNumber: detection.attemptNumber,
            latencyMs: result.latencyMs,
            utteranceMs: result.utteranceMs,
            evaluationSource: result.evaluationSource || 'local',
            evaluationId: result.evaluationId || null,
          });
          if (recordResult?.ok === false && !recordResult?.deduped) {
            console.warn('Production attempt was not recorded', recordResult.error || recordResult);
            const message = ATTEMPT_RECORD_ERROR;
            recordFailed = true;
            setError(message);
            Alert.alert('Attempt not recorded', message);
          }
        }
      } catch (e) {
        console.warn('Failed to record production attempt', e);
        const message = ATTEMPT_RECORD_ERROR;
        recordFailed = true;
        setError(message);
        Alert.alert('Attempt not recorded', message);
      }

      if (recordFailed) return;

      if (result.grade === 'again' && resultAttemptNumber === 1) {
        recoveredTracker.current = recordFirstAttemptFail(
          recoveredTracker.current,
          promptId
        );
      }

      if (result.grade === 'again' || result.retryRequested) {
        setAttemptNumber((value) => value + 1);
        return;
      }

      recoveredTracker.current = clearRecoveredPrompt(
        recoveredTracker.current,
        promptId
      );

      if (variationLoop.active) {
        if (variationLoop.index < variationLoop.prompts.length - 1) {
          setVariationLoop((current) => ({
            ...current,
            index: current.index + 1,
          }));
          // Keep attempt_number monotonic for this key/session. The server
          // dedupes on key + session + attempt_number, not prompt_id.
          setAttemptNumber((value) => value + 1);
          return;
        }
        setVariationLoop(_emptyVariationLoop());
      } else if (!isScenario) {
        // Every successful base production drill gets tense/person followups.
        const prompts = _selectVariationPrompts(
          currentCard,
          activeTensesRef.current,
          result.promptKey
        );
        if (prompts.length > 0) {
          setVariationLoop({
            active: true,
            prompts,
            index: 0,
            inputMode: result.inputMode || 'voice',
          });
          setDrillType('variation');
          // Continue the same per-key attempt sequence into variations.
          setAttemptNumber((value) => value + 1);
          return;
        }
      }

      if (shouldEndSession(fatigue.current)) {
        setPhase(PHASES.SUMMARY);
        return;
      }

      const nextIndex = currentIndex + 1;
      setAttemptNumber(1);
      loadItem(nextIndex);
    },
    [
      sessionItems,
      currentIndex,
      currentCluster,
      drillType,
      attemptNumber,
      variationLoop,
      currentCard,
      loadItem,
    ]
  );

  const handleRipcordAction = useCallback(
    async (action) => {
      const word = sessionItems[currentIndex]?.payload;
      if (!word?.key) {
        setLoadingMessage('Preparing B1 practice...');
        setError('This practice item is missing a word key.');
        setLoadingRetryable(false);
        setPhase(PHASES.LOADING);
        return;
      }
      try {
        await productionService.ripcord({ key: word.key, action });
      } catch {
        // fire and forget
      }
      const nextIndex = currentIndex + 1;
      setAttemptNumber(1);
      setVariationLoop(_emptyVariationLoop());
      setPhase(PHASES.LOADING);
      loadItem(nextIndex);
    },
    [sessionItems, currentIndex, loadItem]
  );

  const handleReadingBoostComplete = useCallback(() => {
    readingBoostPassedClusters.current.add(_readingBoostLocalKey(currentCluster));
    loadItem(currentIndex);
  }, [currentCluster, currentIndex, loadItem]);

  const handleReadingBoostSkip = useCallback(() => {
    loadItem(currentIndex + 1);
  }, [currentIndex, loadItem]);

  const skipCurrentWord = useCallback(() => {
    setVariationLoop(_emptyVariationLoop());
    setAttemptNumber(1);
    setPhase(PHASES.LOADING);
    loadItem(currentIndex + 1);
  }, [currentIndex, loadItem]);

  const currentItem = sessionItems[currentIndex];
  const currentWord = currentItem?.type === 'word' ? currentItem.payload : null;
  const canActOnLoadingItem = phase === PHASES.LOADING && currentItem && error;
  const loadingSkipLabel = currentItem?.type === 'word' ? 'Skip this word' : 'Skip this item';

  if (phase === PHASES.LOADING) {
    return (
      <View style={styles.center}>
        {!error && <ActivityIndicator size="large" color={colors.accent} />}
        <Text style={styles.loadingText}>{loadingMessage}</Text>
        {error && <Text style={styles.error}>{error}</Text>}
        {canActOnLoadingItem && (
          <View style={styles.loadingActions}>
            {loadingRetryable && (
              <Button
                title="Try again"
                variant="accent"
                iconLeft={RefreshCw}
                onPress={() => loadItem(currentIndex)}
                fullWidth
              />
            )}
            <Button
              title={loadingSkipLabel}
              variant="ghost"
              iconLeft={SkipForward}
              onPress={() => loadItem(currentIndex + 1)}
              fullWidth
            />
          </View>
        )}
        {error && !currentItem && (
          <View style={styles.loadingActions}>
            <Button
              title="Try again"
              variant="accent"
              iconLeft={RefreshCw}
              onPress={loadDue}
              fullWidth
            />
            <Button
              title="Back"
              variant="secondary"
              onPress={onExit}
              fullWidth
            />
          </View>
        )}
      </View>
    );
  }

  if (phase === PHASES.INTRO) {
    return (
      <SessionIntro
        dueCount={dueWords.length}
        onStart={startSession}
        onBack={onExit}
      />
    );
  }

  if (phase === PHASES.CLUSTER_INTRO) {
    return (
      <GuidedClusterScreen
        cluster={currentCluster}
        onStart={() => loadItem(currentIndex + 1)}
        onSkip={() => loadItem(_nextIndexAfterCluster(sessionItems, currentIndex))}
      />
    );
  }

  if (phase === PHASES.READING_BOOST) {
    return (
      <ReadingBoostScreen
        targetWords={currentCluster?.target_words || []}
        category={currentCluster?.category || currentCluster?.cluster_id || 'general'}
        activeTenses={currentCluster?.active_tenses || activeTenses}
        onComplete={handleReadingBoostComplete}
        onSkip={handleReadingBoostSkip}
      />
    );
  }

  if (phase === PHASES.SCENARIO) {
    return (
      <ScenarioScreen
        cluster={currentCluster}
        prompt={scenarioPrompt}
        attemptNumber={attemptNumber}
        onResult={handleDrillResult}
        onRipcord={() => loadItem(currentIndex + 1)}
      />
    );
  }

  if (phase === PHASES.RIPCORD) {
    return (
      <RipcordControls
        wordKey={currentWord?.key}
        onAction={handleRipcordAction}
        onCancel={() => setPhase(PHASES.DRILL)}
      />
    );
  }

  if (phase === PHASES.SUMMARY) {
    return (
      <SessionSummary
        stats={getSessionStats(fatigue.current)}
        onDone={onExit}
      />
    );
  }

  // DRILL phase
  if (variationLoop.active) {
    const variationPrompt = variationLoop.prompts[variationLoop.index];
    return (
      <VariationScreen
        card={currentCard}
        prompt={variationPrompt}
        promptId={_variationPromptId(currentIndex, variationLoop.index, variationPrompt)}
        inputMode={variationLoop.inputMode}
        activeTenses={activeTensesRef.current}
        attemptNumber={attemptNumber}
        onResult={handleDrillResult}
        onRipcord={skipCurrentWord}
      />
    );
  }

  const clozePrompt = currentCard?.production_prompts?.find(
    (p) => p.sentence && p.target_word
  );
  if (drillType === 'cloze' && clozePrompt) {
    return (
      <ClozeScreen
        drill={clozePrompt}
        attemptNumber={attemptNumber}
        onResult={handleDrillResult}
        onRipcord={() => setPhase(PHASES.RIPCORD)}
      />
    );
  }

  // Flexible (LLM-evaluated) drills — paraphrase, role_card, variation.
  // For variation, accept type-tagged or shape-detected (prompt_en + target_it).
  const flexiblePrompt = currentCard?.production_prompts?.find((p) => {
    if (p.type === drillType) return true;
    if (drillType === 'variation') {
      return (p.prompt_en || p.text) && p.target_it && !(p.sentence && p.target_word);
    }
    return false;
  });
  if (drillType === 'paraphrase' && flexiblePrompt) {
    return (
      <ParaphraseScreen
        card={currentCard}
        prompt={flexiblePrompt}
        inputMode="text"
        activeTenses={activeTensesRef.current}
        attemptNumber={attemptNumber}
        onResult={handleDrillResult}
        onRipcord={() => setPhase(PHASES.RIPCORD)}
      />
    );
  }
  if (drillType === 'role_card' && flexiblePrompt) {
    return (
      <RoleCardScreen
        card={currentCard}
        prompt={flexiblePrompt}
        inputMode="text"
        activeTenses={activeTensesRef.current}
        attemptNumber={attemptNumber}
        onResult={handleDrillResult}
        onRipcord={() => setPhase(PHASES.RIPCORD)}
      />
    );
  }
  if (drillType === 'variation' && flexiblePrompt) {
    return (
      <VariationScreen
        card={currentCard}
        prompt={flexiblePrompt}
        inputMode="text"
        activeTenses={activeTensesRef.current}
        attemptNumber={attemptNumber}
        onResult={handleDrillResult}
        onRipcord={() => setPhase(PHASES.RIPCORD)}
      />
    );
  }

  return (
    <AnchorRecallScreen
      card={currentCard}
      inputMode="voice"
      activeTenses={activeTenses}
      promptId={`${drillType}_${currentIndex}`}
      attemptNumber={attemptNumber}
      onResult={handleDrillResult}
      onRipcord={() => setPhase(PHASES.RIPCORD)}
    />
  );
}

function _nextIndexAfterCluster(items, startIndex) {
  const targetWords = new Set(items[startIndex]?.payload?.target_words || []);
  const clusterId = items[startIndex]?.payload?.cluster_id;
  let i = startIndex + 1;
  while (i < items.length) {
    const item = items[i];
    if (item.type === 'word' && targetWords.has(item.payload?.key)) {
      i += 1;
      continue;
    }
    if (item.type === 'scenario' && item.payload?.cluster_id === clusterId) {
      i += 1;
      continue;
    }
    break;
  }
  return i;
}

function _readingBoostLocalKey(cluster) {
  const words = [...(cluster?.target_words || [])].sort().join('|');
  return `${cluster?.category || cluster?.cluster_id || 'general'}:${words}`;
}

function _emptyVariationLoop() {
  return { active: false, prompts: [], index: 0, inputMode: 'voice' };
}

function _variationPromptId(currentIndex, variationIndex, prompt) {
  if (prompt?.id) return `variation_${prompt.id}`;
  return `variation_${currentIndex}_${variationIndex + 1}`;
}

function _isVariationPrompt(prompt) {
  if (!prompt || typeof prompt !== 'object') return false;
  const cue = (prompt.prompt_en || prompt.text || prompt.prompt || '').trim();
  const target = (prompt.target_it || '').trim();
  if (!cue || !target) return false;
  if (prompt.sentence && prompt.target_word) return false;
  if (prompt.type && prompt.type !== 'variation') return false;
  return true;
}

function _selectVariationPrompts(card, activeTenses = [], excludedPromptKey = null) {
  const prompts = Array.isArray(card?.production_prompts) ? card.production_prompts : [];
  const activeSet = new Set(activeTenses.map((tense) => String(tense).toLowerCase()));
  const seenKeys = new Set();
  const candidates = prompts.filter((prompt) => {
    if (!_isVariationPrompt(prompt)) return false;
    const key = productionPromptKey(prompt);
    if (!key || key === excludedPromptKey || seenKeys.has(key)) return false;
    seenKeys.add(key);
    if (activeSet.size === 0) return true;
    if (!prompt.tense) return false;
    return activeSet.has(String(prompt.tense).toLowerCase());
  });

  const selected = [];
  const seenTenses = new Set();
  const seenPeople = new Set();
  for (const prompt of candidates) {
    const tense = String(prompt.tense || '').toLowerCase();
    const person = String(prompt.person || '').toLowerCase();
    const addsShape =
      (tense && !seenTenses.has(tense)) || (person && !seenPeople.has(person));
    if (!addsShape && selected.length > 0) continue;
    selected.push(prompt);
    if (tense) seenTenses.add(tense);
    if (person) seenPeople.add(person);
    if (selected.length === 3) return selected;
  }

  for (const prompt of candidates) {
    if (selected.includes(prompt)) continue;
    selected.push(prompt);
    if (selected.length === 3) return selected;
  }
  return selected;
}

const styles = StyleSheet.create({
  center: {
    alignItems: 'center',
    flex: 1,
    justifyContent: 'center',
    padding: spacing[6],
  },
  error: {
    color: colors.danger,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.base,
    lineHeight: Math.round(typography.size.base * typography.lineHeight.normal),
    marginTop: spacing[4],
    textAlign: 'center',
  },
  loadingText: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.base,
    lineHeight: Math.round(typography.size.base * typography.lineHeight.normal),
    marginTop: spacing[4],
    textAlign: 'center',
  },
  loadingActions: {
    gap: spacing[4],
    marginTop: spacing[6],
    maxWidth: 320,
    width: '100%',
  },
});
