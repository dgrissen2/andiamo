const API_BASE_STORAGE_KEY = "conjugation_api_base";
const DEFAULT_REMOTE_API_BASE = "http://localhost:8080";
const AUTH = window.AndiamoAuth;

const TENSES = [
  { id: "presente", label: "presente" },
  { id: "passato-prossimo", label: "passato prossimo" },
  { id: "imperfetto", label: "imperfetto" },
  { id: "futuro-semplice", label: "futuro semplice" },
  { id: "condizionale-presente", label: "condizionale presente" },
  { id: "trapassato-prossimo", label: "trapassato prossimo" },
];

const PERSONS = [
  { id: "io", label: "io" },
  { id: "tu", label: "tu" },
  { id: "lui-lei", label: "lui/lei" },
  { id: "noi", label: "noi" },
  { id: "voi", label: "voi" },
  { id: "loro", label: "loro" },
];

const B1_PRIORITIES = [
  { id: "B1_CORE", label: "B1 Core" },
  { id: "B1_PLUS", label: "B1 Plus" },
  { id: "B1_NA", label: "B1 NA" },
];

const state = {
  activeTenses: new Set(TENSES.map((tense) => tense.id)),
  activePersons: new Set(PERSONS.map((person) => person.id)),
  activePriorities: new Set(["B1_CORE", "B1_PLUS"]),
  attempts: 0,
  correct: 0,
  streak: 0,
  best: 0,
  current: null,
  deck: [],
  previous: [],
  history: [],
  checked: false,
  lastSubmitted: "",
  loading: false,
  passcode: "",
  seed: Date.now(),
  lastEmptyMessage: "No cards match the current filters.",
};

let authBootstrapTimer = null;
let autoAdvanceTimer = null;

const els = {
  appShell: document.getElementById("app-shell"),
  authGate: document.getElementById("auth-gate"),
  authGateTitle: document.getElementById("auth-gate-title"),
  authGateMessage: document.getElementById("auth-gate-message"),
  answerForm: document.getElementById("answer-form"),
  answerInput: document.getElementById("answer-input"),
  backButton: document.getElementById("back-button"),
  checkButton: document.getElementById("check-button"),
  nextButton: document.getElementById("next-button"),
  resetButton: document.getElementById("reset-button"),
  sentenceText: document.getElementById("sentence-text"),
  tenseChip: document.getElementById("tense-chip"),
  personChip: document.getElementById("person-chip"),
  infinitiveChip: document.getElementById("infinitive-chip"),
  feedback: document.getElementById("feedback"),
  focusWordList: document.getElementById("focus-word-list"),
  tenseControls: document.getElementById("tense-controls"),
  personControls: document.getElementById("person-controls"),
  patternList: document.getElementById("pattern-list"),
  historyList: document.getElementById("history-list"),
  streakValue: document.getElementById("streak-value"),
  bestValue: document.getElementById("best-value"),
  accuracyValue: document.getElementById("accuracy-value"),
  attemptsValue: document.getElementById("attempts-value"),
  deckValue: document.getElementById("deck-value"),
};
const authElements = {
  appShell: els.appShell,
  authGate: els.authGate,
  titleEl: els.authGateTitle,
  messageEl: els.authGateMessage,
};

const apiBase = resolveApiBase();

function stripTrailingSlash(url) {
  return (url || "").replace(/\/+$/, "");
}

function resolveApiBase() {
  const params = new URLSearchParams(window.location.search);
  const origin = stripTrailingSlash(window.location.origin);
  const queryOverride = AUTH.resolveApiBaseOverride(params.get("api"), {
    pageOrigin: origin,
    allowedBases: [DEFAULT_REMOTE_API_BASE],
  });
  if (queryOverride.accepted) {
    localStorage.setItem(API_BASE_STORAGE_KEY, queryOverride.base);
    return queryOverride.base;
  }
  if (params.get("api")) {
    console.warn("Ignoring unsafe Andiamo API override.");
  }

  if (window.location.protocol === "file:") {
    const fileStoredOverride = AUTH.resolveApiBaseOverride(
      localStorage.getItem(API_BASE_STORAGE_KEY) || "",
      { pageOrigin: origin, allowedBases: [DEFAULT_REMOTE_API_BASE] },
    );
    return fileStoredOverride.accepted ? fileStoredOverride.base : DEFAULT_REMOTE_API_BASE;
  }
  const storedOverride = AUTH.resolveApiBaseOverride(
    localStorage.getItem(API_BASE_STORAGE_KEY) || "",
    { pageOrigin: origin, allowedBases: [DEFAULT_REMOTE_API_BASE] },
  );
  return storedOverride.accepted ? storedOverride.base : origin;
}

