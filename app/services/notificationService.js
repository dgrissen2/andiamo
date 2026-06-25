import * as Notifications from 'expo-notifications';

const PHASE_MESSAGES = {
  focus: { title: 'Focus Session Complete!', body: 'Time for a break. You\'ve earned it!' },
  shortBreak: { title: 'Break Over', body: 'Ready to focus again?' },
  longBreak: { title: 'Long Break Complete', body: 'Feeling refreshed? Let\'s get back to work!' },
};

export async function requestNotificationPermission() {
  const { status } = await Notifications.requestPermissionsAsync();
  return status === 'granted';
}

export async function scheduleTimerNotification(timerState) {
  if (!timerState.targetEndTime) return;
  const secondsUntil = Math.round((timerState.targetEndTime - Date.now()) / 1000);
  if (secondsUntil <= 0) return;

  const msg = PHASE_MESSAGES[timerState.phase] || PHASE_MESSAGES.focus;

  await Notifications.scheduleNotificationAsync({
    content: {
      title: msg.title,
      body: msg.body,
      sound: 'default',
    },
    trigger: { seconds: secondsUntil, type: Notifications.SchedulableTriggerInputTypes.TIME_INTERVAL },
    identifier: 'timer-completion',
  });
}

export async function fireTransitionNotification(phase) {
  const msg = PHASE_MESSAGES[phase] || PHASE_MESSAGES.focus;
  await Notifications.scheduleNotificationAsync({
    content: {
      title: msg.title,
      body: msg.body,
      sound: 'default',
    },
    trigger: null,
  }).catch(() => {});
}

export async function cancelTimerNotification() {
  await Notifications.cancelScheduledNotificationAsync('timer-completion').catch(() => {});
}
