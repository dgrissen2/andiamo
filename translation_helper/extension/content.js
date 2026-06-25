// Create container for the popup
const container = document.createElement('div');
container.id = 'italian-analyzer-root';
container.setAttribute('tabindex', '-1');
document.body.appendChild(container);

const B1_LEVELS = [
    { priority: 'B1_CORE', label: 'Core' },
    { priority: 'B1_PLUS', label: 'Plus' },
    { priority: 'B1_NA', label: 'NA' }
];
const MAX_SELECTION_CHARS = 500;
const INVALID_SERVER_URL_MESSAGE = 'Open Andiamo extension options and use HTTPS or localhost.';
const MISSING_SERVER_PASSCODE_MESSAGE = 'Enter the Andiamo server passcode to continue.';
const REJECTED_SERVER_PASSCODE_MESSAGE = 'That server passcode was rejected. Enter it again.';
const ANALYZE_FAILURE_MESSAGE = "Andiamo couldn't reach the server. Check the server URL or try again.";
const ANALYZE_SERVER_FAILURE_MESSAGE = "The Andiamo server couldn't analyze that selection. Try a shorter Italian word or phrase.";
const ANALYZE_RESPONSE_FAILURE_MESSAGE = 'The Andiamo server returned an unreadable response. Try again.';
const SELECTION_TOO_LONG_MESSAGE = 'Select a shorter Italian word or phrase before analyzing.';
const MANUAL_B1_PRIORITY_SOURCE = 'capture_webapp:manual_override';
const B1_REFRESH_INTERVAL_MS = 1500;
const B1_REFRESH_ATTEMPTS = 10;
const ANDIAMO_WEB_APP_PATHS = new Set(['/capture', '/console', '/conjugation']);
const ANDIAMO_WEB_PASSCODE_KEYS = ['andiamo_server_passcode', 'words_console_api_key'];
const ANDIAMO_WEB_API_BASE_KEYS = ['conjugation_api_base', 'words_console_api_base'];
let _activePopupToken = 0;

function createAnalyzeError(kind, detail) {
    const error = new Error(detail || kind);
    error.kind = kind;
    return error;
}

function getAnalyzeFailureMessage(error) {
    if (error && error.kind === 'auth') {
        return MISSING_SERVER_PASSCODE_MESSAGE;
    }
    if (error && error.kind === 'server') {
        return ANALYZE_SERVER_FAILURE_MESSAGE;
    }
    if (error && error.kind === 'response') {
        return ANALYZE_RESPONSE_FAILURE_MESSAGE;
    }
    return ANALYZE_FAILURE_MESSAGE;
}

// Sanitize strings before innerHTML interpolation to prevent XSS from LLM output
function escapeHtml(s) {
    if (!s) return '';
    const div = document.createElement('div');
    div.textContent = s;
    return div.innerHTML;
}

// Hide function
function hidePopup() {
    _activePopupToken += 1;
    container.style.display = 'none';
    container.innerHTML = '';
}

function isB1Priority(priority) {
    return B1_LEVELS.some(level => level.priority === priority);
}

function normalizeB1Priority(priority) {
    return isB1Priority(priority) ? priority : null;
}

function getB1Metadata(data) {
    const metadata = data && data.b1_metadata && typeof data.b1_metadata === 'object'
        ? data.b1_metadata
        : {};
    return metadata;
}

function hasB1Metadata(data) {
    return Boolean(normalizeB1Priority(getB1Metadata(data).priority));
}

function getB1Priority(data) {
    const metadata = getB1Metadata(data);
    return normalizeB1Priority(metadata.priority)
        || normalizeB1Priority(data && data.priority)
        || 'B1_NA';
}

function getB1Reason(data) {
    const metadata = getB1Metadata(data);
    if (metadata.b1_priority_reason) {
        return metadata.b1_priority_reason;
    }
    if (hasB1Metadata(data)) {
        return 'Suggested from the B1 exam scenario rules.';
    }
    return 'Save to run the B1 exam scenario rules.';
}

