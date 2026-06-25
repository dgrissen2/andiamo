const ACTIVE_TAG_STORAGE_KEY = "rapid_capture_active_tag";
const DEFAULT_REMOTE_API_BASE = "http://localhost:8080";
const AUTH = window.AndiamoAuth;

const appShell = document.getElementById("app-shell");
const authGate = document.getElementById("auth-gate");
const authGateTitle = document.getElementById("auth-gate-title");
const authGateMessage = document.getElementById("auth-gate-message");
const authElements = {
  appShell,
  authGate,
  titleEl: authGateTitle,
  messageEl: authGateMessage,
};
const form = document.getElementById("capture-form");
const apiTargetEl = document.getElementById("api-target");
const tagInput = document.getElementById("tag-input");
const clearTagButton = document.getElementById("clear-tag-button");
const tagTypeaheadEl = document.getElementById("tag-typeahead-menu");
const termInput = document.getElementById("term-input");
const noteInput = document.getElementById("note-input");
const saveButton = document.getElementById("save-button");
const clearButton = document.getElementById("clear-button");
const refreshButton = document.getElementById("refresh-button");
const statusEl = document.getElementById("status");
const localDebugWarningEl = document.getElementById("local-debug-warning");
const ackLocalDebugButton = document.getElementById("ack-local-debug-button");
const statsSummaryEl = document.getElementById("stats-summary");
const recentListEl = document.getElementById("recent-list");
const analysisEmptyEl = document.getElementById("analysis-empty");
const analysisCardEl = document.getElementById("analysis-card");
const analysisTermEl = document.getElementById("analysis-term");
const analysisTranslationEl = document.getElementById("analysis-translation");
const analysisB1El = document.getElementById("analysis-b1");
const analysisB1ControlsEl = document.getElementById("analysis-b1-controls");
const analysisTagsEl = document.getElementById("analysis-tags");
const analysisNoteEl = document.getElementById("analysis-note");
const analysisExampleEl = document.getElementById("analysis-example");
const analysisExampleTranslationEl = document.getElementById("analysis-example-translation");
const analysisVerbRowEl = document.getElementById("analysis-verb-row");
const analysisVerbEl = document.getElementById("analysis-verb");
const editModalEl = document.getElementById("edit-modal");
const editFormEl = document.getElementById("edit-form");
const editOriginalKeyEl = document.getElementById("edit-original-key");
const editWordInputEl = document.getElementById("edit-word-input");
const editTranslationInputEl = document.getElementById("edit-translation-input");
const editNoteInputEl = document.getElementById("edit-note-input");
const editSaveButtonEl = document.getElementById("edit-save-button");
const editCancelButtonEl = document.getElementById("edit-cancel-button");
const editCloseButtonEl = document.getElementById("edit-close-button");

let isSubmitting = false;
let lastSubmission = null;
let latestAnalysis = null;
let latestSrs = null;
let knownTags = [];
let highlightedTagIndex = -1;
const apiTarget = resolveApiBase();
const apiBase = apiTarget.base;
let serverPasscode = "";
let apiHealth = "checking";
let localDebugAcknowledged = !apiTarget.isLocalDebug;
let authBootstrapTimer = null;

function escapeHtml(value) {
  const div = document.createElement("div");
  div.textContent = value || "";
  return div.innerHTML;
}

function stripTrailingSlash(url) {
  return (url || "").replace(/\/+$/, "");
}

function resolveApiBase() {
  const params = new URLSearchParams(window.location.search);
  const rawQueryOverride = params.get("api") || "";
  const origin = stripTrailingSlash(window.location.origin);
  const queryOverride = AUTH.resolveApiBaseOverride(rawQueryOverride, {
    pageOrigin: origin,
    allowedBases: [DEFAULT_REMOTE_API_BASE],
  });
  const protocol = window.location.protocol;
  const host = window.location.hostname;
  const isLocalServer = (
    (protocol === "http:" || protocol === "https:") &&
    (host === "localhost" || host === "127.0.0.1" || host === "::1")
  );

  if (queryOverride.mode === "same-origin") {
    return { base: origin, isLocalDebug: true, source: "query-local" };
  }
  if (queryOverride.accepted) {
    return { base: queryOverride.base, isLocalDebug: false, source: "query-remote" };
  }
  if (rawQueryOverride) {
    console.warn("Ignoring unsafe Andiamo API override.");
  }

  if (isLocalServer) {
    return { base: DEFAULT_REMOTE_API_BASE, isLocalDebug: false, source: "local-default-remote" };
  }

  if (protocol === "file:") {
    return { base: DEFAULT_REMOTE_API_BASE, isLocalDebug: false, source: "file-default-remote" };
  }

  return { base: origin, isLocalDebug: false, source: "same-origin" };
}

