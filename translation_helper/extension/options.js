function setStatus(message, statusClass) {
    const status = document.getElementById('status');
    status.textContent = message;
    status.classList.remove('success', 'error');
    if (statusClass) {
        status.classList.add(statusClass);
    }
}

// Saves extension options to chrome.storage.
function saveOptions() {
    const input = document.getElementById('serverUrl');
    const passcodeInput = document.getElementById('serverPasscode');
    input.setCustomValidity('');
    if (!input.reportValidity()) {
        return;
    }

    let url;
    const normalized = AndiamoUrl.normalizeServerUrl(input.value);
    if (normalized.ok) {
        url = normalized.url;
    } else {
        input.setCustomValidity(normalized.message);
        input.reportValidity();
        return;
    }
    input.value = url;
    const serverPasscode = passcodeInput.value.trim();

    chrome.storage.sync.set({
        serverUrl: url
    }, function () {
        chrome.storage.local.set({
            serverPasscode: serverPasscode
        }, function () {
            setStatus('Server settings saved.', 'success');
            setTimeout(function () {
                setStatus('');
            }, 750);
        });
    });
}

// Restores the configured server URL and local passcode from chrome.storage.
async function restoreOptions() {
    const localConfig = await AndiamoUrl.getLocalConfig();
    const defaultServerUrl = await AndiamoUrl.getDefaultServerUrl();
    chrome.storage.sync.get({
        serverUrl: defaultServerUrl
    }, function (items) {
        const input = document.getElementById('serverUrl');
        input.placeholder = defaultServerUrl;
        const normalized = AndiamoUrl.normalizeServerUrl(items.serverUrl, defaultServerUrl);
        if (normalized.ok) {
            input.value = normalized.url;
        } else {
            input.value = items.serverUrl || defaultServerUrl;
            input.setCustomValidity(normalized.message);
            setStatus('Update the server URL before using Andiamo.', 'error');
        }
    });
    chrome.storage.local.get({
        serverPasscode: '',
        generatedServerPasscode: ''
    }, function (items) {
        const generatedPasscode = (localConfig.serverPasscode || '').trim();
        const storedPasscode = (items.serverPasscode || '').trim();
        const lastGeneratedPasscode = (items.generatedServerPasscode || '').trim();
        const shouldStoreGenerated = Boolean(
            generatedPasscode && generatedPasscode !== lastGeneratedPasscode
        );
        const passcode = shouldStoreGenerated
            ? generatedPasscode
            : storedPasscode || generatedPasscode;
        document.getElementById('serverPasscode').value = passcode;
        if (shouldStoreGenerated) {
            chrome.storage.local.set({
                serverPasscode: generatedPasscode,
                generatedServerPasscode: generatedPasscode
            });
        }
    });
}
document.addEventListener('DOMContentLoaded', restoreOptions);
document.getElementById('save').addEventListener('click', saveOptions);
document.getElementById('serverUrl').addEventListener('input', function (event) {
    event.target.setCustomValidity('');
    setStatus('');
});
document.getElementById('serverPasscode').addEventListener('input', function () {
    setStatus('');
});