function isB1SecondPassPending(value) {
    return getB1Metadata(value).b1_second_pass_status === 'pending';
}

function isCurrentPopup(data) {
    return data && data._popupToken === _activePopupToken;
}

function wait(ms) {
    return new Promise(resolve => setTimeout(resolve, ms));
}

function getCollectionText(data, fallbackText) {
    const collectionText = data && typeof data.collection_text === 'string'
        ? data.collection_text.trim()
        : '';
    return collectionText || fallbackText;
}

function authHeaders(serverPasscode, extraHeaders = {}) {
    return serverPasscode
        ? { ...extraHeaders, 'X-API-Key': serverPasscode }
        : { ...extraHeaders };
}

function storeServerPasscode(serverPasscode) {
    return new Promise((resolve) => {
        chrome.storage.local.set({ serverPasscode }, resolve);
    });
}

function storeGeneratedServerPasscode(serverPasscode) {
    return new Promise((resolve) => {
        chrome.storage.local.set({
            serverPasscode,
            generatedServerPasscode: serverPasscode
        }, resolve);
    });
}

function clearServerPasscode() {
    return new Promise((resolve) => {
        chrome.storage.local.remove('serverPasscode', resolve);
    });
}

async function promptForServerPasscode(message = MISSING_SERVER_PASSCODE_MESSAGE) {
    const entered = window.prompt(message, '');
    const serverPasscode = (entered || '').trim();
    if (!serverPasscode) {
        return '';
    }
    await storeServerPasscode(serverPasscode);
    return serverPasscode;
}

function getGeneratedLocalConfig() {
    return new Promise((resolve) => {
        if (typeof chrome === 'undefined' || !chrome.runtime?.sendMessage) {
            resolve({});
            return;
        }
        chrome.runtime.sendMessage({ action: 'get_andiamo_local_config' }, (response) => {
            if (chrome.runtime.lastError) {
                resolve({});
                return;
            }
            resolve(response && typeof response === 'object' ? response : {});
        });
    });
}

async function fetchWithServerAuth(serverUrl, path, serverPasscode, options = {}) {
    let activePasscode = serverPasscode;
    let response = await fetch(`${serverUrl}${path}`, {
        ...options,
        headers: authHeaders(activePasscode, options.headers || {})
    });

    if (response.status !== 401) {
        return { response, serverPasscode: activePasscode };
    }

    await clearServerPasscode();
    activePasscode = await promptForServerPasscode(REJECTED_SERVER_PASSCODE_MESSAGE);
    if (!activePasscode) {
        return { response, serverPasscode: '' };
    }

    response = await fetch(`${serverUrl}${path}`, {
        ...options,
        headers: authHeaders(activePasscode, options.headers || {})
    });
    return { response, serverPasscode: activePasscode };
}

async function fetchRecentB1Entry(serverUrl, serverPasscode, canonicalKey) {
    const response = await fetch(`${serverUrl}/recent?limit=30`, {
        headers: authHeaders(serverPasscode)
    });
    if (!response.ok) {
        return null;
    }
    const payload = await response.json();
    const words = Array.isArray(payload.words) ? payload.words : [];
    return words.find(word => word.canonical_key === canonicalKey) || null;
}

async function pollB1SecondPass(data, serverUrl, serverPasscode, canonicalKey) {
    for (let attempt = 0; attempt < B1_REFRESH_ATTEMPTS; attempt += 1) {
        await wait(B1_REFRESH_INTERVAL_MS);
        if (!isCurrentPopup(data)) {
            return;
        }

        try {
            const recent = await fetchRecentB1Entry(serverUrl, serverPasscode, canonicalKey);
            if (!recent || isB1SecondPassPending(recent)) {
                continue;
            }

            applySrsB1Result(data, {
                canonical_key: canonicalKey,
                priority: recent.priority,
                b1_metadata: recent.b1_metadata
            });
            if (getB1Metadata(recent).b1_second_pass_status === 'failed') {
                setSaveStatus("Saved. B1 check didn't finish.", 'save-status-error');
            } else {
                setSaveStatus(`Saved. B1 category updated to ${recent.priority}.`, 'save-status-accent');
            }
            return;
        } catch (e) {
            // Try again; the save itself has already succeeded.
        }
    }

    if (isCurrentPopup(data)) {
        setSaveStatus('Saved. B1 check is still running.', 'save-status-muted');
    }
}