function apiUrl(path) {
  return `${apiBase}${path}`;
}

function authHeaders(extraHeaders = {}) {
  return AUTH.authHeaders(serverPasscode, extraHeaders);
}

function showAuthGate(title, message, mode = "warning") {
  AUTH.showAuthGate(authElements, title, message, mode);
}

function showAppShell() {
  AUTH.showAppShell(authElements);
}

function clearAuthBootstrapTimer() {
  if (authBootstrapTimer) {
    window.clearTimeout(authBootstrapTimer);
    authBootstrapTimer = null;
  }
}

function scheduleMissingPasscodeNotice() {
  clearAuthBootstrapTimer();
  authBootstrapTimer = window.setTimeout(() => {
    if (serverPasscode) return;
    AUTH.showUnavailableGate(authElements);
  }, AUTH.BOOTSTRAP_TIMEOUT_MS);
}

function clearStoredServerPasscode() {
  serverPasscode = "";
  AUTH.clearStoredPasscodes();
}

function handleAuthRejected() {
  clearAuthBootstrapTimer();
  clearStoredServerPasscode();
  AUTH.showRejectedGate(authElements);
  updateWriteControls();
}

function loadServerPasscode() {
  serverPasscode = AUTH.loadStoredPasscode();
  if (serverPasscode) {
    clearAuthBootstrapTimer();
  }
}

function normalizeTag(tag) {
  return (tag || "").trim().replace(/\s+/g, " ").toLowerCase();
}

function uniqueTags(tags) {
  const normalized = [];
  const seen = new Set();

  for (const tag of tags) {
    const clean = normalizeTag(tag);
    if (!clean || seen.has(clean)) {
      continue;
    }
    normalized.push(clean);
    seen.add(clean);
  }

  return normalized;
}

function readActiveTag() {
  return normalizeTag(tagInput.value);
}

function persistActiveTag(rawTag) {
  const normalized = normalizeTag(rawTag);
  tagInput.value = normalized;

  if (normalized) {
    localStorage.setItem(ACTIVE_TAG_STORAGE_KEY, normalized);
    mergeKnownTags([normalized]);
  } else {
    localStorage.removeItem(ACTIVE_TAG_STORAGE_KEY);
  }

  renderTagSuggestions();
  return normalized;
}

function loadPersistedTag() {
  const persisted = localStorage.getItem(ACTIVE_TAG_STORAGE_KEY) || "";
  if (persisted) {
    tagInput.value = persisted;
    mergeKnownTags([persisted]);
  }
}

function mergeKnownTags(tags) {
  knownTags = uniqueTags([...knownTags, ...tags]);
}

function renderTagSuggestions() {
  knownTags = uniqueTags(knownTags);
}

function getMatchingTags(query) {
  const normalized = normalizeTag(query);
  const tags = uniqueTags(knownTags);
  if (!normalized) {
    return tags;
  }

  const startsWith = tags.filter((tag) => tag.startsWith(normalized));
  const contains = tags.filter((tag) => !tag.startsWith(normalized) && tag.includes(normalized));
  return [...startsWith, ...contains];
}

function hideTagTypeahead() {
  if (!tagTypeaheadEl) {
    return;
  }
  tagTypeaheadEl.classList.add("hidden");
  tagInput.setAttribute("aria-expanded", "false");
  highlightedTagIndex = -1;
}

function renderTagTypeahead({ show = false } = {}) {
  if (!tagTypeaheadEl || !show) {
    hideTagTypeahead();
    return;
  }

  const matches = getMatchingTags(tagInput.value);
  if (!matches.length) {
    hideTagTypeahead();
    return;
  }

  tagTypeaheadEl.innerHTML = matches
    .map((tag, index) => {
      const isActive = index === highlightedTagIndex;
      const activeClass = isActive ? " is-active" : "";
      return `
        <button
          type="button"
          class="typeahead-option${activeClass}"
          role="option"
          aria-selected="${isActive ? "true" : "false"}"
          data-tag-index="${index}"
        >#${escapeHtml(tag)}</button>
      `;
    })
    .join("");
  tagTypeaheadEl.classList.remove("hidden");
  tagInput.setAttribute("aria-expanded", "true");
}

function chooseTag(tag) {
  persistActiveTag(tag);
  hideTagTypeahead();
  termInput.focus();
  termInput.select();
}

