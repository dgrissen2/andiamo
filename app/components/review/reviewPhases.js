import React, { useCallback, useRef, useState } from 'react';
import {
  ActivityIndicator,
  InputAccessoryView,
  Keyboard,
  KeyboardAvoidingView,
  Modal,
  Platform,
  ScrollView,
  Text,
  TextInput,
  TouchableOpacity,
  TouchableWithoutFeedback,
  View,
} from 'react-native';
import { ArrowRight, CheckCircle, CircleHelp, Lightbulb, PencilLine } from 'lucide-react-native';
import {
  getReviewCard,
  getReviewHint,
  markB1Priority,
  patchVocab,
  recordMistake,
  recordReview,
  ripcordWord,
} from '../../services/reviewService';
import {
  B1_PRIORITY_OPTIONS,
  getWordB1Priority,
} from '../../services/reviewFilters';
import { colors } from '../../theme/tokens';
import { Button, Card, EmptyState } from '../ui';
import { ExerciseDiagnosticsPanel } from './exerciseDiagnostics';
import { styles } from './reviewStyles';

const GRADE_MAP = { again: 1, hard: 3, good: 4, easy: 5 };
const EASY_BONUS = 1.3;
const HARD_PENALTY = 0.5;
const REVIEW_RECORD_ERROR = 'Could not save that review. Please try again.';
const CARD_EDIT_SAVE_ERROR = 'Could not save that card. Please try again.';
const REVIEW_ANSWER_INPUT_ACCESSORY_ID = 'review-answer-input-accessory';
const B1_PRIORITY_LABELS = {
  B1_CORE: 'CORE',
  B1_PLUS: 'PLUS',
  B1_NA: 'NA',
};
const REVIEW_COLORS = {
  new: colors.info,
  review: colors.success,
  learning: colors.danger,
  again: colors.danger,
  hard: colors.warning,
  good: colors.success,
  easy: colors.info,
};
const GRADES = [
  { key: 'again', label: 'Again', color: REVIEW_COLORS.again },
  { key: 'hard', label: 'Hard', color: REVIEW_COLORS.hard },
  { key: 'good', label: 'Good', color: REVIEW_COLORS.good },
  { key: 'easy', label: 'Easy', color: REVIEW_COLORS.easy },
];

function splitLegacyConjugationCue(exercise) {
  const rawCue = String(exercise?.answer_translation || '').trim();
  const parts = rawCue.split(' · ').map((part) => part.trim()).filter(Boolean);
  if (parts.length < 4) {
    return {
      englishCue: rawCue,
      infinitive: exercise?.infinitive || exercise?.word || exercise?.canonical_key || '',
      tense: exercise?.tense || '',
      person: exercise?.person || '',
    };
  }
  return {
    englishCue: parts.slice(3).join(' · '),
    infinitive: exercise?.infinitive || exercise?.word || exercise?.canonical_key || parts[0],
    tense: exercise?.tense || parts[1],
    person: exercise?.person || parts[2],
  };
}

function ConjugationProduceCue({ exercise }) {
  const cue = splitLegacyConjugationCue(exercise);
  const constraints = [
    ['Verb', cue.infinitive],
    ['Tense', cue.tense],
    ['Subject', cue.person],
  ].filter(([, value]) => Boolean(value));

  return (
    <View style={styles.produceCuePanel}>
      <Text style={styles.produceCueLabel}>Translate</Text>
      <Text style={styles.produceCue}>“{cue.englishCue}”</Text>
      {constraints.length > 0 && (
        <View style={styles.produceConstraintGroup}>
          <Text style={styles.produceCueLabel}>Use</Text>
          <View style={styles.produceConstraintRow}>
            {constraints.map(([label, value]) => (
              <View key={label} style={styles.produceConstraint}>
                <Text style={styles.produceConstraintLabel}>{label}</Text>
                <Text style={styles.produceConstraintValue}>{value}</Text>
              </View>
            ))}
          </View>
        </View>
      )}
    </View>
  );
}