function buildLevelPickerHtml(data) {
    const selected = getB1Priority(data);
    const reason = getB1Reason(data);
    return `
        <div class="level-picker" aria-label="B1 priority">
            <div class="level-picker-header">
                <span>Suggested level</span>
                <small>${escapeHtml(selected.replace('B1_', ''))}</small>
            </div>
            <div class="level-choice-row">
                ${B1_LEVELS.map(level => `
                    <button
                        type="button"
                        class="level-choice${level.priority === selected ? ' active' : ''}"
                        data-priority="${level.priority}"
                        aria-pressed="${level.priority === selected ? 'true' : 'false'}"
                    >${escapeHtml(level.label)}</button>
                `).join('')}
            </div>
            <div class="level-reason">${escapeHtml(reason)}</div>
        </div>
    `;
}

function buildManualB1Metadata(data, priority) {
    const cleanPriority = normalizeB1Priority(priority) || 'B1_NA';
    const existing = getB1Metadata(data);
    return {
        ...existing,
        priority: cleanPriority,
        b1_exam_priority: cleanPriority !== 'B1_NA',
        b1_category: existing.b1_category || 'uncategorized',
        b1_difficulty_tag: cleanPriority,
        b1_exam_frequency: cleanPriority === 'B1_CORE' ? 5 : cleanPriority === 'B1_PLUS' ? 3 : 0,
        b1_priority_reason: 'Manual Chrome extension override before save.',
        b1_priority_confidence: 1.0,
        b1_priority_source: MANUAL_B1_PRIORITY_SOURCE,
        b1_priority_reviewed_at: new Date().toISOString()
    };
}

function renderLevelPickerState(data) {
    const priority = getB1Priority(data);
    container.querySelectorAll('.level-choice').forEach(button => {
        const active = button.dataset.priority === priority;
        button.classList.toggle('active', active);
        button.setAttribute('aria-pressed', active ? 'true' : 'false');
    });
    const header = container.querySelector('.level-picker-header small');
    if (header) {
        header.textContent = priority.replace('B1_', '');
    }
    const reason = container.querySelector('.level-reason');
    if (reason) {
        reason.textContent = getB1Reason(data);
    }
}

function setLevelPickerDisabled(disabled) {
    container.querySelectorAll('.level-choice').forEach(button => {
        button.disabled = disabled;
    });
}

function setSaveStatus(message, statusClass = 'save-status-muted') {
    const statusDiv = container.querySelector('#save-status');
    if (!statusDiv) {
        return;
    }
    statusDiv.textContent = message;
    statusDiv.classList.remove(
        'save-status-muted',
        'save-status-accent',
        'save-status-success',
        'save-status-error'
    );
    statusDiv.classList.add(statusClass);
}

function applyLevelChoice(data, priority) {
    const cleanPriority = normalizeB1Priority(priority);
    if (!cleanPriority) {
        return;
    }
    data._selectedPriority = cleanPriority;
    data._priorityTouched = true;
    data.priority = cleanPriority;
    data.b1_metadata = buildManualB1Metadata(data, cleanPriority);
    renderLevelPickerState(data);
}

function applySrsB1Result(data, srs) {
    if (!srs) {
        return;
    }
    data._saved = true;
    data._srsCanonicalKey = srs.canonical_key || data._srsCanonicalKey;
    if (srs.priority) {
        data.priority = srs.priority;
    }
    if (srs.b1_metadata && typeof srs.b1_metadata === 'object') {
        data.b1_metadata = srs.b1_metadata;
    }
    data._selectedPriority = getB1Priority(data);
    data._priorityTouched = false;
    renderLevelPickerState(data);
}