function formatTags(tags) {
  if (!tags || !tags.length) {
    return "";
  }
  return tags.map((tag) => `#${tag}`).join("  ");
}

function setStatus(message, mode = "") {
  statusEl.textContent = message;
  statusEl.className = `status ${mode}`.trim();
}

function setSafeErrorStatus(error, fallbackMessage) {
  console.error(fallbackMessage, error);
  setStatus(fallbackMessage, "status-error");
}

function renderApiTarget() {
  if (!apiTargetEl) {
    return;
  }
  apiTargetEl.classList.remove("api-fly", "api-local", "api-offline");
  if (!serverPasscode) {
    apiTargetEl.textContent = apiBase;
    apiTargetEl.classList.add("api-offline");
    return;
  }
  if (apiTarget.isLocalDebug) {
    apiTargetEl.textContent = localDebugAcknowledged
      ? "LOCAL DEBUG MODE - not synced"
      : "LOCAL DEBUG MODE - acknowledge before writing";
    apiTargetEl.classList.add("api-local");
    return;
  }
  if (apiHealth === "offline") {
    apiTargetEl.textContent = `Fly unavailable: ${apiBase}`;
    apiTargetEl.classList.add("api-offline");
    return;
  }
  const prefix = apiHealth === "connected" ? "Saving to Fly" : "Checking Fly";
  apiTargetEl.textContent = `${prefix}: ${apiBase}`;
  apiTargetEl.classList.add("api-fly");
}

function writesAreBlocked() {
  return !serverPasscode || (apiTarget.isLocalDebug && !localDebugAcknowledged);
}

function updateWriteControls() {
  const blocked = writesAreBlocked();
  saveButton.disabled = blocked || isSubmitting;
  editSaveButtonEl.disabled = blocked;
  document
    .querySelectorAll(".edit-word-button, .b1-mark-button")
    .forEach((button) => {
      button.disabled = blocked;
    });
  if (localDebugWarningEl) {
    localDebugWarningEl.classList.toggle("hidden", !apiTarget.isLocalDebug);
  }
  if (ackLocalDebugButton) {
    ackLocalDebugButton.disabled = localDebugAcknowledged;
    ackLocalDebugButton.textContent = localDebugAcknowledged
      ? "Local debug enabled"
      : "Continue local debug";
  }
  if (serverPasscode) {
    showAppShell();
  }
  renderApiTarget();
}

function ensureWriteAllowed() {
  if (!serverPasscode) {
    AUTH.showUnavailableGate(authElements);
    return false;
  }
  if (!writesAreBlocked()) {
    return true;
  }
  setStatus("Acknowledge local debug mode before writing local-only data.", "status-error");
  return false;
}

function setSubmitting(nextState) {
  isSubmitting = nextState;
  saveButton.disabled = nextState || writesAreBlocked();
  saveButton.textContent = nextState ? "Saving..." : "Save";
}

function b1MetadataFrom(value) {
  if (!value) {
    return {};
  }
  const metadata = value.b1_metadata || value;
  return {
    ...metadata,
    priority: value.priority || metadata.priority,
  };
}

function formatB1Label(value) {
  const metadata = b1MetadataFrom(value);
  if (!metadata.priority) {
    return "";
  }
  const category = metadata.b1_category ? ` · ${metadata.b1_category}` : "";
  const status = metadata.b1_second_pass_status === "pending" ? " · checking" : "";
  return `${metadata.priority}${category}${status}`;
}

function isB1SecondPassPending(value) {
  return b1MetadataFrom(value).b1_second_pass_status === "pending";
}

function scheduleB1Refresh(canonicalKey) {
  [1500, 4000, 8000].forEach((delayMs) => {
    window.setTimeout(async () => {
      await refreshSidebar();
      if (latestSrs?.canonical_key === canonicalKey && !isB1SecondPassPending(latestSrs)) {
        setStatus(`B1 category updated for ${canonicalKey}.`, "status-success");
      }
    }, delayMs);
  });
}

function canonicalKeyFrom(value) {
  if (!value) {
    return "";
  }
  return value.canonical_key || value.key || value.italian_text || value.original_text || "";
}

function priorityButtons(canonicalKey, activePriority) {
  if (!canonicalKey) {
    return "";
  }
  return ["B1_CORE", "B1_PLUS", "B1_NA"]
    .map((priority) => {
      const active = priority === activePriority ? "active" : "";
      const label = priority.replace("B1_", "");
      return `
        <button
          type="button"
          class="b1-mark-button ${active}"
          data-canonical-key="${escapeHtml(canonicalKey)}"
          data-priority="${priority}"
        >${label}</button>
      `;
    })
    .join("");
}

