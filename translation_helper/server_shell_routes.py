"""Static shell and asset route registration for the Andiamo web UIs."""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from typing import Any

from flask import redirect, send_from_directory

ICON_ASSET_NAMES = frozenset({"icon16.png", "icon48.png", "icon128.png"})
LOCAL_CAPTURE_TRUE_VALUES = frozenset({"1", "true", "yes", "on"})
DEFAULT_REMOTE_API_BASE = "http://localhost:8080"


def _capture_config(environ: Mapping[str, str]) -> dict[str, Any]:
    allow_local = (
        str(environ.get("ALLOW_LOCAL_CAPTURE", "")).lower() in LOCAL_CAPTURE_TRUE_VALUES
    )
    remote_api_base = environ.get("REMOTE_API_BASE", DEFAULT_REMOTE_API_BASE).rstrip("/")
    return {
        "allowLocalCapture": allow_local,
        "remoteApiBase": remote_api_base,
    }


def register_shell_routes(app: Any, *, static_dir: str, extension_dir: str) -> None:
    """Register public static shell routes on the provided Flask app."""

    @app.route("/", methods=["GET"])
    def webapp_root():
        """Send the bare local server URL to the primary capture webapp."""
        return redirect("/capture")

    @app.route("/capture", methods=["GET"])
    def quick_capture_app():
        """Serve the keyboard-first vocab capture page."""
        return send_from_directory(static_dir, "capture.html")

    @app.route("/capture/assets/<path:asset_path>", methods=["GET"])
    def quick_capture_assets(asset_path: str):
        """Serve static assets for the quick-capture web UI."""
        if asset_path in ICON_ASSET_NAMES:
            return send_from_directory(extension_dir, asset_path)
        return send_from_directory(static_dir, asset_path)

    @app.route("/capture/config.js", methods=["GET"])
    def quick_capture_config():
        """Serve boot-time capture UI config."""
        payload = json.dumps(_capture_config(os.environ))
        return app.response_class(
            f"window.ANDIAMO_CAPTURE_CONFIG = {payload};\n",
            mimetype="application/javascript",
        )

    @app.route("/console", methods=["GET"])
    def words_console_app():
        """Serve the Andiamo words console."""
        return send_from_directory(static_dir, "words.html")

    @app.route("/console/assets/<path:asset_path>", methods=["GET"])
    def words_console_assets(asset_path: str):
        """Serve static assets for the Andiamo words console."""
        return send_from_directory(static_dir, asset_path)

    @app.route("/conjugation", methods=["GET"])
    def conjugation_drill_app():
        """Serve the rapid conjugation drill page."""
        return send_from_directory(static_dir, "conjugation.html")

    @app.route("/conjugation/assets/<path:asset_path>", methods=["GET"])
    def conjugation_drill_assets(asset_path: str):
        """Serve static assets for the rapid conjugation drill page."""
        return send_from_directory(static_dir, asset_path)