function buildSavePayload(data, originalText) {
    const collectionText = getCollectionText(data, originalText);
    const saveData = {
        ...data,
        original_text: collectionText
    };

    if (data._priorityTouched) {
        const priority = data._selectedPriority || getB1Priority(data);
        saveData.priority = priority;
        saveData.b1_metadata = buildManualB1Metadata(data, priority);
    } else if (hasB1Metadata(data)) {
        saveData.priority = getB1Priority(data);
        saveData.b1_metadata = getB1Metadata(data);
    } else {
        delete saveData.priority;
        delete saveData.b1_metadata;
    }

    Object.keys(saveData)
        .filter(key => key.startsWith('_'))
        .forEach(key => delete saveData[key]);

    return saveData;
}

async function markSavedB1Priority(data, priority) {
    const cleanPriority = normalizeB1Priority(priority);
    const canonicalKey = data._srsCanonicalKey;
    if (!cleanPriority || !canonicalKey) {
        return;
    }

    setLevelPickerDisabled(true);
    setSaveStatus(`Updating ${cleanPriority}...`, 'save-status-muted');

    const { serverUrl, serverPasscode } = await getServerConfig({ promptForPasscode: true });
    if (!serverUrl) {
        setSaveStatus(INVALID_SERVER_URL_MESSAGE, 'save-status-error');
        setLevelPickerDisabled(false);
        return;
    }
    if (!serverPasscode) {
        setSaveStatus(MISSING_SERVER_PASSCODE_MESSAGE, 'save-status-error');
        setLevelPickerDisabled(false);
        return;
    }
    try {
        const { response } = await fetchWithServerAuth(serverUrl, '/srs/b1/mark', serverPasscode, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ canonical_key: canonicalKey, priority: cleanPriority })
        });
        if (response.status === 401) {
            setSaveStatus(MISSING_SERVER_PASSCODE_MESSAGE, 'save-status-error');
            return;
        }
        const result = await response.json();
        if (!response.ok || result.error) {
            throw new Error(result.error || "Couldn't update B1 level.");
        }
        applySrsB1Result(data, {
            canonical_key: canonicalKey,
            priority: result.priority,
            b1_metadata: result.b1_metadata
        });
        setSaveStatus(`Updated to ${result.priority || cleanPriority}.`, 'save-status-accent');
    } catch (e) {
        renderLevelPickerState(data);
        console.warn('Andiamo B1 level update failed:', e);
        setSaveStatus("Couldn't update B1 level.", 'save-status-error');
    } finally {
        setLevelPickerDisabled(false);
    }
}

async function handleLevelChoice(data, priority) {
    if (data._saved && data._srsCanonicalKey) {
        await markSavedB1Priority(data, priority);
        return;
    }
    applyLevelChoice(data, priority);
}

function moveLevelChoiceFocus(direction) {
    const buttons = Array.from(container.querySelectorAll('.level-choice'));
    if (!buttons.length) {
        return;
    }

    const focusedIndex = buttons.findIndex(button => button === document.activeElement);
    const activeIndex = buttons.findIndex(button => button.classList.contains('active'));
    const currentIndex = focusedIndex >= 0 ? focusedIndex : Math.max(activeIndex, 0);
    const nextIndex = (currentIndex + direction + buttons.length) % buttons.length;
    buttons[nextIndex].focus();
}

function handleLevelChoiceArrowKey(e) {
    const keyDirection = {
        ArrowLeft: -1,
        ArrowUp: -1,
        ArrowRight: 1,
        ArrowDown: 1
    };
    const direction = keyDirection[e.key];
    if (!direction) {
        return false;
    }

    e.preventDefault();
    e.stopPropagation();
    moveLevelChoiceFocus(direction);
    return true;
}

// Show Loading
function showLoading(x, y) {
    container.style.display = 'block';
    container.style.top = `${y + 10}px`;
    container.style.left = `${x}px`;
    container.innerHTML = `
        <div class="italian-popup loading">
            <div class="andiamo-mini-brand">
                <span class="andiamo-mark">A</span>
                <span>andiamo</span>
            </div>
            <div class="loading-copy">Analyzing selection...</div>
        </div>
    `;
    container.focus();
}

