"""Shared Flask server passcode helpers."""

from __future__ import annotations

import hmac
from collections.abc import Mapping, Sequence
from typing import Any

from flask import jsonify

AUTH_HEADER = "X-API-Key"
SERVER_PASSCODE_CONFIG_KEY = "ANDIAMO_SERVER_PASSCODE"
LEGACY_PASSCODE_CONFIG_KEY = "LESSON_API_KEY"

INVALID_PASSCODE_BODY = {
    "error": "Invalid server passcode",
    "code": "invalid_server_passcode",
}
MISSING_PASSCODE_BODY = {
    "error": "ANDIAMO_SERVER_PASSCODE not configured on server",
    "code": "server_passcode_not_configured",
}

PUBLIC_EXACT_PATHS = frozenset(
    {
        "/",
        "/capture",
        "/capture/config.js",
        "/console",
        "/conjugation",
    }
)
PUBLIC_PATH_PREFIXES = (
    "/capture/assets/",
    "/console/assets/",
    "/conjugation/assets/",
)


def is_public_shell_path(path: str) -> bool:
    """Only static page shells are public; all data/API routes require a passcode."""
    return path in PUBLIC_EXACT_PATHS or any(
        path.startswith(prefix) for prefix in PUBLIC_PATH_PREFIXES
    )


def resolve_passcode(
    config: Mapping[str, Any],
    *,
    fallback_passcodes: Sequence[str | None] = (),
) -> str:
    """Resolve configured server passcode with the legacy key as a temporary alias."""
    candidates = (
        config.get(SERVER_PASSCODE_CONFIG_KEY),
        config.get(LEGACY_PASSCODE_CONFIG_KEY),
        *fallback_passcodes,
    )
    for value in candidates:
        if value:
            return str(value)
    return ""


def require_api_key(
    config: Mapping[str, Any],
    headers: Mapping[str, str],
    *,
    fallback_passcodes: Sequence[str | None] = (),
) -> tuple[Any, int] | None:
    """Return an auth error response, or None when the server passcode is valid."""
    configured_passcode = resolve_passcode(
        config,
        fallback_passcodes=fallback_passcodes,
    )
    if not configured_passcode:
        return jsonify(MISSING_PASSCODE_BODY), 500

    key = headers.get(AUTH_HEADER, "")
    if not hmac.compare_digest(str(key), configured_passcode):
        return jsonify(INVALID_PASSCODE_BODY), 401
    return None


def require_private_route_passcode(
    *,
    path: str,
    method: str,
    config: Mapping[str, Any],
    headers: Mapping[str, str],
    fallback_passcodes: Sequence[str | None] = (),
) -> tuple[Any, int] | None:
    """Central fail-closed auth gate for every non-shell endpoint."""
    if method == "OPTIONS":
        return None
    if is_public_shell_path(path):
        return None
    return require_api_key(
        config,
        headers,
        fallback_passcodes=fallback_passcodes,
    )