function previewInterval(word, grade) {
  const q = GRADE_MAP[grade];
  const ease = word.ease_factor || 2.5;
  const interval = word.interval_days || 1.0;
  let cc = word.consecutive_correct || 0;
  if (q < 2) return 1;
  cc += 1;
  const goodInterval =
    cc === 1 ? 1.0 : cc === 2 ? 3.0 : Math.round(interval * ease * 10) / 10;
  if (grade === 'hard') return Math.max(1, Math.round(goodInterval * HARD_PENALTY * 10) / 10);
  if (grade === 'easy') return Math.round(goodInterval * EASY_BONUS * 10) / 10;
  return goodInterval;
}

function formatInterval(days, grade) {
  if (grade === 'again') return 'now';
  if (days < 1) return '<1d';
  if (days === 1) return '1d';
  if (days < 30) return `${Math.round(days)}d`;
  if (days < 365) return `${Math.round(days / 30)}mo`;
  return `${(days / 365).toFixed(1)}y`;
}

function CounterBar({ counts, activeCategory }) {
  const items = [
    { key: 'new', label: 'New', count: counts.new, color: REVIEW_COLORS.new },
    { key: 'review', label: 'Review', count: counts.review, color: REVIEW_COLORS.review },
    { key: 'learning', label: 'Again', count: counts.learning, color: REVIEW_COLORS.learning },
  ];
  return (
    <View style={styles.counterBar}>
      {items.map((item) => (
        <View key={item.key} style={styles.counterItem}>
          <Text
            style={[
              styles.counterNumber,
              { color: item.color },
              activeCategory === item.key && styles.counterActive,
            ]}
          >
            {item.count}
          </Text>
          <Text
            style={[
              styles.counterLabel,
              activeCategory === item.key && { fontWeight: '700' },
            ]}
          >
            {item.label}
          </Text>
        </View>
      ))}
    </View>
  );
}

function B1PriorityBadge({ priority, style }) {
  const label = B1_PRIORITY_LABELS[priority];
  if (!label) return null;
  return (
    <Text style={[styles.b1PriorityBadge, style]}>
      {label}
    </Text>
  );
}