// Track active keyboard handler so we can clean it up on re-entry
let _activeKeydownHandler = null;
function _cleanupActiveKeyboard() {
    if (_activeKeydownHandler) {
        document.removeEventListener('keydown', _activeKeydownHandler, true);
        _activeKeydownHandler = null;
    }
}

function showAnalyzeError(message, x, y) {
    _cleanupActiveKeyboard();
    let popupX = x;
    let popupY = y;
    if (typeof popupX !== 'number' || typeof popupY !== 'number') {
        container.style.position = 'fixed';
        popupX = window.innerWidth / 2 - 160;
        popupY = window.innerHeight / 3;
    }
    container.style.top = `${popupY + 10}px`;
    container.style.left = `${popupX}px`;
    container.style.display = 'block';
    container.innerHTML = `
        <div class="italian-popup error">
            <div class="andiamo-mini-brand">
                <span class="andiamo-mark">A</span>
                <span>andiamo</span>
            </div>
            <strong>We couldn't analyze that.</strong>
            <p>${escapeHtml(message)}</p>
        </div>
    `;
    container.focus();
}

// Show Result
function showResult(data, x, y) {
    // Clean up any stacked keyboard listener from a previous showResult call
    _cleanupActiveKeyboard();

    const isVerb = data.verb_analysis && data.verb_analysis.is_verb;
    data._popupToken = ++_activePopupToken;
    data._selectedPriority = getB1Priority(data);
    data._priorityTouched = false;

    let verbHtml = '';
    if (isVerb) {
        const v = data.verb_analysis;
        verbHtml = `
            <div class="verb-info">
                <strong>Verb:</strong> ${escapeHtml(v.infinitive)} <br>
                <strong>Tense:</strong> ${escapeHtml(v.tense_description)} <br>
                ${v.irregular_present ? `<span class="warning">Irregular: ${escapeHtml(v.irregular_present)}</span><br>` : ''}
                ${v.past_participle ? `<strong>Participle:</strong> ${escapeHtml(v.past_participle)}<br>` : ''}
                ${v.passato_prossimo_auxiliary ? `<strong>Auxiliary:</strong> ${escapeHtml(v.passato_prossimo_auxiliary)}` : ''}
            </div>
        `;
    }

    container.innerHTML = `
        <div class="italian-popup result">
            <button class="close-btn" aria-label="Close">&times;</button>
            <div class="andiamo-mini-brand">
                <span class="andiamo-mark">A</span>
                <span>andiamo</span>
            </div>
            <div class="selected-word">
                <span>${escapeHtml(data._originalText)}</span>
            </div>
            <div class="translation">
                <strong>${escapeHtml(data.translation)}</strong>
            </div>
            ${verbHtml}
            <div class="example">
                <em>"${escapeHtml(data.example_sentence)}"</em><br>
                ${escapeHtml(data.example_translation)}
            </div>
            ${buildLevelPickerHtml(data)}
            <button id="save-btn">Save word</button>
            <div class="save-shortcut-hint">Command+Enter to save</div>
            <div id="save-status"></div>
        </div>
    `;

    // Re-position if needed (basic check)
    container.style.top = `${y + 10}px`;
    container.style.left = `${x}px`;

    // Keyboard shortcuts: arrows focus B1 choices, Enter saves unless focused on a choice.
    let hasSaved = false;
    const handleResultKeydown = (e) => {
        if (handleLevelChoiceArrowKey(e)) {
            return;
        }
        if (e.key === 'Enter' && e.metaKey && !hasSaved) {
            e.preventDefault();
            e.stopPropagation();
            hasSaved = true;
            saveWord(data, data._originalText);
            return;
        }
        if (e.key === 'Enter' && e.target && e.target.closest && e.target.closest('.level-choice')) {
            return;
        }
        if (e.key === 'Enter' && !hasSaved) {
            e.preventDefault();
            e.stopPropagation();
            hasSaved = true;
            saveWord(data, data._originalText);
        } else if (e.key === 'Escape') {
            e.preventDefault();
            e.stopPropagation();
            _cleanupActiveKeyboard();
            hidePopup();
        }
    };
    _activeKeydownHandler = handleResultKeydown;
    document.addEventListener('keydown', handleResultKeydown, true);
    container.focus();

    // Event Listeners
    container.querySelector('.close-btn').addEventListener('click', () => {
        _cleanupActiveKeyboard();
        hidePopup();
    });
    container.querySelector('#save-btn').addEventListener('click', () => {
        if (!hasSaved) {
            hasSaved = true;
            saveWord(data, data._originalText);
        }
    });
    container.querySelectorAll('.level-choice').forEach(button => {
        button.addEventListener('click', () => {
            handleLevelChoice(data, button.dataset.priority);
        });
    });
}