function renderB1Controls(container, value) {
  const canonicalKey = canonicalKeyFrom(value);
  const activePriority = b1MetadataFrom(value).priority || "";
  if (!container || !canonicalKey) {
    return;
  }
  container.innerHTML = `
    <button
      type="button"
      class="edit-word-button"
        data-canonical-key="${escapeHtml(canonicalKey)}"
        data-translation="${escapeHtml(value?.translation || "")}"
        data-note="${escapeHtml(value?.user_note || "")}"
    >Edit word</button>
    ${priorityButtons(canonicalKey, activePriority)}
  `;
  container.classList.remove("hidden");
  updateWriteControls();
}

function clearEntryFields() {
  termInput.value = "";
  noteInput.value = "";
}

function clearForm({ preserveStatus = false } = {}) {
  clearEntryFields();
  if (!preserveStatus) {
    setStatus("");
  }
  termInput.focus();
}

function clearActiveTag() {
  persistActiveTag("");
  setStatus("Sticky tag cleared.", "status-success");
  termInput.focus();
}

function restoreLastSubmission() {
  if (!lastSubmission) {
    setStatus("Nothing to restore yet.", "status-error");
    return;
  }

  termInput.value = lastSubmission.term;
  noteInput.value = lastSubmission.note;
  setStatus("Restored last submission.", "status-success");
  termInput.focus();
  termInput.select();
}

function renderAnalysis(result, srs = null) {
  latestAnalysis = result;
  latestSrs = srs;
  analysisEmptyEl.classList.add("hidden");
  analysisCardEl.classList.remove("hidden");

  analysisTermEl.textContent = result.original_text;
  analysisTranslationEl.textContent = result.translation || "No translation";
  analysisExampleEl.textContent = result.example_sentence || "No example available.";
  analysisExampleTranslationEl.textContent =
    result.example_translation || "No translation available.";

  const b1Label = formatB1Label(srs || result);
  if (b1Label) {
    analysisB1El.textContent = b1Label;
    analysisB1El.dataset.priority = b1MetadataFrom(srs || result).priority || "";
    analysisB1El.classList.remove("hidden");
  } else {
    analysisB1El.textContent = "";
    analysisB1El.removeAttribute("data-priority");
    analysisB1El.classList.add("hidden");
  }
  renderB1Controls(analysisB1ControlsEl, { ...result, ...(srs || {}) });

  const tagsText = formatTags(result.tags || []);
  if (tagsText) {
    analysisTagsEl.textContent = tagsText;
    analysisTagsEl.classList.remove("hidden");
  } else {
    analysisTagsEl.classList.add("hidden");
    analysisTagsEl.textContent = "";
  }

  if (result.user_note) {
    analysisNoteEl.textContent = `Your note: ${result.user_note}`;
    analysisNoteEl.classList.remove("hidden");
  } else {
    analysisNoteEl.classList.add("hidden");
    analysisNoteEl.textContent = "";
  }

  const verb = result.verb_analysis;
  if (verb && verb.is_verb) {
    const verbDetails = [
      verb.infinitive ? `infinitive: ${verb.infinitive}` : null,
      verb.tense_description ? `tense: ${verb.tense_description}` : null,
      verb.passato_prossimo_auxiliary
        ? `auxiliary: ${verb.passato_prossimo_auxiliary}`
        : null,
    ].filter(Boolean);
    analysisVerbEl.textContent = verbDetails.join(" | ");
    analysisVerbRowEl.classList.remove("hidden");
  } else {
    analysisVerbRowEl.classList.add("hidden");
    analysisVerbEl.textContent = "";
  }
}

function formatRecentNote(word) {
  const note = (word.user_note || "").trim();
  return note ? `<div class="recent-note">Note: ${escapeHtml(note)}</div>` : "";
}

function formatRecentTags(word) {
  const tags = formatTags(word.tags || []);
  return tags ? `<div class="recent-tags">${escapeHtml(tags)}</div>` : "";
}

function formatRecentB1(word) {
  const label = formatB1Label(word);
  if (!label) {
    return "";
  }
  const priority = b1MetadataFrom(word).priority || "";
  return `<div class="recent-b1" data-priority="${escapeHtml(priority)}">${escapeHtml(label)}</div>`;
}