export function FlashcardPhase({ words, tenses, onFinished, onReviewComplete }) {
  const [currentIndex, setCurrentIndex] = useState(0);
  const [wordList, setWordList] = useState(() =>
    words.map(w => ({
      ...w,
      _category: (w.review_count || 0) === 0 ? 'new' : 'review',
    }))
  );
  const [counts, setCounts] = useState(() => {
    let n = 0, r = 0;
    words.forEach(w => {
      if ((w.review_count || 0) === 0) n++;
      else r++;
    });
    return { new: n, review: r, learning: 0 };
  });
  const [revealed, setRevealed] = useState(false);
  const isRecordingRef = useRef(false);
  const [card, setCard] = useState(null);
  const [cardLoading, setCardLoading] = useState(false);
  const [error, setError] = useState(null);
  const [hint, setHint] = useState(null);
  const [hintLoading, setHintLoading] = useState(false);
  const [editVisible, setEditVisible] = useState(false);
  const [editWord, setEditWord] = useState('');
  const [editTranslation, setEditTranslation] = useState('');
  const [editPriority, setEditPriority] = useState('B1_NA');
  const [editSaving, setEditSaving] = useState(false);
  const [editError, setEditError] = useState(null);

  const word = wordList[currentIndex];
  if (!word) return null;

  const isReverse = word._reverse;
  const currentB1Priority = getWordB1Priority(word);

  const handleReveal = useCallback(async () => {
    if (revealed) return;
    setRevealed(true);
    if (!isReverse) {
      setCardLoading(true);
      setCard(null);
      try {
        const data = await getReviewCard(word.canonical_key);
        setCard(data);
      } catch (e) {
        setCard(null);
      } finally {
        setCardLoading(false);
      }
    }
  }, [revealed, word, isReverse]);

  const handleGrade = useCallback(async (grade) => {
    if (!word || isRecordingRef.current) return;
    isRecordingRef.current = true;
    try {
      if (word._reverse) {
        if (grade === 'again') {
          const remaining = wordList.slice(currentIndex + 1);
          if (remaining.length > 0) {
            const insertAt = Math.floor(Math.random() * remaining.length) + 1;
            remaining.splice(insertAt, 0, word);
            setWordList([...wordList.slice(0, currentIndex), ...remaining]);
          }
          setRevealed(false);
          setCard(null);
          setHint(null);
        } else {
          if (currentIndex + 1 < wordList.length) {
            setCurrentIndex(currentIndex + 1);
            setRevealed(false);
            setCard(null);
            setHint(null);
          } else {
            onFinished();
          }
        }
        isRecordingRef.current = false;
        return;
      }

      await recordReview(word.canonical_key, grade);

      const cat = word._category;

      if (grade === 'again') {
        const reinsertWord = {
          ...word,
          _category: 'learning',
          consecutive_correct: 0,
          interval_days: 1.0,
        };
        if (cat !== 'learning') {
          setCounts(c => ({
            ...c,
            [cat]: c[cat] - 1,
            learning: c.learning + 1,
          }));
        }
        const remaining = wordList.slice(currentIndex + 1);
        if (remaining.length > 0) {
          const insertAt = Math.floor(Math.random() * remaining.length) + 1;
          remaining.splice(insertAt, 0, reinsertWord);
          setWordList([...wordList.slice(0, currentIndex), ...remaining]);
          setRevealed(false);
          setCard(null);
          setHint(null);
        } else {
          setWordList(wl => wl.map((w, i) => i === currentIndex ? reinsertWord : w));
          setRevealed(false);
          setCard(null);
          setHint(null);
        }
      } else {
        if (!word._reverse) {
          if (onReviewComplete) onReviewComplete();
          setCounts(c => ({ ...c, [cat]: c[cat] - 1 }));
        }

        let newWordList = wordList;
        const hasEnglishPrompt =
          typeof word.translation === 'string' && word.translation.trim().length > 0;
        if (!word._reverse && hasEnglishPrompt && Math.random() < 0.3) {
          const reverseCard = { ...word, _reverse: true };
          const remaining = wordList.slice(currentIndex + 1);
          const insertAt = remaining.length > 0
            ? Math.floor(Math.random() * remaining.length)
            : 0;
          remaining.splice(insertAt, 0, reverseCard);
          newWordList = [...wordList.slice(0, currentIndex + 1), ...remaining];
          setWordList(newWordList);
        }

        if (currentIndex + 1 < newWordList.length) {
          setCurrentIndex(currentIndex + 1);
          setRevealed(false);
          setCard(null);
          setHint(null);
        } else {
          onFinished();
        }
      }
    } catch (e) {
      console.warn('Failed to record review', e);
      setError(REVIEW_RECORD_ERROR);
    } finally {
      isRecordingRef.current = false;
    }
  }, [wordList, currentIndex, word, onReviewComplete, onFinished]);

  const handleHint = useCallback(async () => {
    if (hint || hintLoading) return;
    setHintLoading(true);
    try {
      const data = await getReviewHint(word.canonical_key, tenses);
      setHint(data);
    } catch {
      setHint({ sentence: word.example_sentence || '', tense: null });
    } finally {
      setHintLoading(false);
    }
  }, [word, tenses, hint, hintLoading]);

  const handleOpenEdit = useCallback(() => {
    setEditWord(word.canonical_key);
    setEditTranslation(card ? card.translation : word.translation || '');
    setEditPriority(getWordB1Priority(word) || 'B1_NA');
    setEditError(null);
    setEditVisible(true);
  }, [word, card]);

  const handleSaveEdit = useCallback(async () => {
    const newKey = editWord.trim();
    const newTranslation = editTranslation.trim();
    if (!newKey) return;
    setEditSaving(true);
    setEditError(null);
    try {
      const updates = {};
      if (newKey !== word.canonical_key) updates.new_canonical_key = newKey;
      if (newTranslation !== (card ? card.translation : word.translation)) {
        updates.translation = newTranslation;
      }
      const currentPriority = getWordB1Priority(word);
      const priorityChanged = editPriority && editPriority !== currentPriority;
      let updatedEntry = null;
      if (Object.keys(updates).length > 0) {
        const patched = await patchVocab(word.canonical_key, updates);
        updatedEntry = patched.entry || null;
      }
      if (priorityChanged) {
        const marked = await markB1Priority(newKey, editPriority);
        updatedEntry = {
          ...(updatedEntry || {}),
          priority: marked.priority,
          b1_metadata: marked.b1_metadata,
        };
      }
      if (Object.keys(updates).length > 0 || priorityChanged) {
        setWordList(wl => wl.map((w, i) =>
          i === currentIndex
            ? {
                ...w,
                ...(updatedEntry || {}),
                canonical_key: newKey,
                translation: newTranslation,
                priority: updatedEntry?.priority || editPriority || w.priority,
                b1_metadata: updatedEntry?.b1_metadata || w.b1_metadata,
              }
            : w
        ));
        if (card) setCard(c => ({ ...c, translation: newTranslation }));
      }
      setEditVisible(false);
    } catch (e) {
      console.warn('Failed to save review card edit', e);
      setEditError(CARD_EDIT_SAVE_ERROR);
    } finally {
      setEditSaving(false);
    }
  }, [currentIndex, word, card, editWord, editTranslation, editPriority]);

  if (error) {
    return (
      <View style={styles.centered}>
        <Text style={styles.errorText}>{error}</Text>
      </View>
    );
  }

  const isVerb = word.verb_analysis && word.verb_analysis.is_verb;
  const va = card?.verb_analysis || word.verb_analysis;
  const pp = card?.irregular_past_participle || (va && va.past_participle) || null;

  return (
    <View style={styles.container}>
      <View style={styles.topRow}>
        <CounterBar counts={counts} activeCategory={word._category} />
      </View>
      <TouchableWithoutFeedback onPress={handleReveal}>
        <View style={styles.reviewBody}>
          <ScrollView contentContainerStyle={styles.cardContainer}>
            <Card variant="overlay" padding="lg" style={styles.reviewCard}>
              {isReverse ? (
                <>
                  <Text style={styles.reverseLabel}>EN → IT</Text>
                  {!revealed ? (
                    <>
                      <Text style={styles.clozePrompt}>{word.translation}</Text>
                      <View style={styles.tapHintRow}>
                        <Text style={styles.tapHint}>Tap to reveal</Text>
                        <B1PriorityBadge priority={currentB1Priority} />
                      </View>
                    </>
                  ) : (
                    <View style={styles.answer}>
                      <Text style={styles.italianWord}>{word.canonical_key}</Text>
                      {word.example_sentence ? (
                        <View style={styles.exampleBlock}>
                          <Text style={styles.example}>
                            "{word.example_sentence}"
                          </Text>
                        </View>
                      ) : null}
                      <View style={styles.cardFooter}>
                        <Text
                          style={styles.lookupCount}
                          numberOfLines={1}
                          ellipsizeMode="tail"
                        >
                          Looked up {word.lookup_count}x
                        </Text>
                        <Button
                          title="Edit"
                          variant="secondary"
                          size="sm"
                          iconLeft={PencilLine}
                          onPress={handleOpenEdit}
                          style={styles.editBtn}
                          textStyle={styles.editBtnText}
                        />
                      </View>
                    </View>
                  )}
                </>
              ) : (
                <>
                  <Text style={styles.italianWord}>
                    {revealed && card?.article
                      ? `${card.article} ${word.canonical_key}`
                      : word.canonical_key}
                  </Text>
                  {word.original_texts && word.original_texts.length > 1 && (
                    <Text style={styles.variants}>
                      also: {word.original_texts
                        .filter(t => t.toLowerCase() !== word.canonical_key)
                        .join(', ')}
                    </Text>
                  )}
                  {!revealed && (
                    <View style={styles.tapHintRow}>
                      <Text style={styles.tapHint}>Tap to reveal</Text>
                      <B1PriorityBadge priority={currentB1Priority} />
                    </View>
                  )}
                  {revealed && (
                    <View style={styles.answer}>
                      <Text style={styles.translation}>
                        {card ? card.translation : word.translation}
                      </Text>
                      {card?.notes?.length > 0 && (
                        <View style={styles.notesBlock}>
                          {card.notes.map((n, i) => (
                            <Text key={i} style={styles.noteText}>📝 {n.text}</Text>
                          ))}
                        </View>
                      )}
                      {cardLoading && (
                        <ActivityIndicator
                          size="small"
                          color={colors.accent}
                          style={styles.cardLoading}
                        />
                      )}
                      {!cardLoading && (
                        <View style={styles.exampleBlock}>
                          <Text style={styles.example}>
                            "{card?.sample_sentence || word.example_sentence || ''}"
                          </Text>
                          <Text style={styles.exampleTranslation}>
                            {card?.sample_translation || word.example_translation || ''}
                          </Text>
                          {card?.tense_used && (card?.is_verb || isVerb) && (
                            <Text style={styles.tenseLabel}>{card.tense_used}</Text>
                          )}
                        </View>
                      )}
                      {!cardLoading && (card?.is_verb || isVerb) && (
                        <View style={styles.verbBlock}>
                          {va?.passato_prossimo_auxiliary && (
                            <Text style={styles.verbInfo}>
                              aux: {va.passato_prossimo_auxiliary}
                            </Text>
                          )}
                          {pp && (
                            <Text style={styles.ppLabel}>pp: {pp}</Text>
                          )}
                        </View>
                      )}
                      <View style={styles.cardFooter}>
                        <Text
                          style={styles.lookupCount}
                          numberOfLines={1}
                          ellipsizeMode="tail"
                        >
                          Looked up {word.lookup_count}x
                        </Text>
                        <Button
                          title="Edit"
                          variant="secondary"
                          size="sm"
                          iconLeft={PencilLine}
                          onPress={handleOpenEdit}
                          style={styles.editBtn}
                          textStyle={styles.editBtnText}
                        />
                      </View>
                    </View>
                  )}
                </>
              )}
            </Card>
          </ScrollView>
        </View>
      </TouchableWithoutFeedback>

      <Modal visible={editVisible} transparent animationType="fade">
        <KeyboardAvoidingView
          style={styles.modalOverlay}
          behavior={Platform.OS === 'ios' ? 'padding' : 'height'}
        >
          <Card variant="overlay" padding="lg" style={styles.modalCard}>
            <Text style={styles.modalTitle}>Edit Card</Text>
            <Text style={styles.modalLabel}>Word</Text>
            <TextInput
              style={styles.modalInput}
              value={editWord}
              onChangeText={setEditWord}
              autoCapitalize="none"
              autoCorrect={false}
            />
            <Text style={styles.modalLabel}>Translation</Text>
            <TextInput
              style={styles.modalInput}
              value={editTranslation}
              onChangeText={setEditTranslation}
              autoCapitalize="none"
            />
            <Text style={styles.modalLabel}>B1 band</Text>
            <View style={styles.priorityPicker}>
              {B1_PRIORITY_OPTIONS.map((priority) => {
                const selected = editPriority === priority;
                return (
                  <TouchableOpacity
                    key={priority}
                    accessibilityRole="button"
                    accessibilityLabel={`Set ${B1_PRIORITY_LABELS[priority]}`}
                    style={[
                      styles.priorityOption,
                      selected && styles.priorityOptionActive,
                    ]}
                    onPress={() => setEditPriority(priority)}
                    disabled={editSaving}
                  >
                    <Text
                      style={[
                        styles.priorityOptionText,
                        selected && styles.priorityOptionTextActive,
                      ]}
                    >
                      {B1_PRIORITY_LABELS[priority]}
                    </Text>
                  </TouchableOpacity>
                );
              })}
            </View>
            {editError && <Text style={styles.modalError}>{editError}</Text>}
            <View style={styles.modalButtons}>
              <Button
                title="Cancel"
                variant="secondary"
                style={styles.modalButton}
                onPress={() => setEditVisible(false)}
                disabled={editSaving}
              />
              <Button
                title="Save"
                variant="accent"
                style={styles.modalButton}
                onPress={handleSaveEdit}
                disabled={editSaving}
                loading={editSaving}
              />
            </View>
          </Card>
        </KeyboardAvoidingView>
      </Modal>

      <View style={styles.hintArea}>
        {hint ? (
          <Card variant="flat" padding="sm" style={styles.hintBox}>
            <Text style={styles.hintSentence}>
              {(() => {
                const sentence = (hint.sentence || '').normalize('NFC');
                if (!isReverse) return sentence;
                const key = (word.canonical_key || '').normalize('NFC');
                if (!sentence || !key) return sentence;
                const idx = sentence.toLowerCase().indexOf(key.toLowerCase());
                if (idx < 0) return sentence;
                return sentence.slice(0, idx) + '______' + sentence.slice(idx + key.length);
              })()}
            </Text>
            {hint.tense && <Text style={styles.hintTense}>{hint.tense}</Text>}
          </Card>
        ) : (
          <Button
            title="Context Hint"
            variant="secondary"
            size="sm"
            iconLeft={Lightbulb}
            onPress={handleHint}
            style={styles.hintButton}
            disabled={hintLoading}
            loading={hintLoading}
          />
        )}
      </View>

      <View style={styles.gradeRow}>
        {GRADES.map((g) => {
          const days = previewInterval(word, g.key);
          return (
            <TouchableOpacity
              key={g.key}
              style={[
                styles.gradeButton,
                { backgroundColor: g.color },
                !revealed && { opacity: 0.4 },
              ]}
              onPress={() => handleGrade(g.key)}
              disabled={!revealed}
            >
              <Text style={styles.gradeDelay}>
                {formatInterval(days, g.key)}
              </Text>
              <Text style={styles.gradeText}>{g.label}</Text>
            </TouchableOpacity>
          );
        })}
      </View>
    </View>
  );
}

