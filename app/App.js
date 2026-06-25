import { StatusBar } from 'expo-status-bar';
import { useState, useEffect, useCallback, useRef } from 'react';
import { View, StyleSheet, Linking } from 'react-native';
import { SafeAreaView, SafeAreaProvider } from 'react-native-safe-area-context';
import * as Notifications from 'expo-notifications';
import AsyncStorage from '@react-native-async-storage/async-storage';
import ModeToggle from './components/ModeToggle';
import LessonList from './components/LessonList';
import LessonPlayer from './components/LessonPlayer';
import NewLessonScreen from './components/NewLessonScreen';
import TimerApp from './components/timer/TimerApp';
import DictionaryScreen from './components/DictionaryScreen';
import ReviewTabRouter from './components/ReviewTabRouter';
import AppSettingsGear from './components/AppSettingsGear';
import FirstRunSplash from './components/FirstRunSplash';
import ReviewSettingsHost from './components/review/ReviewSettingsHost';
import ServerPasscodeGate from './components/ServerPasscodeGate';
import { ReviewSettingsProvider } from './contexts/ReviewSettingsContext';
import useLessons from './hooks/useLessons';
import useLessonGenerator from './hooks/useLessonGenerator';
import { trackLessonPlaybackStarted } from './services/analytics';
import { getSrsStats } from './services/reviewService';
import { colors, spacing } from './theme/tokens';
import { isListenDeepLink } from './utils/deepLinks';
import {
  FIRST_RUN_SPLASH_KEY,
  getFirstRunSplashDecision,
} from './utils/firstRunSplash';

Notifications.setNotificationHandler({
  handleNotification: async () => ({
    shouldShowBanner: true,
    shouldShowList: true,
    shouldPlaySound: true,
    shouldSetBadge: false,
  }),
});

