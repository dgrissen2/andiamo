import React, { useState, useEffect, useMemo, useCallback, useRef } from 'react';
import {
    View,
    Text,
    TouchableOpacity,
    ScrollView,
    TextInput,
    AppState,
    Keyboard,
    KeyboardAvoidingView,
    Platform,
    InputAccessoryView,
    ActivityIndicator,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { useAudioPlayer, useAudioPlayerStatus, setAudioModeAsync } from 'expo-audio';
import { ArrowLeft, Languages, Lightbulb, Pause, Play, RotateCcw, RotateCw } from 'lucide-react-native';
import { parseSRT, getCurrentSubtitle, validateLessonPlaybackContract } from '../utils/srtParser';
import {
    PLAYBACK_CLOCK_POLL_MS,
    optimisticSeekPositionMs,
    resolvePlaybackPositionMs,
    shouldResyncTransition,
} from '../utils/playbackClock';
import { parseExercises, checkAnswer } from '../utils/exerciseParser';
import { warmLessonQuiz, getLessonQuiz } from '../services/lessonQuizService';
import { useReviewSettings } from '../contexts/ReviewSettingsContext';
import { getReorderTokens, insertTokenAtSelection } from '../utils/reorderInput';
import { getAudioAsset } from '../audioAssets';
import { getCachedAudioUri } from '../services/lessonStorage';
import { logError, trackExerciseViewed } from '../services/analytics';
import TappableText from './TappableText';
import TranslationPopup from './TranslationPopup';
import { Button, Card, Chip, IconButton, SegmentedControl } from './ui';
import { styles } from './lessonPlayer/lessonPlayerStyles';
import {
    LESSON_AUDIO_MODE,
    RESTART_SEEK_TIMEOUT_MS,
    formatTime,
    hasPlaybackEnded,
    withTimeout,
} from './lessonPlayer/playbackHelpers';
import { colors } from '../theme/tokens';

const LESSON_EXERCISE_INPUT_ACCESSORY_ID = 'lesson-exercise-answer-input';

export default function LessonPlayer({ lesson, onBack }) {
    const [playbackRate, setPlaybackRate] = useState(1.0);
    const [currentView, setCurrentView] = useState('audio');
    const [progressBarWidth, setProgressBarWidth] = useState(0);
    const [playbackPositionMs, setPlaybackPositionMs] = useState(0);
    const playbackPositionRef = useRef(0);
    const statusCurrentTimeRef = useRef(null);
    const transitionStartedAtRef = useRef(null);
    const transitionResyncTimeoutRef = useRef(null);
    const lockScreenActiveRef = useRef(false);
    const playbackToggleInFlightRef = useRef(false);
    const [runtimeSyncError, setRuntimeSyncError] = useState(null);
    const [remoteAudioState, setRemoteAudioState] = useState({
        loading: false,
        uri: null,
        error: null,
    });

    // Parse lesson data
    const subtitleState = useMemo(() => {
        try {
            const parsed = parseSRT(lesson.captions);
            const metadata = validateLessonPlaybackContract(lesson, parsed);
            return { subtitles: parsed, metadata, error: null };
        } catch (error) {
            return { subtitles: [], metadata: null, error };
        }
    }, [
        lesson.audioDurationMs,
        lesson.audioSha256,
        lesson.captionCueCount,
        lesson.captionSchemaVersion,
        lesson.captions,
        lesson.captionsSha256,
        lesson.lastCaptionEndMs,
    ]);
    // The quiz is generated lazily on the server (transcript-anchored, in the
    // learner's selected tenses) and rendered through the unchanged parseExercises.
    const { refs: reviewRefs } = useReviewSettings();
    const [quiz, setQuiz] = useState({ status: 'idle', exercises: '', answers: '', error: null });
    const warmedRef = useRef(false);
    const quizReqRef = useRef(0);

    const loadQuiz = useCallback(() => {
        if (!lesson.id) return;
        const reqId = quizReqRef.current + 1;
        quizReqRef.current = reqId;
        setQuiz({ status: 'loading', exercises: '', answers: '', error: null });
        getLessonQuiz(lesson.id, reviewRefs.tensesRef.current)
            .then(({ exercises: ex, answers: an }) => {
                if (quizReqRef.current === reqId) {
                    setQuiz({ status: 'ready', exercises: ex, answers: an, error: null });
                }
            })
            .catch((err) => {
                if (quizReqRef.current === reqId) {
                    setQuiz({
                        status: 'error',
                        exercises: '',
                        answers: '',
                        error: err?.message || 'Could not load the quiz.',
                    });
                }
            });
    }, [lesson.id, reviewRefs]);

    const exercises = useMemo(
        () => (quiz.status === 'ready' ? parseExercises(quiz.exercises, quiz.answers) : []),
        [quiz.status, quiz.exercises, quiz.answers]
    );
    const [userAnswers, setUserAnswers] = useState({});
    const [showResults, setShowResults] = useState(false);
    const [visibleHints, setVisibleHints] = useState({});
    const answerInputRefs = useRef({});
    const answerSelectionRef = useRef({});

    // Word translation state
    const [selectedIndices, setSelectedIndices] = useState([]);
    const [selectedSource, setSelectedSource] = useState(null); // 'subtitle' | 'exercise-{ei}-{qi}'
    const [translationText, setTranslationText] = useState(null);
    const [showTranslation, setShowTranslation] = useState(false);

    useEffect(() => {
        playbackPositionRef.current = playbackPositionMs;
    }, [playbackPositionMs]);

    useEffect(() => {
        setVisibleHints({});
    }, [quiz.exercises]);

    useEffect(() => {
        setPlaybackPositionMs(0);
        playbackPositionRef.current = 0;
        transitionStartedAtRef.current = null;
        setPlaybackRate(1.0);
        setRuntimeSyncError(null);
    }, [lesson.id]);

    useEffect(() => {
        if (subtitleState.error) {
            logError(subtitleState.error, { context: 'lesson_caption_sync', lessonId: lesson.id });
        }
    }, [lesson.id, subtitleState.error]);

    useEffect(() => {
        if (lesson.source !== 'remote') {
            setRemoteAudioState({ loading: false, uri: null, error: null });
            return undefined;
        }

        let cancelled = false;
        setRemoteAudioState({ loading: true, uri: null, error: null });
        getCachedAudioUri(lesson)
            .then((uri) => {
                if (cancelled) return;
                if (!uri) {
                    setRemoteAudioState({
                        loading: false,
                        uri: null,
                        error: 'Downloaded audio is missing or out of date.',
                    });
                    return;
                }
                setRemoteAudioState({ loading: false, uri, error: null });
            })
            .catch((error) => {
                if (cancelled) return;
                logError(error, { context: 'remote_audio_cache', lessonId: lesson.id });
                setRemoteAudioState({
                    loading: false,
                    uri: null,
                    error: 'Downloaded audio could not be validated.',
                });
            });

        return () => {
            cancelled = true;
        };
    }, [
        lesson.id,
        lesson.source,
        lesson.audioSha256,
        lesson.captionsSha256,
        lesson.audioDurationMs,
        lesson.lastCaptionEndMs,
        lesson.captionCueCount,
        lesson.captionSchemaVersion,
    ]);

    const syncFailure = subtitleState.error
        ? (subtitleState.error.message || 'Caption sync validation failed.')
        : remoteAudioState.error || runtimeSyncError;

    // Determine audio source only after the lesson contract is valid.
    const audioSource = useMemo(() => {
        if (syncFailure) return null;
        if (lesson.source === 'remote') {
            return remoteAudioState.uri ? { uri: remoteAudioState.uri } : null;
        }
        return getAudioAsset(lesson.id) || null;
    }, [lesson.id, lesson.source, remoteAudioState.uri, syncFailure]);

    const player = useAudioPlayer(audioSource, { updateInterval: 100 });
    const status = useAudioPlayerStatus(player);

    useEffect(() => {
        statusCurrentTimeRef.current = status.currentTime;
    }, [status.currentTime]);

    const configureLessonAudioMode = useCallback(async () => {
        try {
            await setAudioModeAsync(LESSON_AUDIO_MODE);
        } catch (error) {
            logError(error, { context: 'audio_mode' });
        }
    }, []);

    const activateLockScreenControls = useCallback(() => {
        if (
            !player
            || syncFailure
            || !audioSource
            || lockScreenActiveRef.current
            || typeof player.setActiveForLockScreen !== 'function'
        ) {
            return;
        }

        try {
            player.setActiveForLockScreen(true, {
                title: lesson.title || 'Italian lesson',
                artist: 'Andiamo',
                albumTitle: 'Italian Lessons',
            });
            lockScreenActiveRef.current = true;
        } catch (error) {
            logError(error, { context: 'lockscreen_activate', lessonId: lesson.id });
        }
    }, [audioSource, lesson.title, player, syncFailure]);

    // Configure audio mode for silent switch and lock/background playback.
    useEffect(() => {
        configureLessonAudioMode();
    }, [configureLessonAudioMode]);

    useEffect(() => {
        if (
            !player
            || syncFailure
            || !audioSource
            || typeof player.setActiveForLockScreen !== 'function'
        ) {
            return undefined;
        }

        activateLockScreenControls();

        return () => {
            // expo-audio dispatches setActiveForLockScreen on a native queue; calling it
            // while the player is being released on unmount (e.g. the back arrow) can throw
            // an uncaught ObjC exception that terminates the app
            // (Native audio module: performVoidMethodInvocation -> JSError). Only deactivate when we
            // actually activated, and never let a teardown error crash the app.
            if (lockScreenActiveRef.current) {
                try {
                    player.setActiveForLockScreen(false);
                } catch (error) {
                    logError(error, { context: 'lockscreen_deactivate', lessonId: lesson.id });
                }
                lockScreenActiveRef.current = false;
            }
        };
    }, [activateLockScreenControls, audioSource, player, syncFailure]);

    const manifestDurationSec = subtitleState.metadata?.audioDurationMs
        ? subtitleState.metadata.audioDurationMs / 1000
        : 0;
    const durationSec = status.duration || manifestDurationSec;
    const isPlaying = status.playing;

    // Reset the lazy quiz when the lesson changes.
    useEffect(() => {
        quizReqRef.current += 1;
        warmedRef.current = false;
        setQuiz({ status: 'idle', exercises: '', answers: '', error: null });
    }, [lesson.id]);

    // First audio play warms quiz generation in the background.
    useEffect(() => {
        if (isPlaying && !warmedRef.current && lesson.id) {
            warmedRef.current = true;
            warmLessonQuiz(lesson.id, reviewRefs.tensesRef.current);
        }
    }, [isPlaying, lesson.id, reviewRefs]);

    // Opening the Quiz tab fetches the quiz (and awaits generation if needed).
    useEffect(() => {
        if (currentView === 'exercises' && quiz.status === 'idle') {
            loadQuiz();
        }
    }, [currentView, quiz.status, loadQuiz]);
    const isLoaded = status.isLoaded;
    const subtitles = subtitleState.subtitles;

    useEffect(() => {
        if (!isLoaded || !status.duration || !subtitleState.metadata) {
            return;
        }

        const loadedDurationMs = Math.round(status.duration * 1000);
        const expectedDurationMs = subtitleState.metadata.audioDurationMs;
        if (Math.abs(loadedDurationMs - expectedDurationMs) > 500) {
            setRuntimeSyncError('Loaded audio duration does not match lesson metadata.');
        } else {
            setRuntimeSyncError(null);
        }
    }, [isLoaded, status.duration, subtitleState.metadata]);

    const syncPlaybackClock = useCallback(() => {
        const nextPositionMs = resolvePlaybackPositionMs({
            playerSeconds: player?.currentTime,
            statusSeconds: statusCurrentTimeRef.current,
            fallbackMs: playbackPositionRef.current,
            durationSec,
            transitionStartedAtMs: transitionStartedAtRef.current,
        });
        setPlaybackPositionMs((previous) => (
            Math.abs(previous - nextPositionMs) >= 20 ? nextPositionMs : previous
        ));
        playbackPositionRef.current = nextPositionMs;
        return nextPositionMs;
    }, [durationSec, player]);

    const scheduleTransitionResync = useCallback(() => {
        if (transitionResyncTimeoutRef.current) {
            clearTimeout(transitionResyncTimeoutRef.current);
        }
        transitionResyncTimeoutRef.current = setTimeout(() => {
            transitionResyncTimeoutRef.current = null;
            if (shouldResyncTransition(transitionStartedAtRef.current)) {
                syncPlaybackClock();
            }
        }, PLAYBACK_CLOCK_POLL_MS);
    }, [syncPlaybackClock]);

    useEffect(() => () => {
        if (transitionResyncTimeoutRef.current) {
            clearTimeout(transitionResyncTimeoutRef.current);
            transitionResyncTimeoutRef.current = null;
        }
    }, []);

    useEffect(() => {
        if (!isPlaying || !player || syncFailure) return;
        const interval = setInterval(syncPlaybackClock, PLAYBACK_CLOCK_POLL_MS);
        return () => clearInterval(interval);
    }, [isPlaying, player, syncFailure, syncPlaybackClock]);

    useEffect(() => {
        if (!player || syncFailure) return;
        syncPlaybackClock();
    }, [isLoaded, isPlaying, player, syncFailure, syncPlaybackClock]);

    useEffect(() => {
        const subscription = AppState.addEventListener('change', (nextState) => {
            if (nextState === 'active') {
                syncPlaybackClock();
            }
        });
        return () => subscription.remove();
    }, [syncPlaybackClock]);

    const positionMs = playbackPositionMs;

    async function togglePlayPause() {
        if (!player || syncFailure) return;
        if (playbackToggleInFlightRef.current) return;

        playbackToggleInFlightRef.current = true;
        try {
            if (isPlaying) {
                player.pause();
                return;
            }

            await configureLessonAudioMode();
            activateLockScreenControls();
            let restarted = false;
            if (hasPlaybackEnded({
                status,
                positionMs: playbackPositionRef.current,
                durationSec,
                playerCurrentTime: player.currentTime,
            })) {
                transitionStartedAtRef.current = Date.now();
                const restartSeek = player.seekTo(0);
                setPlaybackPositionMs(0);
                playbackPositionRef.current = 0;
                restarted = true;
                await withTimeout(
                    restartSeek,
                    RESTART_SEEK_TIMEOUT_MS,
                    'Timed out restarting lesson audio.'
                );
            }
            player.play();
            if (restarted) {
                scheduleTransitionResync();
            }
        } catch (error) {
            logError(error, { context: 'playback_toggle', lessonId: lesson.id });
            syncPlaybackClock();
        } finally {
            playbackToggleInFlightRef.current = false;
        }
    }

    function changeSpeed(rate) {
        if (!player || syncFailure) return;
        try {
            transitionStartedAtRef.current = Date.now();
            player.setPlaybackRate(rate, 'high');
            setPlaybackRate(rate);
            scheduleTransitionResync();
        } catch (error) {
            logError(error, { context: 'playback_rate', lessonId: lesson.id, rate });
            syncPlaybackClock();
        }
    }

    function seekTo(seconds) {
        if (!player || syncFailure) return;
        try {
            const nextPositionMs = optimisticSeekPositionMs(seconds, durationSec);
            transitionStartedAtRef.current = Date.now();
            player.seekTo(nextPositionMs / 1000);
            setPlaybackPositionMs(nextPositionMs);
            playbackPositionRef.current = nextPositionMs;
            scheduleTransitionResync();
        } catch (error) {
            logError(error, { context: 'playback_seek', lessonId: lesson.id, seconds });
            syncPlaybackClock();
        }
    }

    function handleProgressBarPress(event) {
        if (!durationSec || !progressBarWidth) return;
        const touchX = event.nativeEvent.locationX;
        const percent = Math.max(0, Math.min(1, touchX / progressBarWidth));
        seekTo(durationSec * percent);
    }

    function handleAnswerChange(exerciseIndex, questionIndex, answer) {
        const key = `${exerciseIndex}-${questionIndex}`;
        setUserAnswers((current) => ({ ...current, [key]: answer }));
    }

    function handleAnswerSelection(answerKey, selection) {
        answerSelectionRef.current[answerKey] = selection;
    }

    function toggleHint(hintKey) {
        setVisibleHints((current) => ({ ...current, [hintKey]: !current[hintKey] }));
    }

    function handleReorderChipTap(exerciseIndex, questionIndex, token) {
        if (showResults) return;
        const key = `${exerciseIndex}-${questionIndex}`;
        setUserAnswers((current) => {
            const result = insertTokenAtSelection(
                current[key],
                answerSelectionRef.current[key],
                token
            );
            answerSelectionRef.current[key] = result.selection;
            return { ...current, [key]: result.answer };
        });
        answerInputRefs.current[key]?.focus();
    }

    function submitExercises() {
        Keyboard.dismiss();
        setShowResults(true);
    }

    function resetExercises() {
        Keyboard.dismiss();
        setUserAnswers({});
        setShowResults(false);
    }

    function handleViewChange(view) {
        setCurrentView(view);
        // SegmentedControl calls this on every press, including the active tab,
        // preserving the previous Exercises-tab analytics fire rate.
        if (view === 'exercises') {
            trackExerciseViewed(lesson.id);
        }
    }

    const handleWordPress = useCallback((source, text) => (wordIndex) => {
        if (source !== selectedSource) {
            setSelectedIndices([wordIndex]);
            setSelectedSource(source);
            return;
        }
        if (selectedIndices.length === 0) {
            setSelectedIndices([wordIndex]);
            return;
        }
        const min = Math.min(...selectedIndices);
        const max = Math.max(...selectedIndices);
        if (wordIndex === min - 1 || wordIndex === max + 1) {
            const newMin = Math.min(min, wordIndex);
            const newMax = Math.max(max, wordIndex);
            const range = [];
            for (let i = newMin; i <= newMax; i++) range.push(i);
            setSelectedIndices(range);
        } else {
            setSelectedIndices([wordIndex]);
        }
    }, [selectedIndices, selectedSource]);

    function getSelectedText(text) {
        const words = text.split(/\s+/);
        return selectedIndices.sort((a, b) => a - b).map((i) => words[i]).filter(Boolean).join(' ');
    }

    function handleTranslateSelected(sourceText) {
        const selected = getSelectedText(sourceText);
        if (!selected) return;
        // Strip punctuation from edges for cleaner lookup
        const cleaned = selected.replace(/^[^\w\u00C0-\u024F]+|[^\w\u00C0-\u024F]+$/g, '');
        setTranslationText(cleaned || selected);
        setShowTranslation(true);
        setSelectedIndices([]);
        setSelectedSource(null);
    }

    const currentSubtitle = getCurrentSubtitle(subtitles, positionMs);
    const positionSec = positionMs / 1000;
    const audioControlsDisabled = Boolean(syncFailure) || !audioSource;

    return (
        <SafeAreaView style={styles.container}>
            {/* Header */}
            <View style={styles.header}>
                <IconButton
                    accessibilityLabel="Back to lessons"
                    icon={ArrowLeft}
                    onPress={onBack}
                    size="sm"
                    variant="soft"
                />
                <Text style={styles.title} numberOfLines={1}>{lesson.title}</Text>
            </View>

            {/* View Tabs */}
            <SegmentedControl
                accessibilityLabel="Lesson player view"
                value={currentView}
                onChange={handleViewChange}
                options={[
                    { value: 'audio', label: 'Audio' },
                    { value: 'exercises', label: 'Exercises' },
                ]}
                style={styles.tabs}
            />

            {/* Content */}
            {currentView === 'audio' ? (
                <View style={styles.audioView}>
                    {/* Subtitle Display */}
                    <Card style={styles.subtitleContainer}>
                        {syncFailure ? (
                            <Text style={styles.subtitleError}>
                                Playback unavailable: audio and captions failed sync validation.
                            </Text>
                        ) : remoteAudioState.loading || !audioSource ? (
                            <Text style={styles.subtitle}>Loading audio...</Text>
                        ) : !isLoaded ? (
                            <Text style={styles.subtitle}>Loading audio...</Text>
                        ) : currentSubtitle ? (
                            <TappableText
                                text={currentSubtitle.text}
                                style={styles.subtitle}
                                selectedIndices={selectedSource === 'subtitle' ? selectedIndices : []}
                                onWordPress={handleWordPress('subtitle', currentSubtitle.text)}
                            />
                        ) : (
                            <Text style={styles.subtitle}>
                                {isPlaying ? '' : 'Press play to start...'}
                            </Text>
                        )}
                        {selectedSource === 'subtitle' && selectedIndices.length > 0 && currentSubtitle && (
                            <Button
                                title="Translate"
                                iconLeft={Languages}
                                onPress={() => handleTranslateSelected(currentSubtitle.text)}
                                size="sm"
                                style={styles.translateFloating}
                                variant="secondary"
                            />
                        )}
                    </Card>

                    {/* Progress Bar */}
                    <View style={styles.progressContainer}>
                        <Text style={styles.timeText}>{formatTime(positionSec)}</Text>
                        <TouchableOpacity
                            style={[
                                styles.progressBar,
                                (syncFailure || !audioSource) && styles.disabledControl,
                            ]}
                            onLayout={(e) => setProgressBarWidth(e.nativeEvent.layout.width)}
                            onPress={handleProgressBarPress}
                            disabled={Boolean(syncFailure) || !audioSource}
                            activeOpacity={0.8}
                        >
                            <View style={[styles.progressFill, { width: durationSec ? `${(positionSec / durationSec) * 100}%` : '0%' }]} />
                            <View style={[styles.progressHandle, { left: durationSec ? `${(positionSec / durationSec) * 100}%` : '0%' }]} />
                        </TouchableOpacity>
                        <Text style={styles.timeText}>{formatTime(durationSec)}</Text>
                    </View>

                    {/* Playback Controls */}
                    <View style={styles.controls}>
                        <IconButton
                            accessibilityLabel="Back 10 seconds"
                            icon={RotateCcw}
                            onPress={() => seekTo(Math.max(0, positionSec - 10))}
                            disabled={audioControlsDisabled}
                            style={styles.controlButton}
                            variant="soft"
                        />
                        <IconButton
                            accessibilityLabel={isPlaying ? 'Pause lesson audio' : 'Play lesson audio'}
                            icon={isPlaying ? Pause : Play}
                            onPress={togglePlayPause}
                            disabled={audioControlsDisabled}
                            size="lg"
                            style={styles.playControlButton}
                            variant="solid"
                        />
                        <IconButton
                            accessibilityLabel="Forward 10 seconds"
                            icon={RotateCw}
                            onPress={() => seekTo(Math.min(durationSec, positionSec + 10))}
                            disabled={audioControlsDisabled}
                            style={styles.controlButton}
                            variant="soft"
                        />
                    </View>

                    {/* Speed Controls */}
                    <View style={styles.speedControls}>
                        <Text style={styles.speedLabel}>Speed:</Text>
                        {[0.5, 0.75, 1.0, 1.25, 1.5].map(rate => (
                            <Chip
                                key={rate}
                                label={`${rate}x`}
                                onPress={audioControlsDisabled ? undefined : () => changeSpeed(rate)}
                                selected={playbackRate === rate}
                                style={[
                                    styles.speedChip,
                                    audioControlsDisabled && styles.disabledControl,
                                ]}
                                variant="neutral"
                            />
                        ))}
                    </View>
                </View>
            ) : (
                <KeyboardAvoidingView
                    style={styles.exercisesKeyboardAvoider}
                    behavior={Platform.OS === 'ios' ? 'padding' : undefined}
                >
                <ScrollView
                    style={styles.exercisesView}
                    contentContainerStyle={styles.exercisesContent}
                    keyboardShouldPersistTaps="handled"
                >
                    {quiz.status === 'loading' && (
                        <Card style={styles.exercise}>
                            <ActivityIndicator color={colors.accent} />
                            <Text style={styles.exerciseTitle}>Generating your quiz…</Text>
                        </Card>
                    )}
                    {quiz.status === 'error' && (
                        <Card style={styles.exercise}>
                            <Text style={styles.exerciseTitle}>Couldn't load the quiz</Text>
                            <Text style={styles.quizErrorText}>{quiz.error}</Text>
                            <Button title="Retry" onPress={loadQuiz} />
                        </Card>
                    )}
                    {exercises.map((exercise, exIndex) => (
                        <Card key={exIndex} style={styles.exercise}>
                            <Text style={styles.exerciseTitle}>{exercise.title}</Text>

                            {exercise.questions.map((question, qIndex) => {
                                const answerKey = `${exIndex}-${qIndex}`;
                                const userAnswer = userAnswers[answerKey] || '';
                                const isCorrect = showResults && checkAnswer(question, userAnswer);
                                const isWrong = showResults && userAnswer && !isCorrect;

                                const exSrc = `exercise-${exIndex}-${qIndex}`;
                                const isReorder = question.type === 'reorder';
                                const questionFullText = isReorder
                                    ? `${question.number}. Tap the words in order:`
                                    : `${question.number}. ${question.text}`;
                                const reorderTokens = isReorder ? getReorderTokens(question.text) : [];
                                const hintKey = `${exIndex}-${qIndex}`;
                                const hintVisible = Boolean(visibleHints[hintKey]);

                                return (
                                    <View key={qIndex} style={styles.question}>
                                        <TappableText
                                            text={questionFullText}
                                            style={styles.questionText}
                                            selectedIndices={selectedSource === exSrc ? selectedIndices : []}
                                            onWordPress={handleWordPress(exSrc, questionFullText)}
                                        />
                                        {selectedSource === exSrc && selectedIndices.length > 0 && (
                                            <Button
                                                title="Translate"
                                                iconLeft={Languages}
                                                onPress={() => handleTranslateSelected(questionFullText)}
                                                size="sm"
                                                style={styles.translateFloating}
                                                variant="secondary"
                                            />
                                        )}
                                        {question.hint ? (
                                            <View style={styles.hintBlock}>
                                                <Button
                                                    title={hintVisible ? 'Hide hint' : 'Hint'}
                                                    iconLeft={Lightbulb}
                                                    size="sm"
                                                    variant="ghost"
                                                    onPress={() => toggleHint(hintKey)}
                                                    accessibilityLabel={
                                                        hintVisible
                                                            ? `Hide hint for exercise ${exIndex + 1} question ${question.number}`
                                                            : `Show hint for exercise ${exIndex + 1} question ${question.number}`
                                                    }
                                                    accessibilityState={{ expanded: hintVisible }}
                                                    style={styles.hintToggle}
                                                />
                                                {hintVisible ? (
                                                    <Text style={styles.questionHint}>{question.hint}</Text>
                                                ) : null}
                                            </View>
                                        ) : null}

                                        {question.type === 'multiple-choice' && question.options.length > 0 ? (
                                            <View style={styles.options}>
                                                {question.options.map((option, oIndex) => {
                                                    const optionLetter = option.charAt(0);
                                                    const isSelected = userAnswer.toUpperCase() === optionLetter;

                                                    return (
                                                        <TouchableOpacity
                                                            key={oIndex}
                                                            style={[
                                                                styles.option,
                                                                isSelected && styles.selectedOption,
                                                                showResults && isSelected && isCorrect && styles.correctOption,
                                                                showResults && isSelected && isWrong && styles.wrongOption,
                                                            ]}
                                                            onPress={() => !showResults && handleAnswerChange(exIndex, qIndex, optionLetter)}
                                                            disabled={showResults}
                                                        >
                                                            <Text style={styles.optionText}>{option}</Text>
                                                        </TouchableOpacity>
                                                    );
                                                })}
                                            </View>
                                        ) : isReorder ? (
                                            <>
                                                {reorderTokens.length > 0 ? (
                                                    <View style={styles.reorderChipRow}>
                                                        {reorderTokens.map((token, tokenIndex) => (
                                                            <TouchableOpacity
                                                                key={`${token}-${tokenIndex}`}
                                                                accessibilityRole="button"
                                                                accessibilityLabel={`Add ${token} to answer`}
                                                                style={[
                                                                    styles.reorderChip,
                                                                    showResults && styles.reorderChipDisabled,
                                                                ]}
                                                                onPress={() => handleReorderChipTap(exIndex, qIndex, token)}
                                                                disabled={showResults}
                                                            >
                                                                <Text style={styles.reorderChipText}>{token}</Text>
                                                            </TouchableOpacity>
                                                        ))}
                                                    </View>
                                                ) : (
                                                    <Text style={styles.reorderFallbackText}>
                                                        Use the answer box below.
                                                    </Text>
                                                )}
                                                <TextInput
                                                    ref={(input) => {
                                                        answerInputRefs.current[answerKey] = input;
                                                    }}
                                                    style={[
                                                        styles.textInput,
                                                        styles.reorderInput,
                                                        showResults && isCorrect && styles.correctInput,
                                                        showResults && isWrong && styles.wrongInput,
                                                    ]}
                                                    value={userAnswer}
                                                    onChangeText={(text) => handleAnswerChange(exIndex, qIndex, text)}
                                                    onSelectionChange={(event) => {
                                                        handleAnswerSelection(answerKey, event.nativeEvent.selection);
                                                    }}
                                                    placeholder="Build the sentence..."
                                                    editable={!showResults}
                                                    returnKeyType="done"
                                                    blurOnSubmit
                                                    onSubmitEditing={() => Keyboard.dismiss()}
                                                    inputAccessoryViewID={
                                                        Platform.OS === 'ios'
                                                            ? LESSON_EXERCISE_INPUT_ACCESSORY_ID
                                                            : undefined
                                                    }
                                                />
                                            </>
                                        ) : (
                                            <TextInput
                                                ref={(input) => {
                                                    answerInputRefs.current[answerKey] = input;
                                                }}
                                                style={[
                                                    styles.textInput,
                                                    showResults && isCorrect && styles.correctInput,
                                                    showResults && isWrong && styles.wrongInput,
                                                ]}
                                                value={userAnswer}
                                                onChangeText={(text) => handleAnswerChange(exIndex, qIndex, text)}
                                                onSelectionChange={(event) => {
                                                    handleAnswerSelection(answerKey, event.nativeEvent.selection);
                                                }}
                                                placeholder="Your answer..."
                                                placeholderTextColor={colors.textSubtle}
                                                editable={!showResults}
                                                returnKeyType="done"
                                                blurOnSubmit
                                                onSubmitEditing={() => Keyboard.dismiss()}
                                                inputAccessoryViewID={
                                                    Platform.OS === 'ios'
                                                        ? LESSON_EXERCISE_INPUT_ACCESSORY_ID
                                                        : undefined
                                                }
                                            />
                                        )}

                                        {showResults && (
                                            <View style={styles.feedback}>
                                                <Text style={isCorrect ? styles.correctText : styles.wrongText}>
                                                    {isCorrect ? 'Correct' : `Incorrect. Correct answer: ${question.answer}`}
                                                </Text>
                                            </View>
                                        )}
                                    </View>
                                );
                            })}
                        </Card>
                    ))}

                    <View style={styles.exerciseButtons}>
                        {!showResults ? (
                            <Button title="Check Answers" fullWidth onPress={submitExercises} />
                        ) : (
                            <Button title="Try Again" fullWidth onPress={resetExercises} variant="secondary" />
                        )}
                    </View>
                </ScrollView>
                </KeyboardAvoidingView>
            )}

            <TranslationPopup
                word={translationText}
                visible={showTranslation}
                onClose={() => setShowTranslation(false)}
            />
            {Platform.OS === 'ios' && currentView === 'exercises' && !showResults && (
                <InputAccessoryView nativeID={LESSON_EXERCISE_INPUT_ACCESSORY_ID}>
                    <View style={styles.accessory}>
                        <TouchableOpacity
                            onPress={() => Keyboard.dismiss()}
                            style={styles.accessoryButton}
                        >
                            <Text style={styles.accessoryText}>Done</Text>
                        </TouchableOpacity>
                    </View>
                </InputAccessoryView>
            )}
        </SafeAreaView>
    );
}

