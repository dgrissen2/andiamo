import { createAudioPlayer, setAudioModeAsync } from 'expo-audio';
import { logWarning } from './analytics';

let tickingPlayer = null;
let alarmPlayer = null;
let audioModeConfigured = false;

async function ensureAudioMode() {
  if (audioModeConfigured) return;
  await setAudioModeAsync({
    playsInSilentMode: true,
  });
  audioModeConfigured = true;
}

export async function startTicking() {
  try {
    await stopTicking();
    await ensureAudioMode();
    tickingPlayer = createAudioPlayer(require('../assets/sounds/tick.mp3'));
    tickingPlayer.loop = true;
    tickingPlayer.volume = 0.3;
    tickingPlayer.play();
  } catch (e) {
    // Ticking sound is optional - don't crash if file missing
    logWarning('Ticking sound unavailable: ' + e.message);
  }
}

export async function stopTicking() {
  if (tickingPlayer) {
    try {
      tickingPlayer.pause();
      tickingPlayer.release();
    } catch {
      // ignore cleanup errors
    }
    tickingPlayer = null;
  }
}

export async function playAlarm() {
  try {
    if (alarmPlayer) {
      alarmPlayer.release();
      alarmPlayer = null;
    }
    await ensureAudioMode();
    alarmPlayer = createAudioPlayer(require('../assets/sounds/alarm.mp3'));
    alarmPlayer.volume = 1.0;
    alarmPlayer.play();
  } catch (e) {
    logWarning('Alarm sound unavailable: ' + e.message);
  }
}
