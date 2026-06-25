import { useState, useCallback, useRef } from 'react';

const SPEECH_UNAVAILABLE_MESSAGE = 'Voice input is unavailable in this app build';

let ExpoSpeechRecognitionModule = null;
let useSpeechRecognitionEvent = () => {};

try {
  const speechRecognition = require('@jamsch/expo-speech-recognition');
  ExpoSpeechRecognitionModule = speechRecognition.ExpoSpeechRecognitionModule || null;
  useSpeechRecognitionEvent = speechRecognition.useSpeechRecognitionEvent || useSpeechRecognitionEvent;
} catch {
  // Expo Go does not include the native ExpoSpeechRecognition module.
}

export default function useItalianSpeechInput({
  onResult,
  onFinal,
  submitOnFinal = true,
  continuous = false,
  restartOnEnd = false,
  iosTaskHint = 'confirmation',
  androidLanguageModel = 'web_search',
} = {}) {
  const [transcript, setTranscript] = useState('');
  const [isListening, setIsListening] = useState(false);
  const [error, setError] = useState(null);
  const transcriptRef = useRef('');
  const finalChunksRef = useRef([]);
  const shouldListenRef = useRef(false);
  const stopRequestedRef = useRef(false);
  const restartTimerRef = useRef(null);
  const onResultRef = useRef(onResult);
  const onFinalRef = useRef(onFinal);
  onResultRef.current = onResult;
  onFinalRef.current = onFinal;

  const startNativeRecognition = useCallback(() => {
    if (!ExpoSpeechRecognitionModule) {
      setError(SPEECH_UNAVAILABLE_MESSAGE);
      return;
    }
    ExpoSpeechRecognitionModule.start({
      lang: 'it-IT',
      interimResults: true,
      continuous,
      addsPunctuation: false,
      iosTaskHint,
      androidIntentOptions: {
        EXTRA_LANGUAGE_MODEL: androidLanguageModel,
      },
    });
  }, [continuous, iosTaskHint, androidLanguageModel]);

  useSpeechRecognitionEvent('start', () => {
    setIsListening(true);
    setError(null);
  });

  useSpeechRecognitionEvent('end', () => {
    setIsListening(false);
    if (restartOnEnd && shouldListenRef.current && !stopRequestedRef.current) {
      if (restartTimerRef.current) clearTimeout(restartTimerRef.current);
      restartTimerRef.current = setTimeout(() => {
        if (shouldListenRef.current && !stopRequestedRef.current) {
          startNativeRecognition();
        }
      }, 250);
    }
  });

  useSpeechRecognitionEvent('result', (event) => {
    const text = event.results[0]?.transcript || '';
    const nextText = submitOnFinal
      ? text
      : _mergeManualTranscript(finalChunksRef.current, text, event.isFinal);
    transcriptRef.current = nextText;
    setTranscript(nextText);
    onResultRef.current?.(nextText, event.isFinal);
    if (submitOnFinal && event.isFinal) {
      onFinalRef.current?.(text.trim());
    }
  });

  useSpeechRecognitionEvent('error', (event) => {
    setIsListening(false);
    if (event.error !== 'no-speech') {
      setError(event.message || event.error);
    }
  });

  const start = useCallback(async () => {
    if (!ExpoSpeechRecognitionModule) {
      setError(SPEECH_UNAVAILABLE_MESSAGE);
      return false;
    }
    const perm = await ExpoSpeechRecognitionModule.requestPermissionsAsync();
    if (!perm.granted) {
      setError('Microphone permission required');
      return false;
    }
    if (restartTimerRef.current) clearTimeout(restartTimerRef.current);
    shouldListenRef.current = true;
    stopRequestedRef.current = false;
    finalChunksRef.current = [];
    transcriptRef.current = '';
    setTranscript('');
    setError(null);
    startNativeRecognition();
    return true;
  }, [startNativeRecognition]);

  const stop = useCallback(() => {
    shouldListenRef.current = false;
    stopRequestedRef.current = true;
    if (restartTimerRef.current) clearTimeout(restartTimerRef.current);
    setIsListening(false);
    ExpoSpeechRecognitionModule?.stop?.();
    return transcriptRef.current;
  }, []);

  const toggle = useCallback(async () => {
    if (isListening) {
      stop();
    } else {
      await start();
    }
  }, [isListening, start, stop]);

  const reset = useCallback(() => {
    shouldListenRef.current = false;
    stopRequestedRef.current = false;
    if (restartTimerRef.current) clearTimeout(restartTimerRef.current);
    finalChunksRef.current = [];
    transcriptRef.current = '';
    setTranscript('');
    setError(null);
  }, []);

  const getTranscript = useCallback(() => transcriptRef.current, []);

  return { transcript, isListening, error, start, stop, toggle, reset, getTranscript };
}

function _mergeManualTranscript(finalChunks, text, isFinal) {
  const clean = (text || '').trim();
  const existing = finalChunks.join(' ').trim();
  if (!clean) return existing;

  if (isFinal) {
    if (!existing) {
      finalChunks.splice(0, finalChunks.length, clean);
    } else if (clean.startsWith(existing)) {
      finalChunks.splice(0, finalChunks.length, clean);
    } else if (!existing.endsWith(clean)) {
      finalChunks.push(clean);
    }
    return finalChunks.join(' ').trim();
  }

  if (!existing || clean.startsWith(existing)) {
    return clean;
  }
  return `${existing} ${clean}`.trim();
}
