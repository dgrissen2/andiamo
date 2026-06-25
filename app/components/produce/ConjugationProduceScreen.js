import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ActivityIndicator,
  Keyboard,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import { Button, Card, EmptyState } from '../ui';
import { colors, radii, spacing, typography } from '../../theme/tokens';
import { getConjugationProduce } from '../../services/productionService';
import { useReviewSettings } from '../../contexts/ReviewSettingsContext';
import { CONJUGATION_PRODUCE_TENSES } from '../../utils/tenseOptions';

const UNSUPPORTED_TENSES_MESSAGE =
  'Turn on presente, passato prossimo, imperfetto, futuro semplice, ' +
  'trapassato prossimo, or condizionale presente for this drill.';

function flattenCards(body) {
  const out = [];
  for (const v of body?.verbs || []) {
    for (const c of v.cards || []) out.push(c);
  }
  return out;
}

function normalizeAnswer(value) {
  return String(value || '')
    .normalize('NFC')
    .trim()
    .toLocaleLowerCase('it-IT')
    .replace(/[.!?,;:"“”]/g, '')
    .replace(/[’ʼ]/g, "'")
    .replace(/\s+/g, ' ');
}

function stripAccents(value) {
  return normalizeAnswer(value).normalize('NFD').replace(/[\u0300-\u036f]/g, '');
}

function acceptedForms(card) {
  return [...new Set([card.expected, ...(card.accepted_forms || [])].filter(Boolean))];
}

function normalizeCueText(value) {
  return String(value || '')
    .trim()
    .replace(/\s*[·•]\s*/g, ' · ')
    .replace(/\s+/g, ' ');
}

function formatEnglishCue(value, grammarCue) {
  let text = normalizeCueText(String(value || '').replace(/^["“”]+|["“”]+$/g, ''));
  const cuePrefix = `${normalizeCueText(grammarCue)} · `;
  if (text.toLocaleLowerCase('it-IT').startsWith(cuePrefix.toLocaleLowerCase('it-IT'))) {
    text = text.slice(cuePrefix.length).trim();
  }
  return text ? `"${text}"` : '';
}

function sentenceParts(card) {
  const answer = String(card?.answer || '');
  const expected = String(card?.expected || card?.conjugated_verb || '');
  if (!answer || !expected) {
    return { before: `${card?.subject || ''} `, after: '' };
  }
  const idx = answer.toLocaleLowerCase('it-IT').indexOf(expected.toLocaleLowerCase('it-IT'));
  if (idx < 0) {
    return { before: `${card?.subject || ''} `, after: '' };
  }
  return {
    before: answer.slice(0, idx),
    after: answer.slice(idx + expected.length),
  };
}

function SentenceBlank({ card }) {
  const parts = sentenceParts(card);
  return (
    <Text style={styles.sentence}>
      {parts.before}
      <Text style={styles.blank}>_____</Text>
      {parts.after}
    </Text>
  );
}

function ConjugationDrill({ cards, onFinished }) {
  const [index, setIndex] = useState(0);
  const [answer, setAnswer] = useState('');
  const [checked, setChecked] = useState(false);
  const [isCorrect, setIsCorrect] = useState(false);
  const [feedback, setFeedback] = useState('');
  const [score, setScore] = useState(0);
  const inputRef = useRef(null);

  useEffect(() => {
    setIndex(0);
    setAnswer('');
    setChecked(false);
    setIsCorrect(false);
    setFeedback('');
    setScore(0);
  }, [cards]);

  const card = cards[index];
  const progress = cards.length ? `${Math.min(index + 1, cards.length)}/${cards.length}` : '0/0';

  const expectedForms = useMemo(() => acceptedForms(card || {}), [card]);

  const checkAnswer = useCallback(() => {
    const submitted = normalizeAnswer(answer);
    if (!submitted || !card) return;
    Keyboard.dismiss();
    const normalizedForms = expectedForms.map(normalizeAnswer);
    const exact = normalizedForms.includes(submitted);
    const accentOnly = !exact && normalizedForms.some((form) => (
      stripAccents(form) === stripAccents(submitted)
    ));
    setChecked(true);
    setIsCorrect(exact);
    setFeedback(accentOnly ? `Accent: ${card.expected}` : card.expected || '');
    if (exact) setScore((value) => value + 1);
  }, [answer, card, expectedForms]);

  const nextCard = useCallback(() => {
    if (index >= cards.length - 1) {
      setIndex(cards.length);
      return;
    }
    setIndex((value) => value + 1);
    setAnswer('');
    setChecked(false);
    setIsCorrect(false);
    setFeedback('');
    setTimeout(() => inputRef.current?.focus(), 50);
  }, [cards.length, index]);

  if (!card) {
    return (
      <View style={styles.center}>
        <EmptyState
          title={`${score}/${cards.length}`}
          message="forms completed"
          action={<Button title="Fine" variant="accent" onPress={onFinished} />}
        />
      </View>
    );
  }

  const grammarCue = [
    card.infinitive || card.word || 'verb',
    card.tense || 'tense',
    card.person || 'person',
  ].filter(Boolean).join(' · ');
  const englishCue = formatEnglishCue(card.answer_translation, grammarCue);

  return (
    <ScrollView
      contentContainerStyle={styles.drillContent}
      keyboardShouldPersistTaps="handled"
    >
      <Text style={styles.progress}>{progress}</Text>
      <Card variant="overlay" padding="lg" style={styles.card}>
        <Text style={styles.metaCue}>{grammarCue}</Text>
        <SentenceBlank card={card} />
        {!!englishCue && (
          <Text style={styles.meaning}>{englishCue}</Text>
        )}
        <TextInput
          ref={inputRef}
          autoCapitalize="none"
          autoCorrect={false}
          autoFocus
          editable={!checked}
          onChangeText={setAnswer}
          onSubmitEditing={checked ? nextCard : checkAnswer}
          placeholder="Scrivi solo il verbo..."
          placeholderTextColor={colors.textSubtle}
          returnKeyType={checked ? 'next' : 'done'}
          style={styles.input}
          value={answer}
        />
        {checked && (
          <Text style={[
            styles.feedback,
            isCorrect ? styles.feedbackCorrect : styles.feedbackWrong,
          ]}
          >
            {feedback}
          </Text>
        )}
        {!checked ? (
          <Button
            disabled={!answer.trim()}
            fullWidth
            onPress={checkAnswer}
            title="Check"
            variant="accent"
          />
        ) : (
          <Button
            fullWidth
            onPress={nextCard}
            title={index >= cards.length - 1 ? 'Finish' : 'Next'}
            variant="accent"
          />
        )}
      </Card>
    </ScrollView>
  );
}

// Conjugation PRODUCE uses the same endpoint and card contract as the hosted
// /conjugation web app: compact cue + sentence blank + typed verb form.
export default function ConjugationProduceScreen({ tenses, verbCount = 8, onExit }) {
  const {
    tenses: settingsTenses,
    b1Priorities,
    settingsReady,
  } = useReviewSettings();
  const usingPropTenses = Array.isArray(tenses) && tenses.length > 0;
  const effectiveTenses = usingPropTenses ? tenses : settingsTenses || [];
  const supportedTenses = effectiveTenses.filter((tense) => (
    CONJUGATION_PRODUCE_TENSES.includes(tense)
  ));
  const tensesKey = supportedTenses.join('|');
  const activeB1Priorities = Array.isArray(b1Priorities) ? b1Priorities : [];
  const b1PrioritiesKey = activeB1Priorities.join('|');

  const [phase, setPhase] = useState('loading'); // loading | drill | empty
  const [cards, setCards] = useState([]);
  const [error, setError] = useState(null);
  const reqIdRef = useRef(0);

  const load = useCallback(async () => {
    const myId = ++reqIdRef.current;
    setPhase('loading');
    setError(null);
    try {
      const tlist = tensesKey ? tensesKey.split('|') : [];
      const body = await getConjugationProduce({
        tenses: tlist,
        verbCount,
        b1Priorities: activeB1Priorities,
      });
      if (myId !== reqIdRef.current) return;
      const queue = flattenCards(body);
      setCards(queue);
      setPhase(queue.length ? 'drill' : 'empty');
    } catch (e) {
      if (myId !== reqIdRef.current) return;
      setError(e);
      setPhase('empty');
    }
  }, [b1PrioritiesKey, tensesKey, verbCount]);

  useEffect(() => {
    if (!(usingPropTenses || settingsReady)) return;
    if (!supportedTenses.length) {
      reqIdRef.current += 1;
      setCards([]);
      setError({ code: 'unsupported_tenses' });
      setPhase('empty');
      return;
    }
    load();
  }, [load, settingsReady, supportedTenses.length, usingPropTenses]);

  if (phase === 'loading') {
    return (
      <View style={styles.center}>
        <ActivityIndicator color={colors.accent} />
        <Text style={styles.subtitle}>Preparing your conjugation drill...</Text>
      </View>
    );
  }

  if (phase === 'empty') {
    const msg = error
      ? error.code === 'budget'
        ? 'Daily AI limit reached - try again tomorrow.'
        : error.code === 'invalid_tenses'
          ? 'Turn on 2-5 tenses in Review Settings to practice conjugation.'
          : error.code === 'unsupported_tenses'
            ? UNSUPPORTED_TENSES_MESSAGE
            : 'Could not load the conjugation drill. Please try again.'
      : 'No verbs are due for conjugation practice right now.';
    return (
      <View style={styles.center}>
        <EmptyState
          title="Nothing to conjugate"
          message={msg}
          action={<Button title="Retry" variant="accent" onPress={load} />}
        />
      </View>
    );
  }

  return <ConjugationDrill cards={cards} onFinished={onExit || load} />;
}

const styles = StyleSheet.create({
  center: {
    alignItems: 'center',
    flex: 1,
    gap: spacing[4],
    justifyContent: 'center',
    padding: spacing[6],
  },
  drillContent: {
    backgroundColor: colors.background,
    flexGrow: 1,
    gap: spacing[4],
    padding: spacing[5],
  },
  progress: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.sm,
    textAlign: 'center',
  },
  card: {
    gap: spacing[5],
  },
  sentence: {
    color: colors.text,
    fontFamily: typography.fontFamily.serif,
    fontSize: typography.size['2xl'],
    lineHeight: Math.round(typography.size['2xl'] * typography.lineHeight.normal),
    textAlign: 'center',
  },
  blank: {
    color: colors.accent,
    fontFamily: typography.fontFamily.sans,
    fontWeight: typography.weight.bold,
  },
  metaCue: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.base,
    textAlign: 'center',
  },
  meaning: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.base,
    textAlign: 'center',
  },
  input: {
    backgroundColor: colors.surface,
    borderColor: colors.border,
    borderRadius: radii.md,
    borderWidth: 1,
    color: colors.text,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.lg,
    padding: spacing[4],
  },
  feedback: {
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.lg,
    fontWeight: typography.weight.semibold,
    textAlign: 'center',
  },
  feedbackCorrect: {
    color: colors.success,
  },
  feedbackWrong: {
    color: colors.danger,
  },
  subtitle: {
    color: colors.textMuted,
    fontFamily: typography.fontFamily.sans,
    fontSize: typography.size.base,
    textAlign: 'center',
  },
});
