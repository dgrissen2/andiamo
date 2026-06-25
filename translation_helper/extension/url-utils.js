(function (globalScope) {
    const DEFAULT_SERVER_URL = 'http://localhost:8080';
    const LOCAL_CONFIG_PATH = 'local-config.json';
    let localConfigPromise = null;

    function normalizeServerUrl(rawUrl, fallbackUrl = DEFAULT_SERVER_URL) {
        if (rawUrl != null && typeof rawUrl !== 'string') {
            return { ok: false, message: 'Use an http:// or https:// server URL.' };
        }

        const trimmed = (rawUrl || '').trim();
        if (!trimmed) {
            return { ok: true, url: fallbackUrl };
        }

        let parsed;
        try {
            parsed = new URL(trimmed);
        } catch (_error) {
            return { ok: false, message: 'Use an http:// or https:// server URL.' };
        }

        const host = parsed.hostname.toLowerCase();
        const isLoopbackHost = (
            host === 'localhost' ||
            host === '127.0.0.1' ||
            host === '[::1]'
        );

        if (parsed.protocol !== 'https:' && parsed.protocol !== 'http:') {
            return { ok: false, message: 'Use an http:// or https:// server URL.' };
        }
        if (parsed.protocol === 'http:' && !isLoopbackHost) {
            return { ok: false, message: 'Use https:// unless the server is localhost.' };
        }
        if (parsed.username || parsed.password) {
            return { ok: false, message: 'Remove credentials from the server URL.' };
        }
        if (parsed.search || parsed.hash) {
            return { ok: false, message: 'Remove query strings and fragments from the server URL.' };
        }

        return {
            ok: true,
            url: `${parsed.origin}${parsed.pathname.replace(/\/+$/, '')}`
        };
    }

    async function getLocalConfig() {
        if (!localConfigPromise) {
            localConfigPromise = (async () => {
                try {
                    if (!globalScope.chrome || !chrome.runtime || !chrome.runtime.getURL) {
                        return {};
                    }
                    const response = await fetch(chrome.runtime.getURL(LOCAL_CONFIG_PATH), {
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
            })();
        }
        return localConfigPromise;
    }

    async function getDefaultServerUrl() {
        const config = await getLocalConfig();
        const normalized = normalizeServerUrl(config.serverUrl, DEFAULT_SERVER_URL);
        return normalized.ok ? normalized.url : DEFAULT_SERVER_URL;
    }

    globalScope.AndiamoUrl = Object.freeze({
        DEFAULT_SERVER_URL,
        getLocalConfig,
        getDefaultServerUrl,
        normalizeServerUrl
    });
})(globalThis);
