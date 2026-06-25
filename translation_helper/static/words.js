const CONSOLE_API_BASE_STORAGE_KEY = "words_console_api_base";
const AUTH = window.AndiamoAuth;

const state = {
  words: [],
  tags: [],
  selectedTag: "",
  search: "",
  preview: [],
  stats: {},
  b1Stats: {},
  apiKey: AUTH.loadStoredPasscode(),
};

const apiBase = resolveApiBase();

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
const apiTargetEl = document.getElementById("api-target");
const adminActionsEl = document.getElementById("admin-actions");
const refreshButton = document.getElementById("refresh-button");
const totalWordsEl = document.getElementById("total-words");
const dueNowEl = document.getElementById("due-now");
const b1CountEl = document.getElementById("b1-count");
const visibleCountEl = document.getElementById("visible-count");
const searchInput = document.getElementById("search-input");
const tagFilterList = document.getElementById("tag-filter-list");
const wordTableBody = document.getElementById("word-table-body");
const batchTagSelect = document.getElementById("batch-tag-select");
const previewButton = document.getElementById("preview-button");
const applyButton = document.getElementById("apply-button");
const batchStatus = document.getElementById("batch-status");
const previewCount = document.getElementById("preview-count");
const previewList = document.getElementById("preview-list");
let authBootstrapTimer = null;

function stripTrailingSlash(url) {
  return (url || "").replace(/\/+$/, "");
}

function resolveApiBase() {
  const params = new URLSearchParams(window.location.search);
  const origin = stripTrailingSlash(window.location.origin);
  const queryOverride = AUTH.resolveApiBaseOverride(params.get("api"), {
    pageOrigin: origin,
  });
  if (queryOverride.accepted) {
    localStorage.setItem(CONSOLE_API_BASE_STORAGE_KEY, queryOverride.base);
    return queryOverride.base;
  }
  if (params.get("api")) {
    console.warn("Ignoring unsafe Andiamo API override.");
  }

  const protocol = window.location.protocol;
  const host = window.location.hostname;
  const isLocalServer = (
    (protocol === "http:" || protocol === "https:") &&
    (host === "localhost" || host === "127.0.0.1" || host === "::1")
  );
  if (isLocalServer) {
    return origin;
  }

  const storedOverride = AUTH.resolveApiBaseOverride(
    localStorage.getItem(CONSOLE_API_BASE_STORAGE_KEY) || "",
    { pageOrigin: origin },
  );
  if (storedOverride.accepted) {
    return storedOverride.base;
  }

  return origin;
}

function apiUrl(path) {
  return `${apiBase}${path}`;
}

function escapeHtml(value) {
  const div = document.createElement("div");
  div.textContent = value || "";
  return div.innerHTML;
}

function renderApiTarget() {
  const target =
    apiBase === stripTrailingSlash(window.location.origin)
      ? "same server"
      : apiBase;
  apiTargetEl.textContent = target;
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
    if (state.apiKey) return;
    AUTH.showUnavailableGate(authElements);
  }, AUTH.BOOTSTRAP_TIMEOUT_MS);
}

function loadApiKey() {
  state.apiKey = AUTH.loadStoredPasscode();
  if (state.apiKey) {
    clearAuthBootstrapTimer();
  }
}

function clearStoredApiKey() {
  state.apiKey = "";
  AUTH.clearStoredPasscodes();
}

function handleAuthRejected() {
  clearAuthBootstrapTimer();
  clearStoredApiKey();
  adminActionsEl.classList.add("hidden");
  AUTH.showRejectedGate(authElements);
}

function renderAuthState() {
  adminActionsEl.classList.toggle("hidden", !state.apiKey);
  if (state.apiKey) {
    showAppShell();
  } else {
    AUTH.showCheckingGate(authElements);
    scheduleMissingPasscodeNotice();
  }
}

function setBatchStatus(message, mode = "") {
  batchStatus.textContent = message;
  batchStatus.dataset.mode = mode;
}

function setSafeBatchError(error, fallbackMessage) {
  console.error(fallbackMessage, error);
  setBatchStatus(fallbackMessage, "error");
}