function AppContent() {
  const [mode, setMode] = useState('lessons');
  const [selectedLesson, setSelectedLesson] = useState(null);
  const [lessonView, setLessonView] = useState('list'); // list | player | new
  const lessons = useLessons();

  const [dueCount, setDueCount] = useState(0);
  const [autoListen, setAutoListen] = useState(false);
  const [firstRunState, setFirstRunState] = useState({
    ready: false,
    showSplash: false,
  });
  const runtimeListenHandledRef = useRef(false);

  const generator = useLessonGenerator({
    onComplete: () => lessons.refresh(),
  });

  // Handle deep links (andiamo://listen, plus temporary parola://listen alias)
  const handleDeepLink = useCallback(({ url }) => {
    if (isListenDeepLink(url)) {
      runtimeListenHandledRef.current = true;
      AsyncStorage.setItem(FIRST_RUN_SPLASH_KEY, '1').catch(() => {});
      setMode('dictionary');
      setAutoListen(true);
      setFirstRunState({ ready: true, showSplash: false });
    }
  }, []);

  useEffect(() => {
    let cancelled = false;

    async function boot() {
      const [seenSplash, initialUrl] = await Promise.all([
        AsyncStorage.getItem(FIRST_RUN_SPLASH_KEY).catch(() => '1'),
        Linking.getInitialURL().catch(() => null),
      ]);
      if (cancelled) return;

      const decision = getFirstRunSplashDecision({
        seenSplash,
        initialUrl,
        runtimeListenHandled: runtimeListenHandledRef.current,
      });
      if (decision.isListenLaunch) {
        handleDeepLink({ url: initialUrl });
      }

      setFirstRunState({ ready: true, showSplash: decision.shouldShowSplash });
    }

    boot();

    // Handle URLs while app is running
    const sub = Linking.addEventListener('url', handleDeepLink);
    return () => {
      cancelled = true;
      sub.remove();
    };
  }, [handleDeepLink]);

  const dismissFirstRunSplash = useCallback(() => {
    AsyncStorage.setItem(FIRST_RUN_SPLASH_KEY, '1').catch(() => {});
    setFirstRunState({ ready: true, showSplash: false });
  }, []);

  // Fetch badge count when Review tab is first activated, then poll every 60s
  useEffect(() => {
    if (mode !== 'review') return;
    const fetchStats = () =>
      getSrsStats().then(s => setDueCount(s.due_now)).catch(() => {});
    fetchStats();
    const id = setInterval(fetchStats, 60000);
    return () => clearInterval(id);
  }, [mode]);

  function handleSelectLesson(lesson) {
    if (lesson.isNew) {
      lessons.handleMarkSeen(lesson.id);
    }
    setSelectedLesson(lesson);
    setLessonView('player');
    trackLessonPlaybackStarted(lesson.id);
  }

  const settingsGear = <AppSettingsGear />;
  const isTimer = mode === 'timer';
  const bgColor = isTimer ? colors.timer.background : colors.background;

  if (!firstRunState.ready) {
    return <SafeAreaView style={[styles.container, { backgroundColor: colors.background }]} />;
  }

  if (firstRunState.showSplash) {
    return <FirstRunSplash onDone={dismissFirstRunSplash} />;
  }

  function withPasscodeGate(content) {
    return <ServerPasscodeGate>{content}</ServerPasscodeGate>;
  }

  if (lessonView === 'player' && selectedLesson) {
    return withPasscodeGate(
      <LessonPlayer
        lesson={selectedLesson}
        headerRight={settingsGear}
        onBack={() => {
          setSelectedLesson(null);
          setLessonView('list');
          lessons.refresh();
        }}
      />
    );
  }

  if (lessonView === 'new') {
    return withPasscodeGate(
      <NewLessonScreen
        headerRight={settingsGear}
        onBack={() => setLessonView('list')}
        onComplete={(lessonId) => {
          lessons.refresh();
          setLessonView('list');
        }}
        activeJob={generator.activeJob}
        generatorError={generator.error}
        onStartGeneration={generator.startGeneration}
        onClearJob={generator.clearJob}
      />
    );
  }

  return withPasscodeGate(
    <SafeAreaView style={[styles.container, { backgroundColor: bgColor }]}>
      <StatusBar style={isTimer ? 'light' : 'auto'} />
      <View style={styles.modeHeader}>
        <ModeToggle
          mode={mode}
          onModeChange={setMode}
          badgeCounts={{ review: dueCount }}
          style={styles.modeToggle}
        />
        {settingsGear}
      </View>

      <View style={mode === 'timer' ? styles.visible : styles.hidden}>
        <TimerApp />
      </View>
      {mode === 'lessons' && (
        <LessonList
          activeLessons={lessons.activeLessons}
          archivedLessons={lessons.archivedLessons}
          downloadedIds={lessons.downloadedIds}
          onSelect={handleSelectLesson}
          onArchive={lessons.handleArchive}
          onUnarchive={lessons.handleUnarchive}
          onDelete={lessons.handleDelete}
          onDownload={lessons.handleDownload}
          onNewLesson={() => setLessonView('new')}
          isLoading={lessons.isLoading}
          isGenerating={generator.isGenerating}
          activeGenerationJob={generator.activeJob}
          generationError={generator.error}
        />
      )}
      {mode === 'dictionary' && (
        <DictionaryScreen
          autoListen={autoListen}
          onAutoListenConsumed={() => setAutoListen(false)}
        />
      )}
      <View style={mode === 'review' ? styles.visible : styles.hidden}>
        <ReviewTabRouter />
      </View>
    </SafeAreaView>
  );
}

export default function App() {
  return (
    <SafeAreaProvider>
      <ReviewSettingsProvider>
        <AppContent />
        <ReviewSettingsHost />
      </ReviewSettingsProvider>
    </SafeAreaProvider>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
  },
  modeHeader: {
    alignItems: 'center',
    flexDirection: 'row',
    gap: spacing[3],
    paddingRight: spacing[5],
  },
  modeToggle: {
    flex: 1,
    marginRight: 0,
  },
  visible: {
    flex: 1,
  },
  hidden: {
    display: 'none',
  },
});
