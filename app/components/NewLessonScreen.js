import React, { useState, useEffect } from 'react';
import {
  View,
  Text,
  TextInput,
  ScrollView,
  TouchableOpacity,
  StyleSheet,
  ActivityIndicator,
  Alert,
  InputAccessoryView,
  Keyboard,
  KeyboardAvoidingView,
  Platform,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import {
  ArrowLeft,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Keyboard as KeyboardIcon,
  KeyRound,
  Upload,
  XCircle,
} from 'lucide-react-native';
import {
  VOICES,
  DEFAULT_LEVEL_INSTRUCTIONS,
  fetchPlidaScenarioCategories,
  requestAudioImport,
  requestLessonGeneration,
  setServerPasscode,
} from '../services/lessonGenerator';
import {
  getStoredServerPasscode,
  saveServerPasscode as saveStoredServerPasscode,
} from '../services/serverApi';
import { SERVER_PASSCODE } from '../config/server';
import { logError, trackLessonGenerationRequested } from '../services/analytics';
import { useReviewSettings } from '../contexts/ReviewSettingsContext';
import { Button, Card, IconButton } from './ui';
import {
  IMPORT_SOURCE_MODES,
  IMPORT_SPEAKER_COUNTS,
  safeImportErrorMessage,
  useAudioImportWorkflow,
} from './newLesson/importAudioWorkflow';
import { colors, radii, spacing, typography } from '../theme/tokens';

const LESSON_GENERATION_ERROR = 'Lesson generation failed. Please try again.';
const NEW_LESSON_INPUT_ACCESSORY_ID = 'new-lesson-input-accessory';
const SCENARIO_MODES = {
  MANUAL: 'manual',
  PLIDA: 'plida',
  IMPORT_AUDIO: 'import_audio',
};
const VOCAB_OPTIONS = [
  { label: 'None', value: 0 },
  { label: 'Last day', value: 1 },
  { label: 'Last 7 days', value: 7 },
  { label: 'Last 30 days', value: 30 },
];

const DURATION_OPTIONS = [
  { label: '1 min', value: 1 },
  { label: '2 min', value: 2 },
  { label: '3 min', value: 3 },
  { label: '5 min', value: 5 },
];
export default function NewLessonScreen({
  onBack,
  onComplete,
  activeJob,
  generatorError,
  onStartGeneration,
  onClearJob,
  headerRight = null,
}) {
  const { includeTags, tenses } = useReviewSettings();
  const [scenarioMode, setScenarioMode] = useState(SCENARIO_MODES.MANUAL);
  const [topic, setTopic] = useState('');
  const [description, setDescription] = useState('');
  const [plidaCategories, setPlidaCategories] = useState([]);
  const [selectedPlidaCategoryId, setSelectedPlidaCategoryId] = useState('');
  const [showPlidaCategories, setShowPlidaCategories] = useState(false);
  const [plidaCategoriesLoading, setPlidaCategoriesLoading] = useState(false);
  const [plidaCategoriesError, setPlidaCategoriesError] = useState('');
  const [levelInstructions, setLevelInstructions] = useState(DEFAULT_LEVEL_INSTRUCTIONS);
  const [vocabDays, setVocabDays] = useState(0);
  const [durationMinutes, setDurationMinutes] = useState(2);
  const [selectedVoices, setSelectedVoices] = useState([]);
  const [useRandomVoices, setUseRandomVoices] = useState(true);
  const [customContentMode, setCustomContentMode] = useState(null);
  const [customContent, setCustomContent] = useState('');
  const [showCustomContent, setShowCustomContent] = useState(false);
  const {
    buildAudioImportRequest,
    handlePickAudio,
    importAudio,
    importAudioUrl,
    importSourceLabel,
    importSourceMode,
    importSpeakerCount,
    importTitle,
    isImportUnavailable,
    setImportAudioUrl,
    setImportSourceLabel,
    setImportSourceMode,
    setImportSpeakerCount,
    setImportTitle,
    validateImportRequest,
  } = useAudioImportWorkflow();
  const [submitting, setSubmitting] = useState(false);
  const [serverPasscodeValue, setServerPasscodeValue] = useState('');
  const [showServerPasscodeInput, setShowServerPasscodeInput] = useState(false);
  useEffect(() => {
    loadServerPasscode();
    return () => {
    };
  }, []);

  async function loadServerPasscode() {
    const passcode = await getStoredServerPasscode() || SERVER_PASSCODE;
    if (passcode) {
      setServerPasscodeValue(passcode);
      setServerPasscode(passcode);
      await loadPlidaCategories();
    } else {
      setShowServerPasscodeInput(true);
    }
  }

  async function saveServerPasscode() {
    if (!serverPasscodeValue.trim()) return;
    const passcode = serverPasscodeValue.trim();
    await saveStoredServerPasscode(passcode);
    setServerPasscode(passcode);
    setShowServerPasscodeInput(false);
    await loadPlidaCategories();
  }

  async function loadPlidaCategories() {
    setPlidaCategoriesLoading(true);
    setPlidaCategoriesError('');
    try {
      const result = await fetchPlidaScenarioCategories();
      const categories = Array.isArray(result.categories) ? result.categories : [];
      setPlidaCategories(categories);
      if (!categories.length) {
        setPlidaCategoriesError('No PLIDA categories available.');
      }
    } catch (err) {
      logError(err, { context: 'plida_category_load' });
      setPlidaCategoriesError('PLIDA categories unavailable.');
    } finally {
      setPlidaCategoriesLoading(false);
    }
  }

  function toggleVoice(name) {
    setSelectedVoices((prev) => {
      if (prev.includes(name)) {
        return prev.filter((v) => v !== name);
      }
      if (prev.length >= 2) {
        return [prev[1], name];
      }
      return [...prev, name];
    });
  }

  async function handleGenerate() {
    const isPlidaMode = scenarioMode === SCENARIO_MODES.PLIDA;
    const isImportMode = scenarioMode === SCENARIO_MODES.IMPORT_AUDIO;
    const selectedPlidaCategory = plidaCategories.find(
      (category) => category.category_id === selectedPlidaCategoryId
    );
    if (!isPlidaMode && !isImportMode && !topic.trim()) {
      Alert.alert('Topic Required', 'Please enter a lesson topic.');
      return;
    }
    if (isPlidaMode && !selectedPlidaCategory) {
      Alert.alert('Category Required', 'Please choose a PLIDA category.');
      return;
    }
    if (isPlidaMode && (plidaCategoriesLoading || plidaCategoriesError)) {
      Alert.alert('Categories Unavailable', 'PLIDA categories are not available.');
      return;
    }
    if (isImportMode) {
      const importValidation = validateImportRequest();
      if (importValidation) {
        Alert.alert(importValidation.title, importValidation.message);
        return;
      }
    }
    if (!isImportMode && !useRandomVoices && selectedVoices.length !== 2) {
      Alert.alert('Select 2 Voices', 'Please select exactly 2 speakers or use Random.');
      return;
    }
    if (!serverPasscodeValue.trim()) {
      setShowServerPasscodeInput(true);
      Alert.alert('Server Passcode Required', 'Please enter your server passcode first.');
      return;
    }

    setSubmitting(true);
    const requestTopic = isPlidaMode ? '' : topic.trim();
    const requestDescription = isPlidaMode ? '' : description.trim();
    const displayTopic = isImportMode
      ? importTitle.trim()
      : isPlidaMode
        ? selectedPlidaCategory.label
        : topic.trim();
    try {
      const result = isImportMode
        ? await requestAudioImport(buildAudioImportRequest({
          levelInstructions,
          quizTenses: tenses || [],
        }))
        : await requestLessonGeneration({
          topic: requestTopic,
          description: requestDescription,
          levelInstructions: levelInstructions.trim(),
          vocabDays: customContentMode === 'words' ? 0 : vocabDays,
          voices: useRandomVoices ? [] : selectedVoices,
          durationMinutes,
          customContentMode,
          customContent: customContentMode ? customContent.trim() : '',
          includeTags,
          plidaScenarioCategoryId: isPlidaMode ? selectedPlidaCategoryId : null,
        });
      trackLessonGenerationRequested(displayTopic);
      await onStartGeneration(result.job_id, displayTopic, isImportMode ? 'import-audio' : 'generate');
    } catch (err) {
      logError(err, { context: 'lesson_request' });
      Alert.alert(
        isImportMode ? 'Import Failed' : 'Generation Failed',
        isImportMode ? safeImportErrorMessage(err) : LESSON_GENERATION_ERROR
      );
    } finally {
      setSubmitting(false);
    }
  }

  // Show success state
  if (activeJob && activeJob.status === 'complete') {
    return (
      <SafeAreaView style={styles.container}>
        <View style={styles.header}>
          <IconButton accessibilityLabel="Back to lessons" icon={ArrowLeft} onPress={onBack} size="sm" variant="soft" />
          <Text style={styles.headerTitle}>New Lesson</Text>
          {headerRight}
        </View>
        <View style={styles.centeredContent}>
          <CheckCircle2 color={colors.success} size={64} strokeWidth={1.8} />
          <Text style={styles.successTitle}>Lesson Created!</Text>
          <Text style={styles.successSubtitle}>{activeJob.topic}</Text>
          <Button
            title="View Lesson"
            accessibilityLabel="View Lesson"
            fullWidth
            style={styles.primaryButton}
            onPress={() => {
              onClearJob();
              onComplete(activeJob.lessonId);
            }}
          />
          <Button
            title="Back to Lessons"
            accessibilityLabel="Back to Lessons"
            fullWidth
            variant="secondary"
            style={styles.outlineButton}
            onPress={() => {
              onClearJob();
              onBack();
            }}
          />
        </View>
      </SafeAreaView>
    );
  }

  // Show error state
  if (activeJob && activeJob.status === 'error') {
    return (
      <SafeAreaView style={styles.container}>
        <View style={styles.header}>
          <IconButton accessibilityLabel="Back to lessons" icon={ArrowLeft} onPress={onBack} size="sm" variant="soft" />
          <Text style={styles.headerTitle}>New Lesson</Text>
          {headerRight}
        </View>
        <View style={styles.centeredContent}>
          <XCircle color={colors.danger} size={64} strokeWidth={1.8} />
          <Text style={styles.errorTitle}>Generation Failed</Text>
          <Text style={styles.errorMessage}>{generatorError || LESSON_GENERATION_ERROR}</Text>
          <Button
            title="Try Again"
            accessibilityLabel="Try Again"
            fullWidth
            style={styles.primaryButton}
            onPress={() => {
              onClearJob();
            }}
          />
          <Button
            title="Back to Lessons"
            accessibilityLabel="Back to Lessons"
            fullWidth
            variant="secondary"
            style={styles.outlineButton}
            onPress={() => {
              onClearJob();
              onBack();
            }}
          />
        </View>
      </SafeAreaView>
    );
  }

  // Show generating state
  if (activeJob && activeJob.status !== 'complete' && activeJob.status !== 'error') {
    return (
      <SafeAreaView style={styles.container}>
        <View style={styles.header}>
          <IconButton accessibilityLabel="Back to lessons" icon={ArrowLeft} onPress={onBack} size="sm" variant="soft" />
          <Text style={styles.headerTitle}>New Lesson</Text>
          {headerRight}
        </View>
        <View style={styles.centeredContent}>
          <ActivityIndicator size="large" color={colors.accent} />
          <Text style={styles.progressMessage}>
            {activeJob.progressMessage || 'Generating...'}
          </Text>
          <Text style={styles.progressTopic}>Topic: {activeJob.topic}</Text>
          <Text style={styles.progressHint}>
            You can leave this screen.{'\n'}We'll notify you when your lesson is ready.
          </Text>
        </View>
      </SafeAreaView>
    );
  }

  const isPlidaMode = scenarioMode === SCENARIO_MODES.PLIDA;
  const isImportMode = scenarioMode === SCENARIO_MODES.IMPORT_AUDIO;
  const selectedPlidaCategory = plidaCategories.find(
    (category) => category.category_id === selectedPlidaCategoryId
  );
  const categoryModeUnavailable = isPlidaMode && (
    plidaCategoriesLoading || Boolean(plidaCategoriesError) || plidaCategories.length === 0
  );
  const importModeUnavailable = isImportMode && isImportUnavailable();

  // Show form
  return (
    <SafeAreaView style={styles.container}>
      <View style={styles.header}>
        <IconButton accessibilityLabel="Back to lessons" icon={ArrowLeft} onPress={onBack} size="sm" variant="soft" />
        <Text style={styles.headerTitle}>New Lesson</Text>
        {!showServerPasscodeInput && serverPasscodeValue && (
          <IconButton
            accessibilityLabel="Edit server passcode"
            icon={KeyRound}
            onPress={() => setShowServerPasscodeInput(true)}
            size="sm"
            variant="ghost"
          />
        )}
        {headerRight}
      </View>

      <KeyboardAvoidingView
        style={{ flex: 1 }}
        behavior={Platform.OS === 'ios' ? 'padding' : undefined}
      >
        <ScrollView
          style={styles.form}
          keyboardDismissMode="interactive"
          keyboardShouldPersistTaps="always"
        >
          {showServerPasscodeInput && (
            <Card style={styles.card}>
              <Text style={styles.label}>Server Passcode</Text>
              <TextInput
                style={styles.input}
                value={serverPasscodeValue}
                onChangeText={setServerPasscodeValue}
                placeholder="Enter your server passcode"
                placeholderTextColor={colors.textSubtle}
                secureTextEntry
                autoCapitalize="none"
                inputAccessoryViewID={
                  Platform.OS === 'ios' ? NEW_LESSON_INPUT_ACCESSORY_ID : undefined
                }
              />
              <Button
                title="Save Passcode"
                accessibilityLabel="Save Passcode"
                onPress={saveServerPasscode}
                size="sm"
                style={styles.smallButton}
              />
            </Card>
          )}

          <Card style={styles.card}>
            <Text style={styles.label}>Scenario Source</Text>
            <View style={styles.vocabOptions}>
              <TouchableOpacity
                accessibilityLabel="Use write scenario mode"
                accessibilityRole="button"
                style={[
                  styles.vocabOption,
                  !isPlidaMode && !isImportMode && styles.vocabOptionSelected,
                ]}
                onPress={() => setScenarioMode(SCENARIO_MODES.MANUAL)}
              >
                <Text style={[
                  styles.vocabOptionText,
                  !isPlidaMode && !isImportMode && styles.vocabOptionTextSelected,
                ]}>
                  Write Scenario
                </Text>
              </TouchableOpacity>
              <TouchableOpacity
                accessibilityLabel="Use PLIDA category mode"
                accessibilityRole="button"
                style={[
                  styles.vocabOption,
                  isPlidaMode && styles.vocabOptionSelected,
                ]}
                onPress={() => setScenarioMode(SCENARIO_MODES.PLIDA)}
              >
                <Text style={[
                  styles.vocabOptionText,
                  isPlidaMode && styles.vocabOptionTextSelected,
                ]}>
                  PLIDA Category
                </Text>
              </TouchableOpacity>
              <TouchableOpacity
                accessibilityLabel="Use audio import mode"
                accessibilityRole="button"
                style={[
                  styles.vocabOption,
                  isImportMode && styles.vocabOptionSelected,
                ]}
                onPress={() => setScenarioMode(SCENARIO_MODES.IMPORT_AUDIO)}
              >
                <Text style={[
                  styles.vocabOptionText,
                  isImportMode && styles.vocabOptionTextSelected,
                ]}>
                  Import Audio
                </Text>
              </TouchableOpacity>
            </View>
          </Card>

          {isImportMode ? (
            <>
              <Card style={styles.card}>
                <Text style={styles.label}>Audio Source</Text>
                <View style={styles.vocabOptions}>
                  <TouchableOpacity
                    accessibilityLabel="Use audio file import"
                    accessibilityRole="button"
                    style={[
                      styles.vocabOption,
                      importSourceMode === IMPORT_SOURCE_MODES.FILE && styles.vocabOptionSelected,
                    ]}
                    onPress={() => setImportSourceMode(IMPORT_SOURCE_MODES.FILE)}
                  >
                    <Text style={[
                      styles.vocabOptionText,
                      importSourceMode === IMPORT_SOURCE_MODES.FILE && styles.vocabOptionTextSelected,
                    ]}>
                      File
                    </Text>
                  </TouchableOpacity>
                  <TouchableOpacity
                    accessibilityLabel="Use podcast link import"
                    accessibilityRole="button"
                    style={[
                      styles.vocabOption,
                      importSourceMode === IMPORT_SOURCE_MODES.LINK && styles.vocabOptionSelected,
                    ]}
                    onPress={() => setImportSourceMode(IMPORT_SOURCE_MODES.LINK)}
                  >
                    <Text style={[
                      styles.vocabOptionText,
                      importSourceMode === IMPORT_SOURCE_MODES.LINK && styles.vocabOptionTextSelected,
                    ]}>
                      Link
                    </Text>
                  </TouchableOpacity>
                </View>
                {importSourceMode === IMPORT_SOURCE_MODES.FILE ? (
                  <>
                    <Button
                      title={importAudio ? 'Choose Different Audio' : 'Choose Audio'}
                      accessibilityLabel="Choose audio file"
                      iconLeft={Upload}
                      variant="secondary"
                      onPress={handlePickAudio}
                    />
                    {importAudio ? (
                      <View style={styles.fileSummary}>
                        <Text style={styles.fileName}>{importAudio.name || 'Selected audio'}</Text>
                        <Text style={styles.fileMeta}>
                          {importAudio.mimeType || 'audio'}{importAudio.size ? ` · ${Math.round(importAudio.size / 1024)} KB` : ''}
                        </Text>
                      </View>
                    ) : null}
                  </>
                ) : (
                  <View style={styles.linkInputWrap}>
                    <TextInput
                      style={styles.input}
                      value={importAudioUrl}
                      onChangeText={setImportAudioUrl}
                      placeholder="https://example.com/episode.mp3 or podcast RSS"
                      placeholderTextColor={colors.textSubtle}
                      keyboardType="url"
                      autoCapitalize="none"
                      autoCorrect={false}
                      inputAccessoryViewID={
                        Platform.OS === 'ios' ? NEW_LESSON_INPUT_ACCESSORY_ID : undefined
                      }
                    />
                    <Text style={styles.labelHint}>Direct audio or podcast RSS.</Text>
                  </View>
                )}
              </Card>

              <Card style={styles.card}>
                <Text style={styles.label}>Lesson Title *</Text>
                <TextInput
                  style={styles.input}
                  value={importTitle}
                  onChangeText={setImportTitle}
                  placeholder="e.g., Radio Locale interview"
                  placeholderTextColor={colors.textSubtle}
                  autoCapitalize="none"
                  inputAccessoryViewID={
                    Platform.OS === 'ios' ? NEW_LESSON_INPUT_ACCESSORY_ID : undefined
                  }
                />
              </Card>

              <Card style={styles.card}>
                <Text style={styles.label}>Source (optional)</Text>
                <TextInput
                  style={styles.input}
                  value={importSourceLabel}
                  onChangeText={setImportSourceLabel}
                  placeholder="e.g., podcast episode or website"
                  placeholderTextColor={colors.textSubtle}
                  autoCapitalize="none"
                  inputAccessoryViewID={
                    Platform.OS === 'ios' ? NEW_LESSON_INPUT_ACCESSORY_ID : undefined
                  }
                />
              </Card>

              <Card style={styles.card}>
                <Text style={styles.label}>Voices</Text>
                <View style={styles.vocabOptions}>
                  {IMPORT_SPEAKER_COUNTS.map((count) => {
                    const supported = count === 1;
                    return (
                      <TouchableOpacity
                        key={count}
                        accessibilityLabel={`Use ${count} imported voice${count === 1 ? '' : 's'}`}
                        accessibilityRole="button"
                        disabled={!supported}
                        style={[
                          styles.vocabOption,
                          !supported && styles.vocabOptionDisabled,
                          importSpeakerCount === count && styles.vocabOptionSelected,
                        ]}
                        onPress={() => setImportSpeakerCount(count)}
                      >
                        <Text
                          style={[
                            styles.vocabOptionText,
                            !supported && styles.vocabOptionTextDisabled,
                            importSpeakerCount === count && styles.vocabOptionTextSelected,
                          ]}
                        >
                          {count}
                        </Text>
                      </TouchableOpacity>
                    );
                  })}
                </View>
              </Card>
            </>
          ) : isPlidaMode ? (
            <Card style={styles.card}>
              <TouchableOpacity
                accessibilityLabel="Open PLIDA category menu"
                accessibilityRole="button"
                accessibilityState={{ expanded: showPlidaCategories }}
                disabled={plidaCategoriesLoading || Boolean(plidaCategoriesError)}
                onPress={() => {
                  Keyboard.dismiss();
                  setShowPlidaCategories(!showPlidaCategories);
                }}
                style={styles.disclosureButton}
              >
                <View style={styles.categorySummary}>
                  <Text style={styles.label}>PLIDA Category</Text>
                  <Text style={styles.categoryValue}>
                    {plidaCategoriesLoading
                      ? 'Loading...'
                      : selectedPlidaCategory?.label || 'Choose category'}
                  </Text>
                </View>
                {showPlidaCategories ? (
                  <ChevronDown color={colors.textMuted} size={18} strokeWidth={2.2} />
                ) : (
                  <ChevronRight color={colors.textMuted} size={18} strokeWidth={2.2} />
                )}
              </TouchableOpacity>
              {plidaCategoriesError ? (
                <Text style={styles.inlineError}>{plidaCategoriesError}</Text>
              ) : null}
              {showPlidaCategories && !plidaCategoriesError && (
                <View style={styles.categoryList}>
                  {plidaCategories.map((category) => {
                    const isSelected = category.category_id === selectedPlidaCategoryId;
                    return (
                      <TouchableOpacity
                        key={category.category_id}
                        accessibilityLabel={`Select PLIDA category ${category.label}`}
                        accessibilityRole="button"
                        style={[
                          styles.categoryOption,
                          isSelected && styles.categoryOptionSelected,
                        ]}
                        onPress={() => {
                          setSelectedPlidaCategoryId(category.category_id);
                          setShowPlidaCategories(false);
                        }}
                      >
                        <View style={styles.categoryOptionTextWrap}>
                          <Text style={styles.categoryOptionLabel}>{category.label}</Text>
                          <Text style={styles.categoryOptionMeta}>
                            {category.subcategory_count} scenarios
                          </Text>
                        </View>
                        {isSelected ? (
                          <Check color={colors.accent} size={16} strokeWidth={2.4} />
                        ) : null}
                      </TouchableOpacity>
                    );
                  })}
                </View>
              )}
            </Card>
          ) : (
            <>
              <Card style={styles.card}>
                <Text style={styles.label}>Topic *</Text>
                <TextInput
                  style={styles.input}
                  value={topic}
                  onChangeText={setTopic}
                  placeholder="e.g., ordering coffee at a bar"
                  placeholderTextColor={colors.textSubtle}
                  autoCapitalize="none"
                  inputAccessoryViewID={
                    Platform.OS === 'ios' ? NEW_LESSON_INPUT_ACCESSORY_ID : undefined
                  }
                />
              </Card>

              <Card style={styles.card}>
                <Text style={styles.label}>Description (optional)</Text>
                <TextInput
                  style={styles.input}
                  value={description}
                  onChangeText={setDescription}
                  placeholder="e.g., include local customs"
                  placeholderTextColor={colors.textSubtle}
                  autoCapitalize="none"
                  inputAccessoryViewID={
                    Platform.OS === 'ios' ? NEW_LESSON_INPUT_ACCESSORY_ID : undefined
                  }
                />
              </Card>
            </>
          )}

          {!isImportMode && (
            <Card style={styles.card}>
            <Text style={styles.label}>Duration</Text>
            <View style={styles.vocabOptions}>
              {DURATION_OPTIONS.map((opt) => (
                <TouchableOpacity
                  key={opt.value}
                  style={[
                    styles.vocabOption,
                    durationMinutes === opt.value && styles.vocabOptionSelected,
                  ]}
                  onPress={() => setDurationMinutes(opt.value)}
                >
                  <Text
                    style={[
                      styles.vocabOptionText,
                      durationMinutes === opt.value && styles.vocabOptionTextSelected,
                    ]}
                  >
                    {opt.label}
                  </Text>
                </TouchableOpacity>
              ))}
            </View>
            </Card>
          )}

          {!isImportMode && (
            <Card style={styles.card}>
              <Text style={styles.label}>Level & Grammar</Text>
              <TextInput
                style={[styles.input, styles.multilineInput]}
                value={levelInstructions}
                onChangeText={setLevelInstructions}
                multiline
                numberOfLines={4}
                inputAccessoryViewID={
                  Platform.OS === 'ios' ? NEW_LESSON_INPUT_ACCESSORY_ID : undefined
                }
              />
            </Card>
          )}

          {!isImportMode && (
            <Card style={[styles.card, customContentMode === 'words' && styles.cardDisabled]}>
            <Text style={styles.label}>
              Include Saved Vocabulary
              {customContentMode === 'words' ? (
                <Text style={styles.labelHint}> (disabled with word list)</Text>
              ) : null}
            </Text>
            <View style={styles.vocabOptions}>
              {VOCAB_OPTIONS.map((opt) => (
                <TouchableOpacity
                  key={opt.value}
                  style={[
                    styles.vocabOption,
                    vocabDays === opt.value && customContentMode !== 'words' && styles.vocabOptionSelected,
                  ]}
                  onPress={() => {
                    if (customContentMode !== 'words') setVocabDays(opt.value);
                  }}
                  disabled={customContentMode === 'words'}
                >
                  <Text
                    style={[
                      styles.vocabOptionText,
                      vocabDays === opt.value && customContentMode !== 'words' && styles.vocabOptionTextSelected,
                    ]}
                  >
                    {opt.label}
                  </Text>
                </TouchableOpacity>
              ))}
            </View>
            </Card>
          )}

          {!isImportMode && (
            <Card style={styles.card}>
            <TouchableOpacity
              accessibilityLabel="Toggle custom content"
              accessibilityRole="button"
              accessibilityState={{ expanded: showCustomContent }}
              onPress={() => {
                Keyboard.dismiss();
                setShowCustomContent(!showCustomContent);
              }}
              style={styles.disclosureButton}
            >
              <Text style={styles.label}>Custom Content (optional)</Text>
              {showCustomContent ? (
                <ChevronDown color={colors.textMuted} size={18} strokeWidth={2.2} />
              ) : (
                <ChevronRight color={colors.textMuted} size={18} strokeWidth={2.2} />
              )}
            </TouchableOpacity>
            {showCustomContent && (
              <>
                <View style={[styles.vocabOptions, { marginBottom: 10 }]}>
                  <TouchableOpacity
                    style={[
                      styles.vocabOption,
                      customContentMode === 'story' && styles.vocabOptionSelected,
                    ]}
                    onPress={() => setCustomContentMode(
                      customContentMode === 'story' ? null : 'story'
                    )}
                  >
                    <Text
                      style={[
                        styles.vocabOptionText,
                        customContentMode === 'story' && styles.vocabOptionTextSelected,
                      ]}
                    >
                      Story / Guide
                    </Text>
                  </TouchableOpacity>
                  <TouchableOpacity
                    style={[
                      styles.vocabOption,
                      customContentMode === 'words' && styles.vocabOptionSelected,
                    ]}
                    onPress={() => {
                      const next = customContentMode === 'words' ? null : 'words';
                      setCustomContentMode(next);
                      if (next === 'words') setVocabDays(0);
                    }}
                  >
                    <Text
                      style={[
                        styles.vocabOptionText,
                        customContentMode === 'words' && styles.vocabOptionTextSelected,
                      ]}
                    >
                      Word List
                    </Text>
                  </TouchableOpacity>
                </View>
                {customContentMode && (
                  <TextInput
                    style={[styles.input, styles.multilineInput]}
                    value={customContent}
                    onChangeText={setCustomContent}
                    multiline
                    numberOfLines={6}
                    placeholderTextColor={colors.textSubtle}
                    placeholder={
                      customContentMode === 'story'
                        ? 'Paste a story, article, or guide...'
                        : 'Enter words, one per line...'
                    }
                    inputAccessoryViewID={
                      Platform.OS === 'ios' ? NEW_LESSON_INPUT_ACCESSORY_ID : undefined
                    }
                  />
                )}
              </>
            )}
            </Card>
          )}

          {!isImportMode && (
            <Card style={styles.card}>
            <Text style={styles.label}>Speakers</Text>
            <View style={styles.vocabOptions}>
              <TouchableOpacity
                style={[styles.vocabOption, useRandomVoices && styles.vocabOptionSelected]}
                onPress={() => { setUseRandomVoices(true); setSelectedVoices([]); }}
              >
                <Text style={[styles.vocabOptionText, useRandomVoices && styles.vocabOptionTextSelected]}>
                  Random (1M + 1F)
                </Text>
              </TouchableOpacity>
              <TouchableOpacity
                style={[styles.vocabOption, !useRandomVoices && styles.vocabOptionSelected]}
                onPress={() => setUseRandomVoices(false)}
              >
                <Text style={[styles.vocabOptionText, !useRandomVoices && styles.vocabOptionTextSelected]}>
                  Choose
                </Text>
              </TouchableOpacity>
            </View>
            {!useRandomVoices && (
              <>
                <Text style={[styles.labelHint, { marginBottom: 6 }]}>{selectedVoices.length}/2 selected</Text>
                {VOICES.map((voice) => {
                  const isSelected = selectedVoices.includes(voice.name);
                  return (
                    <View key={voice.name} style={styles.voiceRow}>
                      <TouchableOpacity
                        style={[styles.voiceSelect, isSelected && styles.voiceSelected]}
                        onPress={() => toggleVoice(voice.name)}
                      >
                        <View style={styles.voiceCheck}>
                          {isSelected ? <Check color={colors.accent} size={16} strokeWidth={2.4} /> : null}
                        </View>
                        <Text style={styles.voiceName}>
                          {voice.name}{' '}
                          <Text style={styles.voiceGender}>({voice.gender})</Text>
                        </Text>
                      </TouchableOpacity>
                    </View>
                  );
                })}
              </>
            )}
            </Card>
          )}

          <Button
            title={isImportMode ? 'Import Audio Lesson' : 'Generate Lesson'}
            accessibilityLabel={isImportMode ? 'Import Audio Lesson' : 'Generate Lesson'}
            fullWidth
            loading={submitting}
            onPress={handleGenerate}
            disabled={submitting || categoryModeUnavailable || importModeUnavailable}
          />

          <View style={{ height: 40 }} />
        </ScrollView>
        {Platform.OS === 'ios' && (
          <InputAccessoryView nativeID={NEW_LESSON_INPUT_ACCESSORY_ID}>
            <View style={styles.accessory}>
              <Button
                title="Done"
                variant="ghost"
                size="sm"
                iconLeft={KeyboardIcon}
                onPress={() => Keyboard.dismiss()}
              />
            </View>
          </InputAccessoryView>
        )}
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    backgroundColor: colors.background,
  },
  header: {
    alignItems: 'center',
    backgroundColor: colors.background,
    flexDirection: 'row',
    paddingHorizontal: spacing[5],
    paddingTop: spacing[4],
    paddingBottom: spacing[3],
  },
  headerTitle: {
    color: colors.text,
    flex: 1,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.lg,
    fontWeight: typography.weight.bold,
    marginLeft: spacing[3],
  },
  form: {
    flex: 1,
    paddingHorizontal: spacing[5],
    paddingTop: spacing[3],
  },
  card: {
    marginBottom: spacing[4],
  },
  cardDisabled: {
    opacity: 0.5,
  },
  label: {
    color: colors.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
    fontWeight: typography.weight.semibold,
    marginBottom: spacing[2],
  },
  labelHint: {
    color: colors.textSubtle,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.xs,
    fontWeight: typography.weight.regular,
  },
  input: {
    backgroundColor: colors.overlay,
    borderColor: colors.borderSubtle,
    borderRadius: radii.md,
    borderWidth: 1,
    color: colors.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.base,
    minHeight: 44,
    paddingHorizontal: spacing[4],
    paddingVertical: spacing[3],
  },
  multilineInput: {
    minHeight: 100,
    textAlignVertical: 'top',
  },
  smallButton: {
    marginTop: spacing[3],
  },
  vocabOptions: {
    flexDirection: 'row',
    flexWrap: 'wrap',
  },
  vocabOption: {
    alignItems: 'center',
    backgroundColor: colors.accentSoft,
    borderRadius: radii.md,
    flexGrow: 1,
    marginBottom: spacing[2],
    marginRight: spacing[2],
    minHeight: 40,
    paddingHorizontal: spacing[3],
    paddingVertical: spacing[3],
  },
  vocabOptionSelected: {
    backgroundColor: colors.inverse,
  },
  vocabOptionDisabled: {
    opacity: 0.45,
  },
  vocabOptionText: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.xs,
    fontWeight: typography.weight.semibold,
  },
  vocabOptionTextSelected: {
    color: colors.textInverse,
  },
  vocabOptionTextDisabled: {
    color: colors.textSubtle,
  },
  voiceRow: {
    alignItems: 'center',
    flexDirection: 'row',
    marginBottom: spacing[2],
  },
  voiceSelect: {
    alignItems: 'center',
    backgroundColor: colors.accentSoft,
    borderColor: 'transparent',
    borderRadius: radii.md,
    borderWidth: 1,
    flex: 1,
    flexDirection: 'row',
    padding: spacing[3],
  },
  voiceSelected: {
    backgroundColor: colors.overlay,
    borderColor: colors.accent,
  },
  voiceCheck: {
    alignItems: 'center',
    height: 24,
    justifyContent: 'center',
    width: 24,
  },
  voiceName: {
    color: colors.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
  },
  voiceGender: {
    color: colors.textSubtle,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.xs,
  },
  fileSummary: {
    borderColor: colors.borderSubtle,
    borderRadius: radii.md,
    borderWidth: 1,
    marginTop: spacing[3],
    padding: spacing[3],
  },
  fileName: {
    color: colors.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
    fontWeight: typography.weight.semibold,
  },
  fileMeta: {
    color: colors.textSubtle,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.xs,
    marginTop: 2,
  },
  linkInputWrap: {
    marginTop: spacing[1],
  },
  centeredContent: {
    alignItems: 'center',
    flex: 1,
    justifyContent: 'center',
    padding: spacing[8],
  },
  progressMessage: {
    color: colors.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.lg,
    fontWeight: typography.weight.semibold,
    marginTop: spacing[5],
    textAlign: 'center',
  },
  progressTopic: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
    marginTop: spacing[3],
    textAlign: 'center',
  },
  progressHint: {
    color: colors.textSubtle,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
    lineHeight: 20,
    marginTop: spacing[5],
    textAlign: 'center',
  },
  successTitle: {
    color: colors.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size['2xl'],
    fontWeight: typography.weight.bold,
    marginTop: spacing[4],
  },
  successSubtitle: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.base,
    marginTop: spacing[2],
    textAlign: 'center',
  },
  errorTitle: {
    color: colors.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size['2xl'],
    fontWeight: typography.weight.bold,
    marginTop: spacing[4],
  },
  errorMessage: {
    color: colors.danger,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
    lineHeight: 20,
    marginTop: spacing[2],
    textAlign: 'center',
  },
  primaryButton: {
    marginTop: spacing[6],
  },
  outlineButton: {
    marginTop: spacing[3],
  },
  disclosureButton: {
    alignItems: 'center',
    flexDirection: 'row',
    justifyContent: 'space-between',
  },
  categorySummary: {
    flex: 1,
    paddingRight: spacing[3],
  },
  categoryValue: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
  },
  inlineError: {
    color: colors.danger,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
    marginTop: spacing[3],
  },
  categoryList: {
    marginTop: spacing[3],
  },
  categoryOption: {
    alignItems: 'center',
    backgroundColor: colors.accentSoft,
    borderColor: 'transparent',
    borderRadius: radii.md,
    borderWidth: 1,
    flexDirection: 'row',
    justifyContent: 'space-between',
    marginBottom: spacing[2],
    minHeight: 48,
    paddingHorizontal: spacing[3],
    paddingVertical: spacing[3],
  },
  categoryOptionSelected: {
    backgroundColor: colors.overlay,
    borderColor: colors.accent,
  },
  categoryOptionTextWrap: {
    flex: 1,
    paddingRight: spacing[2],
  },
  categoryOptionLabel: {
    color: colors.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
    fontWeight: typography.weight.semibold,
  },
  categoryOptionMeta: {
    color: colors.textSubtle,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.xs,
    marginTop: 2,
  },
  accessory: {
    alignItems: 'flex-end',
    backgroundColor: colors.surface,
    borderTopColor: colors.border,
    borderTopWidth: StyleSheet.hairlineWidth,
    paddingHorizontal: spacing[4],
    paddingVertical: spacing[3],
  },
});
