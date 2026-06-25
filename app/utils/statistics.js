// Statistics aggregation utilities

export function computeStreak(sessions) {
  const focusDays = new Set();
  for (const s of sessions) {
    if (s.phase === 'focus' && s.completed) {
      const d = new Date(s.start_time);
      focusDays.add(`${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`);
    }
  }

  let streak = 0;
  const today = new Date();
  let check = new Date(today);

  // Check today first
  const todayKey = `${check.getFullYear()}-${check.getMonth()}-${check.getDate()}`;
  if (focusDays.has(todayKey)) streak++;

  // Walk backward
  check.setDate(check.getDate() - 1);
  while (true) {
    const key = `${check.getFullYear()}-${check.getMonth()}-${check.getDate()}`;
    if (!focusDays.has(key)) break;
    streak++;
    check.setDate(check.getDate() - 1);
  }

  return streak;
}

export function hasSessionOnDate(sessions, date) {
  const dayStart = new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime();
  const dayEnd = dayStart + 86400000;
  return sessions.some(
    (s) => s.phase === 'focus' && s.completed && s.start_time >= dayStart && s.start_time < dayEnd
  );
}

export function focusMinutesOnDate(sessions, date) {
  const dayStart = new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime();
  const dayEnd = dayStart + 86400000;
  return sessions
    .filter(
      (s) => s.phase === 'focus' && s.completed && s.start_time >= dayStart && s.start_time < dayEnd
    )
    .reduce((a, s) => a + s.duration_seconds, 0) / 60;
}

export function totalFocusTime(sessions) {
  return sessions
    .filter((s) => s.phase === 'focus' && s.completed)
    .reduce((a, s) => a + s.duration_seconds, 0);
}

export function totalBreakTime(sessions) {
  return sessions
    .filter((s) => (s.phase === 'shortBreak' || s.phase === 'longBreak') && s.completed)
    .reduce((a, s) => a + s.duration_seconds, 0);
}

export function totalFocusSessions(sessions) {
  return sessions.filter((s) => s.phase === 'focus' && s.completed).length;
}

export function taskBreakdown(sessions) {
  const focus = sessions.filter((s) => s.phase === 'focus' && s.completed);
  const grouped = {};
  for (const s of focus) {
    const name = s.task_name || 'Untitled';
    grouped[name] = (grouped[name] || 0) + s.duration_seconds;
  }
  return Object.entries(grouped)
    .map(([name, secs]) => ({ name, minutes: Math.round(secs / 60) }))
    .sort((a, b) => b.minutes - a.minutes);
}

export function formatDuration(seconds) {
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  if (h > 0) return `${h}h ${m}m`;
  return `${m}m`;
}

export function intensityLevel(totalMinutes) {
  if (totalMinutes === 0) return 0;
  if (totalMinutes <= 15) return 1;
  if (totalMinutes <= 30) return 2;
  if (totalMinutes <= 60) return 3;
  if (totalMinutes <= 120) return 4;
  return 5;
}