async function saveWord(data, originalText) {
    // Include original Italian text in save payload
    const saveData = buildSavePayload(data, originalText);
    setSaveStatus("Saving...", 'save-status-muted');

    const { serverUrl, serverPasscode } = await getServerConfig({ promptForPasscode: true });
    if (!serverUrl) {
        setSaveStatus(INVALID_SERVER_URL_MESSAGE, 'save-status-error');
        return;
    }
    if (!serverPasscode) {
        setSaveStatus(MISSING_SERVER_PASSCODE_MESSAGE, 'save-status-error');
        return;
    }

    try {
        const { response, serverPasscode: activePasscode } = await fetchWithServerAuth(serverUrl, '/save', serverPasscode, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(saveData)
        });
        if (response.status === 401) {
            setSaveStatus(MISSING_SERVER_PASSCODE_MESSAGE, 'save-status-error');
            return;
        }
        const result = await response.json();
        if (response.ok) {
            const srs = result.srs;
            applySrsB1Result(data, srs);
            const priorityText = srs && srs.priority ? ` ${srs.priority}.` : '';
            if (srs && isB1SecondPassPending(srs)) {
                setSaveStatus('Saved. Running B1 check...', 'save-status-accent');
                pollB1SecondPass(data, serverUrl, activePasscode, srs.canonical_key);
            } else if (srs && srs.lookup_count > 1) {
                setSaveStatus(`Saved.${priorityText} Lookup ${srs.lookup_count} — due for review.`, 'save-status-accent');
            } else {
                setSaveStatus(`Saved.${priorityText}`, 'save-status-success');
            }
        } else {
            setSaveStatus("We couldn't save this word.", 'save-status-error');
        }
    } catch (e) {
        console.warn('Andiamo save failed:', e);
        setSaveStatus("Network error.", 'save-status-error');
    }
}

// Get Server URL from sync storage and passcode from local-only storage.
async function getServerConfig({ promptForPasscode = false } = {}) {
    const localConfig = await getGeneratedLocalConfig();
    const defaultServerUrl = localConfig.serverUrl || await AndiamoUrl.getDefaultServerUrl();
    return new Promise((resolve) => {
        chrome.storage.sync.get(['serverUrl'], (syncResult) => {
            chrome.storage.local.get(['serverPasscode', 'generatedServerPasscode'], (localResult) => {
                const normalized = AndiamoUrl.normalizeServerUrl(
                    syncResult.serverUrl || defaultServerUrl,
                    defaultServerUrl
                );
                const generatedPasscode = (localConfig.serverPasscode || '').trim();
                const storedPasscode = (localResult.serverPasscode || '').trim();
                const lastGeneratedPasscode = (
                    localResult.generatedServerPasscode || ''
                ).trim();
                const config = {
                    serverUrl: normalized.ok ? normalized.url : null,
                    generatedPasscode,
                    shouldStoreGeneratedPasscode: Boolean(
                        generatedPasscode && generatedPasscode !== lastGeneratedPasscode
                    ),
                    serverPasscode: (
                        generatedPasscode && generatedPasscode !== lastGeneratedPasscode
                            ? generatedPasscode
                            : storedPasscode || generatedPasscode
                    )
                };
                resolve(config);
            });
        });
    }).then(async (config) => {
        if (config.shouldStoreGeneratedPasscode) {
            await storeGeneratedServerPasscode(config.generatedPasscode);
        }
        if (config.serverUrl && !config.serverPasscode && promptForPasscode) {
            return {
                ...config,
                serverPasscode: await promptForServerPasscode()
            };
        }
        return config;
    });
}