export function ExercisePhase({
  exercises,
  diagnostics,
  onFinished,
  readOnly = false,
  showTranslationCue = false,
}) {
  const [currentIndex, setCurrentIndex] = useState(0);
  const [userAnswer, setUserAnswer] = useState('');
  const [submitted, setSubmitted] = useState(false);
  const [isCorrect, setIsCorrect] = useState(false);
  const [score, setScore] = useState(0);
  const [ripcordConfirm, setRipcordConfirm] = useState('');
  const [prepMenuIdx, setPrepMenuIdx] = useState(null);
  const prepOptionsRef = useRef([]);
  const inputRef = useRef(null);
  const selectionRef = useRef({ start: 0, end: 0 });

  const handleChipTap = useCallback((word) => {
    if (submitted) return;
    const { start, end } = selectionRef.current;
    setUserAnswer(prev => {
      const before = prev.slice(0, start);
      const after = prev.slice(end);
      const spaceBefore = before.length > 0 && !before.endsWith(' ') ? ' ' : '';
      const spaceAfter = after.length > 0 && !after.startsWith(' ') ? ' ' : '';
      const result = before + spaceBefore + word + spaceAfter + after;
      const newPos = before.length + spaceBefore.length + word.length + spaceAfter.length;
      selectionRef.current = { start: newPos, end: newPos };
      return result;
    });
    inputRef.current?.focus();
  }, [submitted]);

  if (currentIndex >= exercises.length) {
    return (
      <View style={styles.centered}>
        <ExerciseDiagnosticsPanel diagnostics={diagnostics} compact />
        <EmptyState
          title={`${score}/${exercises.length}`}
          message="esercizi completati"
          action={(
            <Button
              title="Fine"
              variant="accent"
              iconLeft={CheckCircle}
              fullWidth
              onPress={onFinished}
            />
          )}
        />
      </View>
    );
  }

  const ex = exercises[currentIndex];
  const isConjugationProduce = showTranslationCue && ex.produce_kind === 'conjugation';

  const handleSubmit = () => {
    if (!userAnswer.trim()) return;
    Keyboard.dismiss();
    const normalize = (s) =>
      String(s == null ? '' : s)
        .toLowerCase()
        .replace(/[\u2018\u2019\u201C\u201D]/g, "'")
        .replace(/[.!?,;:'"]/g, '')
        .replace(/\s+/g, ' ')
        .trim();
    const normUser = normalize(userAnswer);
    const normAnswer = normalize(ex.answer);
    const normExpected = normalize(ex.expected);
    let correct = normAnswer === normUser;
    if (
      !correct &&
      normExpected &&
      normAnswer.includes(normExpected) &&
      Array.isArray(ex.accepted_forms)
    ) {
      correct = ex.accepted_forms.some((v) => {
        const nv = normalize(v);
        return nv && nv !== normExpected && normAnswer.split(normExpected).join(nv) === normUser;
      });
    }
    setIsCorrect(correct);
    if (correct) setScore(s => s + 1);
    setSubmitted(true);

    if (!correct) {
      const hasUnfilledPrep = /\<prep:\d+\>/.test(userAnswer);
      const hasPrepMismatch = Object.keys(ex.preps || {}).some(idx => {
        const distractors = ex.preps[idx]?.distractors || [];
        return distractors.some(d => normalize(userAnswer).includes(d));
      });
      const errorType = hasUnfilledPrep || hasPrepMismatch
        ? 'preposition'
        : ex.verb_form_hint ? 'conjugation' : 'word_order';
      if (!readOnly) {
        recordMistake({
          word: ex.canonical_key,
          my_answer: userAnswer.trim(),
          correct_answer: ex.answer,
          error_type: errorType,
          verb_form_hint: ex.verb_form_hint || null,
          tense: ex.tense || null,
        }).catch(() => {});
      }
    }
  };

  const handleRipcord = async () => {
    if (readOnly) {
      handleNext();
      return;
    }
    try {
      await ripcordWord(ex.canonical_key);
      setRipcordConfirm('Marked for urgent review');
      setTimeout(() => setRipcordConfirm(''), 2500);
    } catch {
      // best-effort
    }
  };

  const handleNext = () => {
    setCurrentIndex(i => i + 1);
    setUserAnswer('');
    setSubmitted(false);
    setIsCorrect(false);
    setPrepMenuIdx(null);
    setTimeout(() => inputRef.current?.focus(), 50);
  };

  return (
    <>
      <KeyboardAvoidingView
        style={styles.container}
        behavior={Platform.OS === 'ios' ? 'padding' : 'height'}
      >
        <Text style={styles.progress}>
          Esercizio {currentIndex + 1}/{exercises.length}
        </Text>

        <ScrollView contentContainerStyle={styles.cardContainer} keyboardShouldPersistTaps="always">
          <ExerciseDiagnosticsPanel diagnostics={diagnostics} />
          <Card variant="overlay" padding="lg" style={styles.reviewCard}>
            {isConjugationProduce && !!ex.answer_translation && (
              <ConjugationProduceCue exercise={ex} />
            )}
            {!isConjugationProduce && showTranslationCue && !!ex.answer_translation && (
              <Text style={[styles.produceCue, styles.produceCueStandalone]}>
                “{ex.answer_translation}”
              </Text>
            )}
            <Text style={styles.exerciseLabel}>
              Metti le parole in ordine
              {ex.verb_form_hint ? ' e coniuga il verbo' : ''}:
            </Text>

            <View style={styles.chipRow}>
              {ex.scrambled.map((w, i) => {
                const prepMatch = w.match(/^<prep:(\d+)>$/);
                if (prepMatch) {
                  const idx = prepMatch[1];
                  const isOpen = prepMenuIdx === idx;
                  return (
                    <TouchableOpacity
                      key={i}
                      accessibilityRole="button"
                      accessibilityLabel="Scegli preposizione"
                      style={[
                        styles.chip,
                        styles.prepChip,
                        submitted && styles.chipDisabled,
                        isOpen && styles.prepChipActive,
                      ]}
                      onPress={() => {
                        if (submitted) return;
                        if (isOpen) {
                          setPrepMenuIdx(null);
                        } else {
                          const pd = (ex.preps || {})[idx];
                          if (pd) {
                            const opts = [pd.correct, ...(pd.distractors || [])].filter(Boolean);
                            for (let k = opts.length - 1; k > 0; k--) {
                              const r = Math.floor(Math.random() * (k + 1));
                              [opts[k], opts[r]] = [opts[r], opts[k]];
                            }
                            prepOptionsRef.current = opts;
                          }
                          setPrepMenuIdx(idx);
                        }
                      }}
                      disabled={submitted}
                    >
                      <Text style={styles.prepChipText}>?</Text>
                    </TouchableOpacity>
                  );
                }
                return (
                  <TouchableOpacity
                    key={i}
                    accessibilityRole="button"
                    accessibilityLabel={w}
                    style={[styles.chip, submitted && styles.chipDisabled]}
                    onPress={() => handleChipTap(w)}
                    disabled={submitted}
                  >
                    <Text style={styles.chipText}>{w}</Text>
                  </TouchableOpacity>
                );
              })}
            </View>

            {prepMenuIdx !== null && !submitted && prepOptionsRef.current.length > 0 && (
              <View style={styles.prepSubRow}>
                {prepOptionsRef.current.map((opt, i) => (
                  <TouchableOpacity
                    key={i}
                    accessibilityRole="button"
                    accessibilityLabel={opt}
                    style={styles.prepSubChip}
                    onPress={() => {
                      handleChipTap(opt);
                      setPrepMenuIdx(null);
                    }}
                  >
                    <Text style={styles.prepSubChipText}>{opt}</Text>
                  </TouchableOpacity>
                ))}
              </View>
            )}

            {ex.verb_form_hint && !isConjugationProduce && (
              <Text style={styles.verbHint}>Coniuga: {ex.verb_form_hint}</Text>
            )}

            <TextInput
              ref={inputRef}
              style={styles.answerInput}
              value={userAnswer}
              onChangeText={setUserAnswer}
              onSelectionChange={(e) => { selectionRef.current = e.nativeEvent.selection; }}
              placeholder="Scrivi la frase..."
              autoCapitalize="none"
              autoCorrect={false}
              autoFocus={true}
              editable={!submitted}
              onSubmitEditing={!submitted ? handleSubmit : undefined}
              returnKeyType="done"
              inputAccessoryViewID={
                Platform.OS === 'ios' ? REVIEW_ANSWER_INPUT_ACCESSORY_ID : undefined
              }
              placeholderTextColor={colors.textSubtle}
            />

            {!submitted && (
              <>
                <Button
                  title="Controlla"
                  variant="accent"
                  iconLeft={CheckCircle}
                  onPress={handleSubmit}
                  disabled={!userAnswer.trim()}
                  style={styles.submitButton}
                />
                <Button
                  title={ripcordConfirm || "Forgot this word"}
                  variant="secondary"
                  iconLeft={CircleHelp}
                  iconColor={colors.warning}
                  style={styles.ripcordButton}
                  textStyle={styles.ripcordText}
                  onPress={handleRipcord}
                />
              </>
            )}

            {submitted && (
              <View style={styles.feedbackBlock}>
                {isCorrect ? (
                  <Text style={styles.correctText}>Corretto!</Text>
                ) : (
                  <>
                    <Text style={styles.incorrectText}>Non esatto</Text>
                    <Text style={styles.correctAnswer}>{ex.answer}</Text>
                  </>
                )}
                <Text style={styles.exerciseTranslation}>
                  {ex.answer_translation}
                </Text>
                <Button
                  title={currentIndex + 1 < exercises.length ? 'Prossimo' : 'Risultati'}
                  variant="accent"
                  iconRight={ArrowRight}
                  onPress={handleNext}
                  style={styles.nextButton}
                />
              </View>
            )}
          </Card>
        </ScrollView>
      </KeyboardAvoidingView>
      {Platform.OS === 'ios' && !submitted && (
        <InputAccessoryView nativeID={REVIEW_ANSWER_INPUT_ACCESSORY_ID}>
          <View style={styles.inputAccessory}>
            <Button
              title="Fine"
              accessibilityLabel="Nascondi tastiera"
              variant="ghost"
              size="sm"
              iconLeft={CheckCircle}
              onPress={() => Keyboard.dismiss()}
            />
          </View>
        </InputAccessoryView>
      )}
    </>
  );
}