function formatRecentB1Controls(word) {
  const canonicalKey = canonicalKeyFrom(word);
  return `
    <div class="b1-controls recent-b1-controls">
      <button
        type="button"
        class="edit-word-button"
        data-canonical-key="${escapeHtml(canonicalKey)}"
        data-translation="${escapeHtml(word.translation || "")}"
        data-note="${escapeHtml(word.user_note || "")}"
      >Edit word</button>
      ${priorityButtons(canonicalKey, b1MetadataFrom(word).priority || "")}
    </div>
  `;
}

function renderRecent(words) {
  if (!words.length) {
    recentListEl.innerHTML = `<li class="empty-state">No saved words yet.</li>`;
    updateWriteControls();
    return;
  }

  recentListEl.innerHTML = words
    .map(
      (word) => `
        <li class="recent-item">
          <strong>${escapeHtml(word.italian_text || "Unknown")}</strong>
          <div>${escapeHtml(word.translation || "No translation yet")}</div>
          ${formatRecentB1(word)}
          ${formatRecentB1Controls(word)}
          ${formatRecentTags(word)}
          <div class="recent-meta">${escapeHtml(word.saved_at || "")}</div>
          ${formatRecentNote(word)}
        </li>
      `,
    )
    .join("");
  updateWriteControls();
}

async function refreshTagSuggestions() {
  if (!serverPasscode) {
    scheduleMissingPasscodeNotice();
    renderTagSuggestions();
    return;
  }
  try {
    const response = await fetch(apiUrl("/srs/tags"), {
      headers: authHeaders(),
    });
    const payload = await response.json();

    if (response.status === 401) {
      handleAuthRejected();
      return;
    }
    if (!response.ok || payload.error) {
      throw new Error(payload.error || "Could not load tags.");
    }

    mergeKnownTags(payload.tags || []);
    renderTagSuggestions();
  } catch (_error) {
    renderTagSuggestions();
  }
}

async function refreshSidebar() {
  if (!serverPasscode) {
    scheduleMissingPasscodeNotice();
    return;
  }
  try {
    const headers = authHeaders();
    const [recentResponse, statsResponse] = await Promise.all([
      fetch(apiUrl("/recent?limit=8"), { headers }),
      fetch(apiUrl("/srs/stats"), { headers }),
    ]);

    const recentJson = await recentResponse.json();
    const statsJson = await statsResponse.json();

    if (recentResponse.status === 401 || statsResponse.status === 401) {
      handleAuthRejected();
      return;
    }
    const recentWords = recentJson.words || [];
    if (latestSrs?.canonical_key) {
      const latestMatch = recentWords.find((word) => word.canonical_key === latestSrs.canonical_key);
      if (latestMatch) {
        latestSrs = {
          ...latestSrs,
          priority: latestMatch.priority,
          b1_metadata: latestMatch.b1_metadata,
        };
        renderAnalysis(latestAnalysis, latestSrs);
      }
    }
    renderRecent(recentWords);
    mergeKnownTags(recentWords.flatMap((word) => word.tags || []));
    renderTagSuggestions();

    if (statsJson.error) {
      statsSummaryEl.textContent = "Could not load stats.";
    } else {
      statsSummaryEl.textContent =
        `${statsJson.total_words || 0} words tracked, ` +
        `${statsJson.due_now || 0} due now`;
    }
  } catch (_error) {
    if (!apiTarget.isLocalDebug) {
      apiHealth = "offline";
      updateWriteControls();
    }
    statsSummaryEl.textContent = "Offline or server unavailable.";
    recentListEl.innerHTML = `<li class="empty-state">Could not load recent saves.</li>`;
  }
}

async function checkApiHealth() {
  if (!serverPasscode) {
    apiHealth = "locked";
    scheduleMissingPasscodeNotice();
    updateWriteControls();
    return;
  }
  if (apiTarget.isLocalDebug) {
    apiHealth = "local";
    updateWriteControls();
    return;
  }
  try {
    const response = await fetch(apiUrl("/health"), {
      cache: "no-store",
      headers: authHeaders(),
    });
    if (response.status === 401) {
      handleAuthRejected();
      return;
    }
    apiHealth = response.ok ? "connected" : "offline";
  } catch (_error) {
    apiHealth = "offline";
  }
  updateWriteControls();
}

async function analyzeWord(term) {
  const response = await fetch(apiUrl("/analyze"), {
    method: "POST",
    headers: authHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify({ text: term }),
  });

  const payload = await response.json();
  if (response.status === 401) {
    handleAuthRejected();
    throw new Error("Server passcode rejected.");
  }
  if (!response.ok || payload.error) {
    throw new Error(payload.error || "Analyze failed.");
  }
  return payload;
}

