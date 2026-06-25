#!/usr/bin/env bash
set -euo pipefail

EXTENSION_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$EXTENSION_DIR/../.." && pwd)"
DEFAULT_ANDIAMO_SERVER_URL="http://localhost:8080"

load_env_file() {
  local env_file="$1"
  if [ -f "$env_file" ]; then
    set -a
    # shellcheck disable=SC1090
    source "$env_file"
    set +a
  fi
}

load_env_file "$REPO_ROOT/.env"
load_env_file "$EXTENSION_DIR/.env"
load_env_file "$EXTENSION_DIR/.env.local"

ANDIAMO_EXTENSION_SERVER_URL="${EXPO_PUBLIC_ANDIAMO_SERVER_URL:-${ANDIAMO_SERVER_URL:-${SERVER_URL:-$DEFAULT_ANDIAMO_SERVER_URL}}}"
ANDIAMO_EXTENSION_SERVER_URL="${ANDIAMO_EXTENSION_SERVER_URL%/}"
ANDIAMO_EXTENSION_SERVER_PASSCODE="${ANDIAMO_SERVER_PASSCODE:-${LESSON_API_KEY:-}}"

python - "$ANDIAMO_EXTENSION_SERVER_URL" "$ANDIAMO_EXTENSION_SERVER_PASSCODE" "$EXTENSION_DIR/local-config.json" <<'PY'
import json
import sys
from pathlib import Path
from urllib.parse import urlparse

server_url = sys.argv[1].strip().rstrip("/")
server_passcode = sys.argv[2].strip()
output_path = Path(sys.argv[3])
parsed = urlparse(server_url)
if parsed.scheme not in {"http", "https"} or not parsed.netloc:
    raise SystemExit(f"Invalid ANDIAMO_SERVER_URL: {server_url}")
if parsed.scheme == "http" and parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
    raise SystemExit("Use https:// for non-local Andiamo servers")

config = {"serverUrl": server_url}
if server_passcode:
    config["serverPasscode"] = server_passcode

output_path.write_text(
    json.dumps(config, indent=2) + "\n",
    encoding="utf-8",
)
PY

echo "Wrote extension server config:"
echo "  $EXTENSION_DIR/local-config.json"
echo "  $ANDIAMO_EXTENSION_SERVER_URL"
if [ -n "$ANDIAMO_EXTENSION_SERVER_PASSCODE" ]; then
  echo "  server passcode included for local Chrome storage bootstrap"
fi