function formatDueDate(value) {
  if (!value) {
    return "not scheduled";
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return value;
  }
  return date.toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

function b1MetadataFrom(word) {
  const metadata = word?.b1_metadata || {};
  return {
    ...metadata,
    priority: word?.priority || metadata.priority,
    b1_category: word?.b1_category || metadata.b1_category,
    b1_difficulty_tag: word?.b1_difficulty_tag || metadata.b1_difficulty_tag,
  };
}

function isProductionB1(word) {
  const priority = b1MetadataFrom(word).priority;
  return priority === "B1_CORE" || priority === "B1_PLUS";
}

function priorityLabel(priority) {
  if (priority === "B1_CORE") return "Core";
  if (priority === "B1_PLUS") return "Plus";
  if (priority === "B1_NA") return "NA";
  return "Unclassified";
}

function getFilteredWords() {
  const search = state.search.trim().toLowerCase();
  return state.words.filter((word) => {
    const tags = word.tags || [];
    const matchesTag = !state.selectedTag || tags.includes(state.selectedTag);
    const blob = [
      word.canonical_key,
      word.translation,
      word.example_sentence,
      tags.join(" "),
    ].join(" ").toLowerCase();
    return matchesTag && (!search || blob.includes(search));
  });
}

function renderStats() {
  const visible = getFilteredWords();
  const b1Count = state.words.filter(isProductionB1).length;
  totalWordsEl.textContent = state.stats.total_words ?? state.words.length;
  dueNowEl.textContent = state.stats.due_now ?? 0;
  b1CountEl.textContent = state.apiKey
    ? b1Count
    : state.b1Stats.total_words ?? "--";
  visibleCountEl.textContent = state.apiKey ? visible.length : "Locked";
}

function renderTags() {
  const locked = !state.apiKey;
  const disabled = locked ? "disabled aria-disabled=\"true\"" : "";
  const buttons = [
    `<button class="tag-filter ${state.selectedTag ? "" : "active"}" data-tag="" ${disabled}>All tags</button>`,
    ...state.tags.map((tag) => {
      const count = state.words.filter((word) => (word.tags || []).includes(tag)).length;
      const active = state.selectedTag === tag ? "active" : "";
      const countLabel = state.apiKey ? ` · ${count}` : "";
      return `<button class="tag-filter ${active}" data-tag="${escapeHtml(tag)}" ${disabled}>#${escapeHtml(tag)}${countLabel}</button>`;
    }),
  ];
  tagFilterList.innerHTML = buttons.join("");

  batchTagSelect.innerHTML = [
    `<option value="">All visible words</option>`,
    ...state.tags.map((tag) => `<option value="${escapeHtml(tag)}">#${escapeHtml(tag)}</option>`),
  ].join("");
  batchTagSelect.value = state.selectedTag;
}

function renderWordTable() {
  if (!state.apiKey) {
    wordTableBody.innerHTML = `
      <tr>
        <td colspan="5" class="empty locked-copy">
          Server access unavailable.
        </td>
      </tr>
    `;
    renderStats();
    return;
  }

  const visible = getFilteredWords();
  if (!visible.length) {
    wordTableBody.innerHTML = `
      <tr>
        <td colspan="5" class="empty">No words match the current filters.</td>
      </tr>
    `;
    renderStats();
    return;
  }

  wordTableBody.innerHTML = visible.map((word) => {
    const tags = (word.tags || [])
      .map((tag) => `<span class="a-pill">#${escapeHtml(tag)}</span>`)
      .join("");
    const b1 = b1MetadataFrom(word);
    const priority = b1.priority || "";
    const b1Badge = priority
      ? `<span class="a-pill priority" data-priority="${escapeHtml(priority)}">${escapeHtml(priorityLabel(priority))}</span>`
      : `<span class="a-pill">Unclassified</span>`;
    const b1Category = b1.b1_category
      ? `<div class="srs-cell">${escapeHtml(b1.b1_category)} · ${escapeHtml(b1.b1_difficulty_tag || "")}</div>`
      : "";

    return `
      <tr>
        <td class="word-cell">
          <strong>${escapeHtml(word.canonical_key)}</strong>
          <small>first seen ${escapeHtml(formatDueDate(word.first_seen_at))}</small>
        </td>
        <td>${escapeHtml(word.translation || "No translation")}</td>
        <td><div class="tag-stack">${tags || `<span class="srs-cell">No tags</span>`}</div></td>
        <td class="srs-cell">
          ${escapeHtml(String(word.lookup_count || 0))} lookups ·
          ${escapeHtml(String(word.review_count || 0))} reviews<br />
          due ${escapeHtml(formatDueDate(word.next_review_at))}
        </td>
        <td>${b1Badge}${b1Category}</td>
      </tr>
    `;
  }).join("");
  renderStats();
}

function renderPreview() {
  previewCount.textContent = state.preview.length;
  applyButton.disabled = !state.apiKey || state.preview.length === 0;

  if (!state.apiKey) {
    previewList.innerHTML = `<p class="empty">Unlock admin actions to run B1 category previews.</p>`;
    return;
  }

  if (!state.preview.length) {
    previewList.innerHTML = `<p class="empty">Run a preview to see candidates.</p>`;
    return;
  }

  previewList.innerHTML = state.preview.map((item) => {
    const meta = b1MetadataFrom(item);
    const priority = meta.priority || "";
    return `
      <article class="preview-item">
        <div>
          <strong>${escapeHtml(item.canonical_key)}</strong>
          <span class="a-pill ${priority ? "priority" : ""}" data-priority="${escapeHtml(priority)}">${escapeHtml(priorityLabel(priority))}</span>
        </div>
        <p>${escapeHtml(item.translation || "No translation")}</p>
        <p>${escapeHtml(meta.b1_category || "uncategorized")} · confidence ${escapeHtml(String(meta.b1_priority_confidence || 0))}</p>
        <p>${escapeHtml(meta.b1_priority_reason || "")}</p>
      </article>
    `;
  }).join("");
}

function renderAll() {
  renderTags();
  renderWordTable();
  renderPreview();
}

function withAuth(options = {}) {
  return { ...options, headers: AUTH.authHeaders(state.apiKey, options.headers || {}) };
}

async function fetchJson(path, options = {}) {
  const response = await fetch(apiUrl(path), withAuth(options));
  const payload = await response.json();
  if (response.status === 401) {
    const error = new Error(payload.error || "Server access rejected.");
    error.status = response.status;
    handleAuthRejected();
    throw error;
  }
  if (!response.ok || payload.error) {
    const error = new Error(payload.error || `Request failed: ${path}`);
    error.status = response.status;
    throw error;
  }
  return payload;
}

async function loadConsoleData() {
  if (!state.apiKey) {
    state.tags = [];
    state.stats = {};
    state.b1Stats = {};
    state.words = [];
    state.preview = [];
    renderAll();
    renderAuthState();
    return;
  }

  try {
    setBatchStatus("Loading words...");
    const [tagsPayload, statsPayload, b1StatsPayload] = await Promise.all([
      fetchJson("/srs/tags"),
      fetchJson("/srs/stats"),
      fetchJson("/srs/stats?b1_priorities=B1_CORE,B1_PLUS"),
    ]);

    state.tags = tagsPayload.tags || [];
    state.stats = statsPayload || {};
    state.b1Stats = b1StatsPayload || {};

    const wordsPayload = await fetchJson("/srs/words?category=all");
    state.words = wordsPayload.words || [];
    setBatchStatus("Words loaded.", "success");
    renderAuthState();
  } catch (error) {
    state.words = [];
    state.preview = [];
    if (error.status === 401) {
      setBatchStatus("");
    } else {
      setSafeBatchError(error, "Could not load console data. Please try again.");
    }
  }
  renderAll();
}

async function previewB1Batch() {
  if (!state.apiKey) {
    AUTH.showUnavailableGate(authElements);
    return;
  }
  const selectedTag = batchTagSelect.value || state.selectedTag;
  setBatchStatus("Running B1 preview...");
  previewButton.disabled = true;
  applyButton.disabled = true;
  state.preview = [];
  renderPreview();

  try {
    const payload = await fetchJson("/srs/b1/preview", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(selectedTag ? { tags: [selectedTag] } : {
        canonical_keys: getFilteredWords().map((word) => word.canonical_key),
      }),
    });
    state.preview = payload.classifications || [];
    setBatchStatus(
      `Preview complete: ${payload.b1_practice_count ?? payload.high_priority_count ?? 0} practice words and ${payload.b1_na_count ?? 0} NA from ${payload.count || 0} words.`,
      "success",
    );
    renderPreview();
  } catch (error) {
    setSafeBatchError(error, "Preview failed. Please try again.");
  } finally {
    previewButton.disabled = false;
  }
}