async function saveWord(payload) {
  if (!ensureWriteAllowed()) {
    throw new Error("Server passcode is required.");
  }
  const response = await fetch(apiUrl("/save"), {
    method: "POST",
    headers: authHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify(payload),
  });

  const result = await response.json();
  if (response.status === 401) {
    handleAuthRejected();
    throw new Error("Server passcode rejected.");
  }
  if (!response.ok || result.error) {
    throw new Error(result.error || "Save failed.");
  }
  return result;
}

async function markB1Priority(canonicalKey, priority) {
  if (!ensureWriteAllowed()) {
    throw new Error("Server passcode is required.");
  }
  const response = await fetch(apiUrl("/srs/b1/mark"), {
    method: "POST",
    headers: authHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify({ canonical_key: canonicalKey, priority }),
  });

  const result = await response.json();
  if (response.status === 401) {
    handleAuthRejected();
    throw new Error("Server passcode rejected.");
  }
  if (!response.ok || result.error) {
    throw new Error(result.error || "Could not update B1 category.");
  }
  return result;
}

async function patchWord(canonicalKey, updates) {
  if (!ensureWriteAllowed()) {
    throw new Error("Server passcode is required.");
  }
  const response = await fetch(apiUrl(`/vocab/${encodeURIComponent(canonicalKey)}`), {
    method: "PATCH",
    headers: authHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify(updates),
  });

  const result = await response.json();
  if (response.status === 401) {
    handleAuthRejected();
    throw new Error("Server passcode rejected.");
  }
  if (!response.ok || result.error) {
    throw new Error(result.error || "Could not update word.");
  }
  return result;
}

async function handleEditWordClick(button) {
  if (!ensureWriteAllowed()) {
    return;
  }
  const canonicalKey = button.dataset.canonicalKey || "";
  if (!canonicalKey) {
    return;
  }

  openEditModal({
    canonicalKey,
    translation: button.dataset.translation || "",
    note: button.dataset.note || "",
  });
}

function openEditModal({ canonicalKey, translation, note }) {
  editOriginalKeyEl.value = canonicalKey;
  editWordInputEl.value = canonicalKey;
  editTranslationInputEl.value = translation || "";
  editTranslationInputEl.defaultValue = translation || "";
  editNoteInputEl.value = note || "";
  editNoteInputEl.defaultValue = note || "";
  editModalEl.classList.remove("hidden");
  updateWriteControls();
  editWordInputEl.focus();
  editWordInputEl.select();
}

function closeEditModal() {
  editModalEl.classList.add("hidden");
  editFormEl.reset();
}

async function submitEditForm() {
  if (!ensureWriteAllowed()) {
    return;
  }
  const canonicalKey = editOriginalKeyEl.value;
  const cleanKey = editWordInputEl.value.trim();
  const cleanTranslation = editTranslationInputEl.value.trim();
  const cleanNote = editNoteInputEl.value.trim();
  if (!canonicalKey || !cleanKey) {
    setStatus("Word cannot be empty.", "status-error");
    return;
  }
  const updates = {};
  if (cleanKey !== canonicalKey) {
    updates.new_canonical_key = cleanKey;
  }
  if (cleanTranslation !== editTranslationInputEl.defaultValue) {
    updates.translation = cleanTranslation;
  }
  if (cleanNote !== editNoteInputEl.defaultValue) {
    updates.user_note = cleanNote;
  }
  if (!Object.keys(updates).length) {
    setStatus("No edit to apply.");
    return;
  }

  editSaveButtonEl.disabled = true;
  setStatus(`Updating ${canonicalKey}...`);
  try {
    const result = await patchWord(canonicalKey, updates);
    const entry = result.entry || {};
    if (latestSrs?.canonical_key === canonicalKey) {
      latestSrs = {
        ...latestSrs,
        canonical_key: entry.canonical_key || cleanKey,
        priority: entry.priority || latestSrs.priority,
        b1_metadata: entry.b1_metadata || latestSrs.b1_metadata,
      };
      latestAnalysis = {
        ...latestAnalysis,
        original_text: entry.canonical_key || cleanKey,
        translation: entry.translation || cleanTranslation || latestAnalysis?.translation,
        user_note: cleanNote,
      };
      renderAnalysis(latestAnalysis, latestSrs);
    }
    await refreshSidebar();
    closeEditModal();
    setStatus(`Updated ${canonicalKey} to ${entry.canonical_key || cleanKey}.`, "status-success");
  } catch (error) {
    setSafeErrorStatus(error, "Could not update word. Please try again.");
  } finally {
    updateWriteControls();
  }
}

