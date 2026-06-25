"""Shared request policy registries for Flask app wiring."""

from __future__ import annotations

LARGE_BODY_ALLOWED_PATHS = frozenset({"/lessons/import-audio"})


def allows_large_body(path: str) -> bool:
    return path in LARGE_BODY_ALLOWED_PATHS
