import { useState } from 'react';
import { Alert } from 'react-native';
import * as DocumentPicker from 'expo-document-picker';
import { MAX_AUDIO_IMPORT_BYTES } from '../../services/lessonGenerator';
import { logError } from '../../services/analytics';

export const IMPORT_SOURCE_MODES = {
  FILE: 'file',
  LINK: 'link',
};
export const IMPORT_SPEAKER_COUNTS = [1, 2, 3];

const AUDIO_IMPORT_ERROR = 'Audio import failed. Please try again.';
const SAFE_IMPORT_ERRORS = new Set([
  'Audio file is required',
  'Audio file or podcast link is required',
  'Audio file is too large',
  'Title is required',
  'audio file is too large',
  'audio is too large after normalization',
  'audio is too long for import',
  'audio normalization timed out',
  'transcription is not configured',
  'transcription returned no Italian text',
  'podcast link did not point to audio',
  'podcast link has too many redirects',
  'podcast link host is not allowed',
  'podcast link is not reachable',
  'podcast link is too large',
  'podcast link must be an http or https URL',
  'unsupported audio content type',
  'unsupported audio file type',
  'unsupported or unreadable audio file',
  'Speaker separation is not configured yet. Import as one voice for now.',
]);

export function safeImportErrorMessage(err) {
  const message = err?.message || AUDIO_IMPORT_ERROR;
  if (/\/(?:Users|data|app|tmp|var|home|workspace)\//.test(message)) {
    return AUDIO_IMPORT_ERROR;
  }
  return SAFE_IMPORT_ERRORS.has(message) ? message : AUDIO_IMPORT_ERROR;
}

export function useAudioImportWorkflow() {
  const [importSourceMode, setImportSourceMode] = useState(IMPORT_SOURCE_MODES.FILE);
  const [importAudio, setImportAudio] = useState(null);
  const [importAudioUrl, setImportAudioUrl] = useState('');
  const [importTitle, setImportTitle] = useState('');
  const [importSourceLabel, setImportSourceLabel] = useState('');
  const [importSpeakerCount, setImportSpeakerCount] = useState(1);

  async function handlePickAudio() {
    try {
      const result = await DocumentPicker.getDocumentAsync({
        type: ['audio/*', 'video/mp4'],
        copyToCacheDirectory: true,
        multiple: false,
      });
      if (result.canceled) return;
      const asset = result.assets?.[0] || result;
      if (!asset?.uri) return;
      if (asset.size && asset.size > MAX_AUDIO_IMPORT_BYTES) {
        Alert.alert('Import Failed', 'Audio file is too large');
        return;
      }
      setImportAudio(asset);
      if (!importTitle.trim() && asset.name) {
        setImportTitle(asset.name.replace(/\.[^.]+$/, ''));
      }
    } catch (err) {
      logError(err, { context: 'audio_import_picker' });
      Alert.alert('Import Failed', AUDIO_IMPORT_ERROR);
    }
  }

  function validateImportRequest() {
    if (importSourceMode === IMPORT_SOURCE_MODES.FILE && !importAudio) {
      return { title: 'Audio Required', message: 'Please choose an audio file.' };
    }
    if (importSourceMode === IMPORT_SOURCE_MODES.LINK && !importAudioUrl.trim()) {
      return { title: 'Link Required', message: 'Please paste a podcast or audio link.' };
    }
    if (!importTitle.trim()) {
      return { title: 'Title Required', message: 'Please enter a lesson title.' };
    }
    return null;
  }

  function isImportUnavailable() {
    return (
      !importTitle.trim()
      || (
        importSourceMode === IMPORT_SOURCE_MODES.FILE
          ? !importAudio
          : !importAudioUrl.trim()
      )
    );
  }

  function buildAudioImportRequest({ levelInstructions, quizTenses }) {
    return {
      audio: importSourceMode === IMPORT_SOURCE_MODES.FILE ? importAudio : null,
      audioUrl: importSourceMode === IMPORT_SOURCE_MODES.LINK ? importAudioUrl.trim() : '',
      title: importTitle.trim(),
      sourceLabel: importSourceLabel.trim(),
      speakerCount: importSpeakerCount,
      levelInstructions: levelInstructions.trim(),
      quizTenses,
    };
  }

  return {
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
  };
}