async function handleB1MarkClick(button) {
  if (!ensureWriteAllowed()) {
    return;
  }
  const canonicalKey = button.dataset.canonicalKey;
  const priority = button.dataset.priority;
  if (!canonicalKey || !priority) {
    return;
  }

  button.disabled = true;
  setStatus(`Updating ${canonicalKey} to ${priority}...`);
  try {
    const result = await markB1Priority(canonicalKey, priority);
    if (latestSrs?.canonical_key === canonicalKey) {
      latestSrs = {
        ...latestSrs,
        priority: result.priority,
        b1_metadata: result.b1_metadata,
      };
      renderAnalysis(latestAnalysis, latestSrs);
    }
    await refreshSidebar();
    setStatus(`Updated ${canonicalKey} to ${result.priority}.`, "status-success");
  } catch (error) {
    setSafeErrorStatus(error, "Could not update B1 category. Please try again.");
  } finally {
    updateWriteControls();
  }
}

async function submitCurrentWord() {
  if (isSubmitting) {
    return;
  }
  if (!ensureWriteAllowed()) {
    return;
  }

  const term = termInput.value.trim();
  const note = noteInput.value.trim();
  const tag = persistActiveTag(tagInput.value);

  if (!term) {
    setStatus("Type a word or phrase first.", "status-error");
    termInput.focus();
    return;
  }

  setSubmitting(true);
  setStatus("Analyzing and saving...");

  try {
    const analysis = await analyzeWord(term);
    const payload = {
      ...analysis,
      original_text: term,
    };

    if (note) {
      payload.user_note = note;
    }
    if (tag) {
      payload.tags = [tag];
    }

    const saveResult = await saveWord(payload);
    renderAnalysis(payload, saveResult.srs);

    const reviewHint =
      saveResult.srs && saveResult.srs.lookup_count > 1
        ? ` Saved. Lookup #${saveResult.srs.lookup_count}.`
        : " Saved.";
    const tagHint = tag ? ` Tag: #${tag}.` : "";

    lastSubmission = { term, note };
    clearForm({ preserveStatus: true });
    const b1Hint = saveResult.srs?.priority ? ` ${saveResult.srs.priority}.` : "";
    setStatus(`Stored "${term}".${reviewHint}${tagHint}${b1Hint}`, "status-success");
    if (isB1SecondPassPending(saveResult.srs)) {
      setStatus(`Stored "${term}". Checking B1 category...`, "status-success");
      scheduleB1Refresh(saveResult.srs.canonical_key);
    }
    await Promise.all([refreshSidebar(), refreshTagSuggestions()]);
  } catch (error) {
    setSafeErrorStatus(error, "Could not save that word. Please try again.");
  } finally {
    setSubmitting(false);
  }
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  await submitCurrentWord();
});

clearButton.addEventListener("click", () => {
  clearForm();
});

clearTagButton.addEventListener("click", () => {
  clearActiveTag();
});

refreshButton.addEventListener("click", async () => {
  setStatus("Refreshing sidebar...");
  await Promise.all([refreshSidebar(), refreshTagSuggestions()]);
  setStatus("Sidebar refreshed.", "status-success");
});

if (ackLocalDebugButton) {
  ackLocalDebugButton.addEventListener("click", () => {
    localDebugAcknowledged = true;
    updateWriteControls();
    setStatus("Local debug writes enabled for this page load.", "status-error");
    termInput.focus();
  });
}

editFormEl.addEventListener("submit", (event) => {
  event.preventDefault();
  void submitEditForm();
});

editCancelButtonEl.addEventListener("click", () => {
  closeEditModal();
});

editCloseButtonEl.addEventListener("click", () => {
  closeEditModal();
});

editModalEl.addEventListener("click", (event) => {
  if (event.target === editModalEl) {
    closeEditModal();
  }
});

analysisCardEl.addEventListener("click", (event) => {
  const editButton = event.target.closest(".edit-word-button");
  if (editButton) {
    void handleEditWordClick(editButton);
    return;
  }
  const button = event.target.closest(".b1-mark-button");
  if (button) {
    void handleB1MarkClick(button);
  }
});

recentListEl.addEventListener("click", (event) => {
  const editButton = event.target.closest(".edit-word-button");
  if (editButton) {
    void handleEditWordClick(editButton);
    return;
  }
  const button = event.target.closest(".b1-mark-button");
  if (button) {
    void handleB1MarkClick(button);
  }
});