function isHostedAndiamoPage(serverUrl) {
    if (!serverUrl) {
        return false;
    }
    try {
        const configured = new URL(serverUrl);
        return (
            configured.origin === window.location.origin
            && ANDIAMO_WEB_APP_PATHS.has(window.location.pathname.replace(/\/+$/, '') || '/')
        );
    } catch (_error) {
        return false;
    }
}

function notifyHostedAndiamoPage(detail) {
    window.dispatchEvent(new CustomEvent('andiamo:server-auth', {
        detail: JSON.stringify(detail)
    }));
}

async function bootstrapHostedAndiamoPageAuth() {
    const config = await getServerConfig({ promptForPasscode: false });
    if (!isHostedAndiamoPage(config.serverUrl)) {
        return;
    }

    if (!config.serverPasscode) {
        notifyHostedAndiamoPage({
            status: 'missing',
            source: 'chrome-extension',
            serverUrl: config.serverUrl || ''
        });
        return;
    }

    for (const key of ANDIAMO_WEB_PASSCODE_KEYS) {
        window.localStorage.setItem(key, config.serverPasscode);
    }
    for (const key of ANDIAMO_WEB_API_BASE_KEYS) {
        window.localStorage.setItem(key, config.serverUrl);
    }
    notifyHostedAndiamoPage({
        status: 'ready',
        source: 'chrome-extension',
        serverUrl: config.serverUrl
    });
}

void bootstrapHostedAndiamoPageAuth();

// Handle Messages
chrome.runtime.onMessage.addListener(async (request, sender, sendResponse) => {
    if (request.action === "analyze" || request.action === "analyze_selection_command") {
        const selection = window.getSelection();
        const text = request.text || selection.toString().trim();

        if (!text) return;

        // Get coordinates for popup
        let x = 0, y = 0;
        let useFixedPosition = false;

        if (selection.rangeCount > 0) {
            const range = selection.getRangeAt(0);
            const rect = range.getBoundingClientRect();
            if (rect.width > 0 || rect.height > 0) {
                x = rect.left + window.scrollX;
                y = rect.bottom + window.scrollY;
            }
        }

        // Fallback: center in viewport when coords unavailable (PDF pages)
        if (x === 0 && y === 0) {
            useFixedPosition = true;
            x = window.innerWidth / 2 - 160;
            y = window.innerHeight / 3;
        }

        container.style.position = useFixedPosition ? 'fixed' : 'absolute';

        if (text.length > MAX_SELECTION_CHARS) {
            showAnalyzeError(SELECTION_TOO_LONG_MESSAGE, x, y);
            return;
        }

        const { serverUrl, serverPasscode } = await getServerConfig({ promptForPasscode: true });
        if (!serverUrl) {
            showAnalyzeError(INVALID_SERVER_URL_MESSAGE, x, y);
            return;
        }
        if (!serverPasscode) {
            showAnalyzeError(MISSING_SERVER_PASSCODE_MESSAGE, x, y);
            return;
        }

        showLoading(x, y);

        try {
            const { response } = await fetchWithServerAuth(serverUrl, '/analyze', serverPasscode, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ text: text })
            });
            if (response.status === 401) {
                throw createAnalyzeError('auth', 'server_passcode_required');
            }
            if (!response.ok) {
                throw createAnalyzeError('server', `server_error_${response.status}`);
            }

            let data;
            try {
                data = await response.json();
            } catch (error) {
                throw createAnalyzeError('response', error.message);
            }

            if (data.error) throw createAnalyzeError('server', data.error);
            // Attach original text for saving later
            data._originalText = text;
            showResult(data, x, y);

        } catch (error) {
            console.warn('Andiamo analyze failed:', error);
            showAnalyzeError(getAnalyzeFailureMessage(error), x, y);
        }
    }
});
