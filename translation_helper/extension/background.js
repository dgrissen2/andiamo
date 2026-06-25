const CONTEXT_MENU_ID = "capture-andiamo";

function createContextMenu() {
    chrome.contextMenus.create({
        id: CONTEXT_MENU_ID,
        title: "Capture with Andiamo",
        contexts: ["selection"]
    }, () => {
        const error = chrome.runtime.lastError;
        if (error) {
            console.warn('Andiamo context menu setup failed:', error.message || error);
        }
    });
}

// Create Context Menu on install. Reloading an unpacked extension can leave the
// previous menu id around briefly, so rebuild our menu before creating it.
chrome.runtime.onInstalled.addListener(() => {
    chrome.contextMenus.removeAll(createContextMenu);
});

function showUnsupportedBadge(tabId) {
    if (!chrome.action || tabId == null) return;

    chrome.action.setBadgeBackgroundColor({ tabId: tabId, color: '#B84444' });
    chrome.action.setBadgeText({ tabId: tabId, text: '!' });
    setTimeout(() => {
        chrome.action.setBadgeText({ tabId: tabId, text: '' });
    }, 1600);
}

function sendAnalyzeMessage(tabId, payload) {
    if (tabId == null) return;
    chrome.tabs.sendMessage(tabId, payload, () => {
        const error = chrome.runtime.lastError;
        if (!error) return;

        // Some Chrome pages, PDFs, or file URLs may not have an injected content script.
        // Suppress those expected no-receiver failures, but keep unexpected messaging
        // failures visible for extension debugging.
        const message = typeof error.message === 'string' ? error.message : '';
        if (message.includes('Receiving end does not exist')) {
            showUnsupportedBadge(tabId);
            return;
        }

        console.warn('Andiamo message failed:', message || error);
    });
}

async function readLocalConfig() {
    try {
        const response = await fetch(chrome.runtime.getURL('local-config.json'), {
            cache: 'no-store'
        });
        if (!response.ok) {
            return {};
        }
        const config = await response.json();
        return config && typeof config === 'object' ? config : {};
    } catch (_error) {
        return {};
    }
}

chrome.runtime.onMessage.addListener((request, sender, sendResponse) => {
    if (request?.action !== 'get_andiamo_local_config') {
        return false;
    }

    readLocalConfig().then((config) => {
        sendResponse({
            serverUrl: typeof config.serverUrl === 'string' ? config.serverUrl : '',
            serverPasscode: typeof config.serverPasscode === 'string'
                ? config.serverPasscode
                : ''
        });
    });
    return true;
});

// Handle Context Menu Click
chrome.contextMenus.onClicked.addListener((info, tab) => {
    if (info.menuItemId === CONTEXT_MENU_ID && info.selectionText) {
        sendAnalyzeMessage(tab.id, {
            action: "analyze",
            text: info.selectionText
        });
    }
});

// Handle Keyboard Command
chrome.commands.onCommand.addListener((command) => {
    if (command === "analyze_selection") {
        chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => {
            const activeTab = tabs[0];
            if (!activeTab?.id) return;

            // Get selection via scripting API (allFrames for PDF support)
            chrome.scripting.executeScript(
                {
                    target: { tabId: activeTab.id, allFrames: true },
                    func: () => document.getSelection().toString().trim(),
                },
                (results) => {
                    if (chrome.runtime.lastError) {
                        const message = chrome.runtime.lastError.message || 'unknown error';
                        console.warn('Andiamo selection script failed:', message);
                        sendAnalyzeMessage(activeTab.id, {
                            action: "analyze_selection_command",
                        });
                        return;
                    }
                    // Find first non-empty result across all frames
                    const text = results
                        ?.map((r) => r.result)
                        .find((t) => t) || "";
                    if (text) {
                        sendAnalyzeMessage(activeTab.id, {
                            action: "analyze",
                            text: text,
                        });
                    } else {
                        // Fallback for regular pages where content script handles it
                        sendAnalyzeMessage(activeTab.id, {
                            action: "analyze_selection_command",
                        });
                    }
                }
            );
        });
    }
});