function apiUrl(path) {
  return `${apiBase}${path}`;
}

function escapeHtml(value) {
  const div = document.createElement("div");
  div.textContent = String(value || "");
  return div.innerHTML;
}

function setAuthStatus(message, mode = "") {
  els.authGateMessage.textContent = message;
  if (mode) {
    els.authGateMessage.dataset.state = mode;
  } else {
    delete els.authGateMessage.dataset.state;
  }
}

function showAuthErrorPage(title, message, mode = "error") {
  state.current = null;
  state.deck = [];
  state.previous = [];
  state.lastSubmitted = "";
  clearAutoAdvanceTimer();
  AUTH.showAuthGate(authElements, title, message, mode);
  setAuthStatus(message, mode);
  els.answerInput.value = "";
  els.answerInput.disabled = true;
  els.checkButton.disabled = true;
  updateNavigationButtons();
}

function hideAuthErrorPage() {
  AUTH.showAppShell(authElements);
}

function clearAuthBootstrapTimer() {
  if (authBootstrapTimer) {
    window.clearTimeout(authBootstrapTimer);
    authBootstrapTimer = null;
  }
}

function clearAutoAdvanceTimer() {
  if (autoAdvanceTimer) {
    window.clearTimeout(autoAdvanceTimer);
    autoAdvanceTimer = null;
  }
}

function updateNavigationButtons() {
  els.backButton.disabled = state.loading || state.previous.length === 0;
  els.nextButton.disabled = state.loading || !state.current;
}

function scheduleMissingPasscodeNotice() {
  clearAuthBootstrapTimer();
  authBootstrapTimer = window.setTimeout(() => {
    if (state.passcode) return;
    showAuthErrorPage(AUTH.COPY.unavailableTitle, AUTH.COPY.unavailableMessage, "warning");
  }, AUTH.BOOTSTRAP_TIMEOUT_MS);
}

function clearStoredPasscode() {
  AUTH.clearStoredPasscodes();
  state.passcode = "";
}

function loadPasscode({ source = "browser" } = {}) {
  const previous = state.passcode;
  state.passcode = AUTH.loadStoredPasscode();
  if (state.passcode) {
    clearAuthBootstrapTimer();
    hideAuthErrorPage();
    setAuthStatus(
      source === "extension"
        ? "Server passcode loaded from the Chrome extension."
        : "Server passcode saved in this browser.",
      "success",
    );
  } else {
    showAuthErrorPage(
      AUTH.COPY.checkingTitle,
      AUTH.COPY.checkingMessage,
      "warning",
    );
    scheduleMissingPasscodeNotice();
  }
  return previous !== state.passcode;
}

function selectedTenseLabels() {
  return TENSES
    .filter((tense) => state.activeTenses.has(tense.id))
    .map((tense) => tense.label);
}

function selectedPersonLabels() {
  return PERSONS
    .filter((person) => state.activePersons.has(person.id))
    .map((person) => person.label);
}

function selectedPriorities() {
  return B1_PRIORITIES
    .filter((priority) => state.activePriorities.has(priority.id))
    .map((priority) => priority.id);
}