tagInput.addEventListener("change", () => {
  persistActiveTag(tagInput.value);
});

tagInput.addEventListener("input", () => {
  highlightedTagIndex = -1;
  renderTagTypeahead({ show: true });
});

tagInput.addEventListener("focus", () => {
  renderTagTypeahead({ show: true });
});

tagInput.addEventListener("blur", () => {
  persistActiveTag(tagInput.value);
  window.setTimeout(hideTagTypeahead, 120);
});

tagInput.addEventListener("keydown", (event) => {
  const matches = getMatchingTags(tagInput.value);
  if (event.key === "ArrowDown" && matches.length) {
    event.preventDefault();
    highlightedTagIndex = (highlightedTagIndex + 1) % matches.length;
    renderTagTypeahead({ show: true });
    return;
  }

  if (event.key === "ArrowUp" && matches.length) {
    event.preventDefault();
    highlightedTagIndex =
      highlightedTagIndex <= 0 ? matches.length - 1 : highlightedTagIndex - 1;
    renderTagTypeahead({ show: true });
    return;
  }

  if (event.key === "Escape" && tagTypeaheadEl && !tagTypeaheadEl.classList.contains("hidden")) {
    event.preventDefault();
    event.stopPropagation();
    hideTagTypeahead();
    return;
  }

  if (event.key === "Enter" && !event.shiftKey && !event.ctrlKey && !event.metaKey) {
    event.preventDefault();
    if (highlightedTagIndex >= 0 && matches[highlightedTagIndex]) {
      chooseTag(matches[highlightedTagIndex]);
      return;
    }
    persistActiveTag(tagInput.value);
    hideTagTypeahead();
    termInput.focus();
    termInput.select();
  }
});

tagTypeaheadEl.addEventListener("mousedown", (event) => {
  event.preventDefault();
});

tagTypeaheadEl.addEventListener("click", (event) => {
  const option = event.target.closest(".typeahead-option");
  if (!option) {
    return;
  }
  const matches = getMatchingTags(tagInput.value);
  const tag = matches[Number(option.dataset.tagIndex)];
  if (tag) {
    chooseTag(tag);
  }
});

termInput.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.ctrlKey && !event.metaKey) {
    event.preventDefault();
    void submitCurrentWord();
  }
});

termInput.addEventListener("paste", (event) => {
  const pasted = event.clipboardData?.getData("text") || "";
  if (!pasted.includes("\t")) {
    return;
  }

  event.preventDefault();
  const [term, ...noteParts] = pasted.split("\t");
  termInput.value = term.trim();
  noteInput.value = noteParts.join(" ").trim();
});

document.addEventListener("keydown", (event) => {
  if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
    event.preventDefault();
    void submitCurrentWord();
    return;
  }

  if (event.altKey && event.key === "1") {
    event.preventDefault();
    tagInput.focus();
    tagInput.select();
    return;
  }

  if (event.altKey && event.key === "2") {
    event.preventDefault();
    termInput.focus();
    termInput.select();
    return;
  }

  if (event.altKey && event.key === "3") {
    event.preventDefault();
    noteInput.focus();
    noteInput.select();
    return;
  }

  if (event.key === "Escape") {
    event.preventDefault();
    if (!editModalEl.classList.contains("hidden")) {
      closeEditModal();
      return;
    }
    clearForm();
    return;
  }

  if (event.key === "ArrowUp" && document.activeElement === termInput && !termInput.value) {
    event.preventDefault();
    restoreLastSubmission();
  }
});

window.addEventListener("andiamo:server-auth", (event) => {
  const detail = AUTH.readServerAuthDetail(event);
  if (detail.status === "ready") {
    loadServerPasscode();
    if (!serverPasscode) {
      scheduleMissingPasscodeNotice();
      return;
    }
    showAppShell();
    updateWriteControls();
    void checkApiHealth();
    void Promise.all([refreshSidebar(), refreshTagSuggestions()]);
    return;
  }
  if (detail.status === "missing" && !serverPasscode) {
    AUTH.showUnavailableGate(authElements, AUTH.COPY.extensionMissingMessage);
  }
});

AUTH.showCheckingGate(authElements);
loadPersistedTag();
loadServerPasscode();
updateWriteControls();
if (serverPasscode) {
  void checkApiHealth();
  void Promise.all([refreshSidebar(), refreshTagSuggestions()]);
  termInput.focus();
} else {
  scheduleMissingPasscodeNotice();
}
