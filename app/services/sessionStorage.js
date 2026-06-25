import * as SQLite from 'expo-sqlite';

let db = null;

async function getDb() {
  if (!db) {
    db = await SQLite.openDatabaseAsync('focus_sessions.db');
    await db.execAsync(`
      CREATE TABLE IF NOT EXISTS sessions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        start_time INTEGER NOT NULL,
        end_time INTEGER NOT NULL,
        duration_seconds INTEGER NOT NULL,
        phase TEXT NOT NULL,
        completed INTEGER NOT NULL DEFAULT 1,
        task_name TEXT NOT NULL DEFAULT ''
      );
    `);
  }
  return db;
}

export async function saveSession({ startTime, endTime, durationSeconds, phase, completed, taskName }) {
  const database = await getDb();
  await database.runAsync(
    'INSERT INTO sessions (start_time, end_time, duration_seconds, phase, completed, task_name) VALUES (?, ?, ?, ?, ?, ?)',
    [startTime, endTime, durationSeconds, phase, completed ? 1 : 0, taskName || '']
  );
}

export async function getSessionsForDate(dateMs) {
  const database = await getDb();
  const d = new Date(dateMs);
  const startOfDay = new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const endOfDay = startOfDay + 86400000;
  return database.getAllAsync(
    'SELECT * FROM sessions WHERE start_time >= ? AND start_time < ? ORDER BY start_time',
    [startOfDay, endOfDay]
  );
}

export async function getSessionsInRange(startMs, endMs) {
  const database = await getDb();
  return database.getAllAsync(
    'SELECT * FROM sessions WHERE start_time >= ? AND start_time < ? ORDER BY start_time',
    [startMs, endMs]
  );
}

export async function getAllSessions() {
  const database = await getDb();
  return database.getAllAsync('SELECT * FROM sessions ORDER BY start_time');
}

export async function getUniqueTaskNames() {
  const database = await getDb();
  const rows = await database.getAllAsync(
    "SELECT DISTINCT task_name FROM sessions WHERE task_name != '' ORDER BY task_name"
  );
  return rows.map((r) => r.task_name);
}

export async function exportSessionsJSON() {
  const sessions = await getAllSessions();
  const focusSessions = sessions.filter((s) => s.phase === 'focus' && s.completed);
  return JSON.stringify({
    exportDate: new Date().toISOString(),
    totalSessions: focusSessions.length,
    totalFocusMinutes: Math.round(focusSessions.reduce((a, s) => a + s.duration_seconds, 0) / 60),
    sessions: sessions.map((s) => ({
      id: s.id,
      startTime: new Date(s.start_time).toISOString(),
      endTime: new Date(s.end_time).toISOString(),
      durationSeconds: s.duration_seconds,
      phase: s.phase,
      completed: !!s.completed,
      taskName: s.task_name,
    })),
  }, null, 2);
}

export async function exportSessionsCSV() {
  const sessions = await getAllSessions();
  let csv = 'id,startTime,endTime,durationSeconds,durationMinutes,phase,completed,taskName\n';
  for (const s of sessions) {
    const escaped = `"${(s.task_name || '').replace(/"/g, '""')}"`;
    csv += [
      s.id,
      new Date(s.start_time).toISOString(),
      new Date(s.end_time).toISOString(),
      s.duration_seconds,
      Math.round(s.duration_seconds / 60),
      s.phase,
      !!s.completed,
      escaped,
    ].join(',') + '\n';
  }
  return csv;
}