function normalizeAnswer(value) {
  return String(value || "")
    .normalize("NFC")
    .trim()
    .toLocaleLowerCase("it-IT")
    .replace(/[.!?,;:"“”]/g, "")
    .replace(/[’ʼ]/g, "'")
    .replace(/\s+/g, " ");
}

function stripAccents(value) {
  return normalizeAnswer(value).normalize("NFD").replace(/\p{Diacritic}/gu, "");
}

function cardAcceptedForms(card) {
  return [...new Set([card.expected, ...(card.accepted_forms || [])].filter(Boolean))];
}

function flattenCards(body) {
  const cards = [];
  for (const verb of body?.verbs || []) {
    for (const card of verb.cards || []) {
      cards.push(card);
    }
  }
  return cards;
}

function skippedReasonLabel(reasonCode) {
  return {
    defective_or_impersonal: "defective/impersonal",
    fast_frame_leaks_verb: "unsafe frame",
    invalid_fast_frame: "invalid frame",
    missing_srs_entry: "missing SRS entry",
    no_cards_generated: "no generated cards",
    no_eligible_persons: "no eligible person",
    not_a_clean_verb: "not a clean verb",
    not_conjugable: "not conjugable",
    postprocess_rejected: "postprocess rejected",
    tense_unsupported_in_produce: "unsupported tense",
  }[reasonCode] || reasonCode || "unknown";
}

function describeEmptyBackendResult(payload) {
  const skipped = Array.isArray(payload?.skipped) ? payload.skipped : [];
  if (!skipped.length) {
    return "Backend loaded, but it returned zero cards for these filters.";
  }

  const counts = new Map();
  for (const item of skipped) {
    const label = skippedReasonLabel(item.reason_code);
    counts.set(label, (counts.get(label) || 0) + 1);
  }
  const summary = [...counts.entries()]
    .sort((a, b) => b[1] - a[1])
    .slice(0, 3)
    .map(([label, count]) => `${label} (${count})`)
    .join(", ");
  return `Backend loaded, but it returned zero cards for these filters. Skipped: ${summary}.`;
}

async function fetchDeck() {
  if (!state.passcode) {
    showAuthErrorPage(AUTH.COPY.unavailableTitle, AUTH.COPY.unavailableMessage, "warning");
    return null;
  }
  const tenses = selectedTenseLabels();
  if (!tenses.length) {
    showMessageState("Select at least one tense.");
    return null;
  }

  state.loading = true;
  hideAuthErrorPage();
  renderStats();
  setAuthStatus("Loading backend drill...");
  try {
    const response = await fetch(apiUrl("/review/production/conjugation"), {
      method: "POST",
      headers: AUTH.authHeaders(state.passcode, {
        "Content-Type": "application/json",
        "X-User-Id": "web_conjugation",
      }),
      body: JSON.stringify({
        tenses,
        persons: selectedPersonLabels(),
        b1_priorities: selectedPriorities(),
        verb_count: 12,
        frame_mode: "deterministic",
        seed: state.seed++,
      }),
    });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok || payload.error) {
      const error = new Error(payload.error || `HTTP ${response.status}`);
      error.status = response.status;
      throw error;
    }

    const cards = flattenCards(payload);
    state.lastEmptyMessage = describeEmptyBackendResult(payload);
    setAuthStatus(
      cards.length ? "Backend drill loaded." : "Backend loaded, but no cards matched.",
      cards.length ? "success" : "warning",
    );
    return cards;
  } catch (error) {
    if (error.status === 401) {
      clearStoredPasscode();
      showAuthErrorPage(AUTH.COPY.rejectedTitle, AUTH.COPY.rejectedMessage, "error");
    } else {
      setAuthStatus("Could not load backend drill.", "error");
      showMessageState("Could not load the backend drill. Try again.");
      console.error("Conjugation drill load failed", error);
    }
    return null;
  } finally {
    state.loading = false;
    renderStats();
  }
}

function buildSentenceHtml(card) {
  const answer = String(card.answer || "");
  const expected = String(card.expected || card.conjugated_verb || "");
  if (!answer || !expected) {
    return '<span class="blank">_____</span>';
  }
  const idx = answer.toLocaleLowerCase("it-IT").indexOf(expected.toLocaleLowerCase("it-IT"));
  if (idx < 0) {
    return `${escapeHtml(card.subject || "")} <span class="blank">_____</span>`;
  }
  return [
    escapeHtml(answer.slice(0, idx)),
    '<span class="blank">_____</span>',
    escapeHtml(answer.slice(idx + expected.length)),
  ].join("");
}

function showMessageState(message) {
  hideAuthErrorPage();
  state.current = null;
  state.lastSubmitted = "";
  clearAutoAdvanceTimer();
  els.tenseChip.textContent = "backend";
  els.personChip.textContent = "status";
  els.infinitiveChip.textContent = "deterministic";
  els.sentenceText.innerHTML = escapeHtml(message);
  els.answerInput.value = "";
  els.answerInput.disabled = true;
  els.checkButton.disabled = true;
  els.feedback.textContent = "";
  els.feedback.removeAttribute("data-state");
  els.focusWordList.innerHTML = "";
  updateNavigationButtons();
}

async function nextChallenge({ rememberCurrent = true } = {}) {
  if (state.loading) return;
  clearAutoAdvanceTimer();
  const currentToRemember = rememberCurrent ? state.current : null;
  if (!state.deck.length) {
    const fetchedDeck = await fetchDeck();
    if (fetchedDeck === null) {
      return;
    }
    state.deck = fetchedDeck;
  }
  const next = state.deck.shift();
  if (!next) {
    showMessageState(state.lastEmptyMessage || "No cards match the current filters.");
    return;
  }
  if (currentToRemember) {
    state.previous.push(currentToRemember);
  }
  state.current = next;
  state.checked = false;
  state.lastSubmitted = "";
  renderChallenge();
  renderStats();
}

function previousChallenge() {
  if (state.loading || !state.previous.length) return;
  clearAutoAdvanceTimer();
  if (state.current) {
    state.deck.unshift(state.current);
  }
  state.current = state.previous.pop();
  state.checked = false;
  state.lastSubmitted = "";
  renderChallenge();
  renderStats();
}

function renderChallenge() {
  hideAuthErrorPage();
  const card = state.current;
  els.answerInput.disabled = false;
  els.checkButton.disabled = false;
  els.tenseChip.textContent = card.tense || "tense";
  els.personChip.textContent = card.person || "person";
  els.infinitiveChip.textContent = card.infinitive || card.word || "verb";
  els.sentenceText.innerHTML = buildSentenceHtml(card);
  els.answerInput.value = "";
  els.feedback.textContent = "";
  els.feedback.removeAttribute("data-state");
  const words = [card.infinitive || card.word, card.answer_translation || card.translation]
    .filter(Boolean)
    .slice(0, 2);
  els.focusWordList.innerHTML = words
    .map((word) => `<span class="focus-token">${escapeHtml(word)}</span>`)
    .join("");
  els.answerInput.focus();
}

function renderControls() {
  els.tenseControls.innerHTML = TENSES.map(
    (tense) => `
      <button
        class="toggle-button"
        type="button"
        data-tense="${tense.id}"
        aria-pressed="${state.activeTenses.has(tense.id)}"
      >${escapeHtml(tense.label)}</button>
    `,
  ).join("");

  els.personControls.innerHTML = PERSONS.map(
    (person) => `
      <button
        class="toggle-button"
        type="button"
        data-person="${person.id}"
        aria-pressed="${state.activePersons.has(person.id)}"
      >${escapeHtml(person.label)}</button>
    `,
  ).join("");

  els.patternList.innerHTML = B1_PRIORITIES.map(
    (priority) => `
      <button
        class="toggle-button"
        type="button"
        data-priority="${priority.id}"
        aria-pressed="${state.activePriorities.has(priority.id)}"
      >${escapeHtml(priority.label)}</button>
    `,
  ).join("");
}

function renderStats() {
  const accuracy = state.attempts ? Math.round((state.correct / state.attempts) * 100) : 0;
  els.streakValue.textContent = state.streak;
  els.bestValue.textContent = state.best;
  els.accuracyValue.textContent = `${accuracy}%`;
  els.attemptsValue.textContent = `${state.attempts} attempts`;
  els.deckValue.textContent = state.loading ? "..." : String(state.deck.length + (state.current ? 1 : 0));
  updateNavigationButtons();
}

function renderHistory() {
  if (!state.history.length) {
    els.historyList.innerHTML = '<p class="feedback">No attempts yet.</p>';
    return;
  }

  els.historyList.innerHTML = state.history
    .slice(0, 12)
    .map(
      (item) => `
        <div class="history-row" data-state="${item.correct ? "correct" : "wrong"}">
          <div>
            <strong>${escapeHtml(item.answer)}</strong>
            <span>${escapeHtml(item.verb)} · ${escapeHtml(item.tense)} · ${escapeHtml(item.person)}</span>
          </div>
          <em>${item.correct ? "OK" : "Fix"}</em>
        </div>
      `,
    )
    .join("");
}

function addHistory(isCorrect, submitted) {
  state.history.unshift({
    correct: isCorrect,
    submitted,
    answer: state.current.expected,
    verb: state.current.infinitive || state.current.word,
    tense: state.current.tense,
    person: state.current.person,
  });
  state.history = state.history.slice(0, 30);
  renderHistory();
}

function checkAnswer() {
  if (!state.current) return;

  const submitted = normalizeAnswer(els.answerInput.value);
  if (!submitted) {
    els.answerInput.focus();
    return;
  }
  if (state.checked && submitted === state.lastSubmitted) {
    els.answerInput.focus();
    return;
  }

  clearAutoAdvanceTimer();
  const accepted = cardAcceptedForms(state.current).map(normalizeAnswer);
  const exact = accepted.includes(submitted);
  const accentOnly = !exact
    && accepted.some((form) => stripAccents(form) === stripAccents(submitted));
  const isCorrect = exact;

  state.checked = true;
  state.lastSubmitted = submitted;
  state.attempts += 1;
  if (isCorrect) {
    state.correct += 1;
    state.streak += 1;
    state.best = Math.max(state.best, state.streak);
    els.feedback.dataset.state = "correct";
    els.feedback.textContent = state.current.expected;
    autoAdvanceTimer = window.setTimeout(() => {
      autoAdvanceTimer = null;
      void nextChallenge();
    }, 650);
  } else {
    state.streak = 0;
    els.feedback.dataset.state = "wrong";
    els.feedback.textContent = accentOnly
      ? `Accent: ${state.current.expected}`
      : state.current.expected;
  }

  addHistory(isCorrect, submitted);
  renderStats();
}

function toggleSetValue(set, value) {
  if (set.has(value) && set.size > 1) {
    set.delete(value);
  } else {
    set.add(value);
  }
}

function refreshDeckAfterFilterChange() {
  clearAutoAdvanceTimer();
  state.deck = [];
  state.previous = [];
  state.current = null;
  state.checked = false;
  state.lastSubmitted = "";
  renderControls();
  void nextChallenge({ rememberCurrent: false });
}

function shouldKeepArrowForTextEditing(event) {
  if (event.target !== els.answerInput || state.checked) return false;
  const selectionStart = els.answerInput.selectionStart ?? 0;
  const selectionEnd = els.answerInput.selectionEnd ?? selectionStart;
  if (selectionStart !== selectionEnd) return true;
  if (event.key === "ArrowRight") {
    return selectionEnd < els.answerInput.value.length;
  }
  if (event.key === "ArrowLeft") {
    return selectionStart > 0;
  }
  return false;
}

function isPlainShortcut(event) {
  return !event.altKey && !event.ctrlKey && !event.metaKey && !event.shiftKey;
}

function handleDrillShortcut(event) {
  if (!isPlainShortcut(event)) return;

  if (event.key === "Enter") {
    const target = event.target;
    if (target?.closest?.("button, select, textarea")) return;
    event.preventDefault();
    checkAnswer();
    return;
  }

  if (event.key === "ArrowRight" && !shouldKeepArrowForTextEditing(event)) {
    event.preventDefault();
    void nextChallenge();
    return;
  }

  if (event.key === "ArrowLeft" && !shouldKeepArrowForTextEditing(event)) {
    event.preventDefault();
    previousChallenge();
    return;
  }

  if (event.key === "Escape") {
    event.preventDefault();
    void nextChallenge();
  }
}

function bindEvents() {
  els.answerForm.addEventListener("submit", (event) => {
    event.preventDefault();
    checkAnswer();
  });

  els.backButton.addEventListener("click", previousChallenge);
  els.nextButton.addEventListener("click", () => void nextChallenge());

  els.resetButton.addEventListener("click", () => {
    clearAutoAdvanceTimer();
    state.attempts = 0;
    state.correct = 0;
    state.streak = 0;
    state.best = 0;
    state.history = [];
    state.deck = [];
    state.previous = [];
    state.current = null;
    state.checked = false;
    state.lastSubmitted = "";
    renderStats();
    renderHistory();
    void nextChallenge({ rememberCurrent: false });
  });

  els.tenseControls.addEventListener("click", (event) => {
    const button = event.target.closest("[data-tense]");
    if (!button) return;
    toggleSetValue(state.activeTenses, button.dataset.tense);
    refreshDeckAfterFilterChange();
  });

  els.personControls.addEventListener("click", (event) => {
    const button = event.target.closest("[data-person]");
    if (!button) return;
    toggleSetValue(state.activePersons, button.dataset.person);
    refreshDeckAfterFilterChange();
  });

  els.patternList.addEventListener("click", (event) => {
    const button = event.target.closest("[data-priority]");
    if (!button) return;
    toggleSetValue(state.activePriorities, button.dataset.priority);
    refreshDeckAfterFilterChange();
  });

  document.addEventListener("keydown", handleDrillShortcut);

  window.addEventListener("andiamo:server-auth", (event) => {
    const detail = AUTH.readServerAuthDetail(event);
    if (detail.status === "ready") {
      const changed = loadPasscode({ source: "extension" });
      state.deck = [];
      state.previous = [];
      if (changed || !state.current) {
        void nextChallenge({ rememberCurrent: false });
      }
      return;
    }
    if (detail.status === "missing" && !state.passcode) {
      showAuthErrorPage(AUTH.COPY.unavailableTitle, AUTH.COPY.extensionMissingMessage, "warning");
    }
  });
}

loadPasscode();
renderControls();
renderStats();
renderHistory();
bindEvents();
void nextChallenge();
