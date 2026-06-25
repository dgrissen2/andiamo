(function attachAndiamoAuth(global) {
  const PASSCODE_STORAGE_KEYS = Object.freeze([
    "andiamo_server_passcode",
    "words_console_api_key",
  ]);
  const BOOTSTRAP_TIMEOUT_MS = 1200;

  const COPY = Object.freeze({
    checkingTitle: "Checking server access",
    checkingMessage: "Waiting for the Andiamo Chrome extension to provide the server passcode.",
    unavailableTitle: "Server access unavailable",
    unavailableMessage:
      "Reload the Andiamo Chrome extension after deploy. If this still appears, rerun the extension config step from the deploy script and reload the extension.",
    extensionMissingMessage:
      "The Chrome extension is loaded, but it does not have a server passcode. Rerun the extension config step from the deploy script, then reload the extension.",
    rejectedTitle: "Server access rejected",
    rejectedMessage:
      "The server rejected the deployed credential. Rerun the deploy script with key rotation, reload the Andiamo Chrome extension, then reopen this page.",
  });

  function readServerAuthDetail(event) {
    if (typeof event?.detail === "string") {
      try {
        return JSON.parse(event.detail);
      } catch (_error) {
        return {};
      }
    }
    return event?.detail || {};
  }

  function loadStoredPasscode(keys = PASSCODE_STORAGE_KEYS) {
    for (const key of keys) {
      const value = (global.localStorage.getItem(key) || "").trim();
      if (value) return value;
    }
    return "";
  }

  function clearStoredPasscodes(keys = PASSCODE_STORAGE_KEYS) {
    for (const key of keys) {
      global.localStorage.removeItem(key);
    }
  }

  function authHeaders(passcode, extraHeaders = {}) {
    const trimmed = String(passcode || "").trim();
    return trimmed
      ? { ...extraHeaders, "X-API-Key": trimmed }
      : { ...extraHeaders };
  }

  function stripTrailingSlash(value) {
    return String(value || "").replace(/\/+$/, "");
  }

  function allowedOriginsFrom({ pageOrigin, allowedBases }) {
    const origins = new Set();
    try {
      origins.add(new URL(pageOrigin).origin);
    } catch (_error) {
      // File/null origins are not safe targets for authenticated requests.
    }
    for (const base of allowedBases || []) {
      try {
        origins.add(new URL(base).origin);
      } catch (_error) {
        // Ignore malformed allow-list entries.
      }
    }
    return origins;
  }

  function resolveApiBaseOverride(
    rawValue,
    { pageOrigin = global.location.origin, allowedBases = [] } = {},
  ) {
    const raw = stripTrailingSlash(rawValue);
    const origin = stripTrailingSlash(pageOrigin);
    if (!raw) {
      return { accepted: false, base: "", mode: "none" };
    }
    if (raw === "local" || raw === "same-origin") {
      return origin
        ? { accepted: true, base: origin, mode: "same-origin" }
        : { accepted: false, base: "", mode: "rejected" };
    }
    try {
      const candidate = new URL(raw);
      const allowedOrigins = allowedOriginsFrom({ pageOrigin: origin, allowedBases });
      if (allowedOrigins.has(candidate.origin)) {
        return { accepted: true, base: stripTrailingSlash(candidate.href), mode: "url" };
      }
    } catch (_error) {
      return { accepted: false, base: "", mode: "rejected" };
    }
    return { accepted: false, base: "", mode: "rejected" };
  }

  function showAuthGate(elements, title, message, mode = "warning") {
    if (elements.appShell) {
      elements.appShell.hidden = true;
    }
    if (elements.authGate) {
      elements.authGate.hidden = false;
    }
    if (elements.titleEl) {
      elements.titleEl.textContent = title;
    }
    if (elements.messageEl) {
      elements.messageEl.textContent = message;
      elements.messageEl.dataset.state = mode;
    }
  }

  function showAppShell(elements) {
    if (elements.authGate) {
      elements.authGate.hidden = true;
    }
    if (elements.appShell) {
      elements.appShell.hidden = false;
    }
  }

  function showCheckingGate(elements) {
    showAuthGate(elements, COPY.checkingTitle, COPY.checkingMessage, "warning");
  }

  function showUnavailableGate(elements, message = COPY.unavailableMessage) {
    showAuthGate(elements, COPY.unavailableTitle, message, "warning");
  }

  function showRejectedGate(elements) {
    showAuthGate(elements, COPY.rejectedTitle, COPY.rejectedMessage, "error");
  }

  global.AndiamoAuth = Object.freeze({
    BOOTSTRAP_TIMEOUT_MS,
    COPY,
    PASSCODE_STORAGE_KEYS,
    authHeaders,
    clearStoredPasscodes,
    loadStoredPasscode,
    readServerAuthDetail,
    resolveApiBaseOverride,
    showAppShell,
    showAuthGate,
    showCheckingGate,
    showRejectedGate,
    showUnavailableGate,
  });
})(window);