async function applyB1Batch() {
  if (!state.apiKey) {
    AUTH.showUnavailableGate(authElements);
    return;
  }
  const classifications = state.preview;
  if (!classifications.length) {
    setBatchStatus("Nothing to apply.", "error");
    return;
  }

  setBatchStatus("Applying B1 categories...");
  applyButton.disabled = true;
  previewButton.disabled = true;
  try {
    const payload = await fetchJson("/srs/b1/apply", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ classifications }),
    });
    setBatchStatus(`Applied B1 categories to ${payload.applied_count || 0} words.`, "success");
    await loadConsoleData();
  } catch (error) {
    setSafeBatchError(error, "Apply failed. Please try again.");
  } finally {
    previewButton.disabled = false;
  }
}

tagFilterList.addEventListener("click", (event) => {
  const button = event.target.closest("[data-tag]");
  if (!button) {
    return;
  }
  state.selectedTag = button.dataset.tag || "";
  batchTagSelect.value = state.selectedTag;
  renderAll();
});

batchTagSelect.addEventListener("change", () => {
  state.selectedTag = batchTagSelect.value;
  renderAll();
});

searchInput.addEventListener("input", () => {
  state.search = searchInput.value;
  renderWordTable();
});

refreshButton.addEventListener("click", () => {
  void loadConsoleData();
});

previewButton.addEventListener("click", () => {
  void previewB1Batch();
});

applyButton.addEventListener("click", () => {
  void applyB1Batch();
});

window.addEventListener("andiamo:server-auth", (event) => {
  const detail = AUTH.readServerAuthDetail(event);
  if (detail.status === "ready") {
    loadApiKey();
    renderAuthState();
    if (state.apiKey) {
      void loadConsoleData();
    }
    return;
  }
  if (detail.status === "missing" && !state.apiKey) {
    AUTH.showUnavailableGate(authElements, AUTH.COPY.extensionMissingMessage);
  }
});

AUTH.showCheckingGate(authElements);
renderApiTarget();
loadApiKey();
renderAuthState();
if (state.apiKey) {
  void loadConsoleData().catch((error) => {
    if (error.status !== 401) {
      setSafeBatchError(error, "Could not load console data. Please try again.");
    }
  });
}
