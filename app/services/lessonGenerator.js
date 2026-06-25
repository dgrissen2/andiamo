/**
 * API client for server-side lesson generation.
 *
 * See docs/adr/001-lesson-generation-pipeline.md
 */

import { SERVER_PASSCODE } from '../config/server';
import { readServerJson, serverFetch, setServerPasscodeOverride } from './serverApi';

export const MAX_AUDIO_IMPORT_BYTES = 25 * 1024 * 1024;

export const VOICES = [
  { name: 'Genevra', gender: 'F' },
  { name: 'Giusy', gender: 'F' },
  { name: 'Carla', gender: 'F' },
  { name: 'Nora', gender: 'F' },
  { name: 'Alessandra', gender: 'F' },
  { name: 'Danilo', gender: 'M' },
  { name: 'Matteo', gender: 'M' },
  { name: 'Alessandro', gender: 'M' },
  { name: 'Thomas', gender: 'M' },
];

export const DEFAULT_LEVEL_INSTRUCTIONS =
  [
    'B1 citizenship exam level.',
    'Use 2-4 natural syllabus targets per lesson: articles with indefinites/demonstratives, indefinite adjectives/pronouns, comparatives/superlatives, simple and combined pronouns, ci/ne, che/cui/chi, governed prepositions, B1 adverbs, textual connectors, and natural idioms.',
    'Verb targets may include deeper imperfetto uses, passato prossimo with agreement/irregular participles and adverbs between auxiliary and participle, futuro semplice/anterior, trapassato prossimo, condizionale presente, congiuntivo presente/imperfetto, and aspectual verbs.',
    'Keep the dialogue natural for a B1 speaker preparing for exam-ready everyday conversation.',
  ].join(' ');

setServerPasscodeOverride(SERVER_PASSCODE);

export function setServerPasscode(passcode) {
  setServerPasscodeOverride(passcode);
}

export async function requestLessonGeneration({
  topic,
  description = '',
  levelInstructions = DEFAULT_LEVEL_INSTRUCTIONS,
  vocabDays = 0,
  voices = [],
  durationMinutes = 2,
  customContentMode = null,
  customContent = '',
  includeTags = [],
  plidaScenarioCategoryId = null,
}) {
  const body = {
    topic,
    description,
    level_instructions: levelInstructions,
    vocab_days: vocabDays,
    voices,
    duration_minutes: durationMinutes,
    custom_content_mode: customContentMode,
    custom_content: customContent,
    include_tags: includeTags,
  };
  if (plidaScenarioCategoryId) {
    body.plida_scenario_category_id = plidaScenarioCategoryId;
  }

  const resp = await serverFetch('/lessons/generate', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify(body),
  });

  return readServerJson(resp, { fallbackError: `HTTP ${resp.status}` });
}

export async function requestAudioImport({
  audio,
  audioUrl = '',
  title,
  speakerCount = 1,
  sourceLabel = '',
  levelInstructions = DEFAULT_LEVEL_INSTRUCTIONS,
  quizTenses = [],
}) {
  const trimmedAudioUrl = audioUrl?.trim() ?? '';
  if (!audio?.uri && !trimmedAudioUrl) {
    throw new Error('Audio file or podcast link is required');
  }
  if (!title?.trim()) {
    throw new Error('Title is required');
  }
  if (audio?.size && audio.size > MAX_AUDIO_IMPORT_BYTES) {
    throw new Error('Audio file is too large');
  }
  const metadata = {
    title: title.trim(),
    source_url: trimmedAudioUrl,
    speaker_count: speakerCount,
    source_label: sourceLabel,
    level_instructions: levelInstructions,
    quiz_tenses: quizTenses,
    publish_mode: 'original_audio',
    diarization_required: speakerCount !== 1,
  };
  const form = new FormData();
  form.append('metadata', JSON.stringify(metadata));
  if (audio?.uri) {
    form.append('audio', {
      uri: audio.uri,
      name: audio.name || 'audio.mp3',
      type: audio.mimeType || 'audio/mpeg',
    });
  }

  const resp = await serverFetch('/lessons/import-audio', {
    method: 'POST',
    body: form,
  });

  return readServerJson(resp, { fallbackError: `HTTP ${resp.status}` });
}

export async function fetchPlidaScenarioCategories() {
  const resp = await serverFetch('/lessons/plida-scenario-categories');

  return readServerJson(resp, { fallbackError: `HTTP ${resp.status}` });
}

export async function checkJobStatus(jobId, jobKind = 'generate') {
  const path = jobKind === 'import-audio'
    ? `/lessons/import-audio/${jobId}`
    : `/lessons/generate/${jobId}`;
  const resp = await serverFetch(path);

  return readServerJson(resp, { fallbackError: `HTTP ${resp.status}` });
}
