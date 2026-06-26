#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
ENV_FILE="$REPO_ROOT/.env"

ROTATE_PASSCODE=0
FLY_APP_NAME="${ANDIAMO_FLY_APP_NAME:-}"
FLY_REGION="${ANDIAMO_FLY_REGION:-${FLY_REGION:-}}"
FLY_VOLUME_NAME="${ANDIAMO_FLY_VOLUME_NAME:-}"
FLY_VOLUME_SIZE="${ANDIAMO_FLY_VOLUME_SIZE:-}"
PYTHON_BIN="${PYTHON_BIN:-}"

usage() {
  cat <<'EOF'
Usage: translation_helper/deploy.sh [options]

Deploy the Andiamo backend to Fly.io.

Options:
  --rotate-passcode      Generate a new ANDIAMO_SERVER_PASSCODE before deploy
  --keep-passcode        Reuse the existing passcode, generating one only if missing
  --app NAME             Fly app name. Also configurable with ANDIAMO_FLY_APP_NAME
  --region REGION        Fly primary region. Also configurable with ANDIAMO_FLY_REGION
  --volume-name NAME     Fly volume name. Default: andiamo_data
  --volume-size GB       Fly volume size in GB. Default: 1
  -h, --help             Show this help

The script writes ANDIAMO_SERVER_URL and ANDIAMO_SERVER_PASSCODE to the root
.env file, then sets the same passcode as a Fly secret. Provider keys are only
uploaded if they are already present in the local environment.
EOF
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --rotate-passcode|--regenerate-passcode)
      ROTATE_PASSCODE=1
      shift
      ;;
    --keep-passcode)
      ROTATE_PASSCODE=0
      shift
      ;;
    --app|--app-name)
      if [ $# -lt 2 ] || [[ "${2:-}" == --* ]]; then
        echo "Missing value for $1"
        usage
        exit 2
      fi
      FLY_APP_NAME="${2:-}"
      shift 2
      ;;
    --region)
      if [ $# -lt 2 ] || [[ "${2:-}" == --* ]]; then
        echo "Missing value for $1"
        usage
        exit 2
      fi
      FLY_REGION="${2:-}"
      shift 2
      ;;
    --volume-name)
      if [ $# -lt 2 ] || [[ "${2:-}" == --* ]]; then
        echo "Missing value for $1"
        usage
        exit 2
      fi
      FLY_VOLUME_NAME="${2:-}"
      shift 2
      ;;
    --volume-size)
      if [ $# -lt 2 ] || [[ "${2:-}" == --* ]]; then
        echo "Missing value for $1"
        usage
        exit 2
      fi
      FLY_VOLUME_SIZE="${2:-}"
      shift 2
      ;;
    -h|--help|help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown option: $1"
      usage
      exit 2
      ;;
  esac
done

load_env_file() {
  local env_file="$1"
  if [ -f "$env_file" ]; then
    set -a
    # shellcheck disable=SC1090
    source "$env_file"
    set +a
  fi
}

upsert_env_value() {
  local key="$1"
  local value="$2"
  "$PYTHON_BIN" - "$ENV_FILE" "$key" "$value" <<'PY'
from pathlib import Path
import sys

path = Path(sys.argv[1])
key = sys.argv[2]
value = sys.argv[3]
line = f"{key}={value}"
lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
updated = False
for index, existing in enumerate(lines):
    stripped = existing.strip()
    if stripped.startswith(f"{key}=") or stripped.startswith(f"export {key}="):
        lines[index] = line
        updated = True
        break
if not updated:
    if lines and lines[-1].strip():
        lines.append("")
    lines.append(line)
path.write_text("\n".join(lines) + "\n", encoding="utf-8")
PY
}

generate_passcode() {
  "$PYTHON_BIN" - <<'PY'
import secrets
print(secrets.token_urlsafe(36))
PY
}

require_command() {
  local command_name="$1"
  if ! command -v "$command_name" >/dev/null 2>&1; then
    echo "Missing required command: $command_name"
    exit 1
  fi
}

detect_python() {
  if [ -n "$PYTHON_BIN" ]; then
    require_command "$PYTHON_BIN"
    return
  fi

  if command -v python3 >/dev/null 2>&1; then
    PYTHON_BIN="python3"
  elif command -v python >/dev/null 2>&1; then
    PYTHON_BIN="python"
  else
    echo "Missing required command: python3"
    exit 1
  fi
}

prompt_default() {
  local prompt="$1"
  local default="$2"
  local answer
  if [ ! -t 0 ]; then
    if [ -n "$default" ]; then
      printf 'Using default for %s in non-interactive mode: %s\n' "$prompt" "$default" >&2
      printf '%s' "$default"
      return
    fi
    echo "Missing required value for '$prompt' in non-interactive mode." >&2
    echo "Set it with a CLI flag or root .env before running this script." >&2
    exit 2
  fi
  read -r -p "$prompt [$default]: " answer
  printf '%s' "${answer:-$default}"
}

apply_env_defaults() {
  FLY_APP_NAME="${FLY_APP_NAME:-${ANDIAMO_FLY_APP_NAME:-}}"
  FLY_REGION="${FLY_REGION:-${ANDIAMO_FLY_REGION:-iad}}"
  FLY_VOLUME_NAME="${FLY_VOLUME_NAME:-${ANDIAMO_FLY_VOLUME_NAME:-andiamo_data}}"
  FLY_VOLUME_SIZE="${FLY_VOLUME_SIZE:-${ANDIAMO_FLY_VOLUME_SIZE:-1}}"
}

sanitize_default_app_name() {
  local user_part="${USER:-dev}"
  user_part="$(printf '%s' "$user_part" | tr '[:upper:]' '[:lower:]' | tr -cd 'a-z0-9-')"
  printf 'andiamo-%s-%s' "${user_part:-dev}" "$RANDOM"
}

read_fly_toml_value() {
  local key="$1"
  "$PYTHON_BIN" - "$key" <<'PY'
from pathlib import Path
import re
import sys

key = sys.argv[1]
path = Path("fly.toml")
if not path.exists():
    raise SystemExit(0)
text = path.read_text(encoding="utf-8")
match = re.search(rf"^{re.escape(key)}\s*=\s*['\"]([^'\"]+)['\"]", text, re.MULTILINE)
if match:
    print(match.group(1))
PY
}

read_mount_source() {
  "$PYTHON_BIN" - <<'PY'
from pathlib import Path
import re

path = Path("fly.toml")
if not path.exists():
    raise SystemExit(0)
text = path.read_text(encoding="utf-8")
match = re.search(r"^\s*source\s*=\s*['\"]([^'\"]+)['\"]", text, re.MULTILINE)
if match:
    print(match.group(1))
PY
}

write_fly_toml() {
  local app_name="$1"
  local region="$2"
  local volume_name="$3"

  cat > fly.toml <<EOF
app = '$app_name'
primary_region = '$region'

[env]
  GLOBAL_DAILY_CAP_USD = '1.00'
  DATA_DIR = '/data'

[[mounts]]
  source = '$volume_name'
  destination = '/data'

[http_service]
  internal_port = 8080
  force_https = true
  auto_stop_machines = 'stop'
  auto_start_machines = true
  min_machines_running = 0
  processes = ['app']

[[vm]]
  memory = '1gb'
  cpu_kind = 'shared'
  cpus = 1
EOF
}

ensure_fly_config() {
  cd "$SCRIPT_DIR"

  if [ -f fly.toml ]; then
    FLY_APP_NAME="${FLY_APP_NAME:-$(read_fly_toml_value app)}"
    local configured_region
    configured_region="$(read_fly_toml_value primary_region)"
    FLY_REGION="${configured_region:-$FLY_REGION}"
    local configured_volume
    configured_volume="$(read_mount_source)"
    FLY_VOLUME_NAME="${configured_volume:-$FLY_VOLUME_NAME}"
    if [ -z "$FLY_APP_NAME" ]; then
      echo "Could not determine Fly app name from --app, ANDIAMO_FLY_APP_NAME, or fly.toml."
      exit 1
    fi
    return
  fi

  if [ -z "$FLY_APP_NAME" ]; then
    FLY_APP_NAME="$(prompt_default "Fly app name" "$(sanitize_default_app_name)")"
  fi
  FLY_REGION="$(prompt_default "Fly primary region" "$FLY_REGION")"
  FLY_VOLUME_NAME="$(prompt_default "Fly volume name" "$FLY_VOLUME_NAME")"

  write_fly_toml "$FLY_APP_NAME" "$FLY_REGION" "$FLY_VOLUME_NAME"
  echo "Wrote translation_helper/fly.toml for Fly app '$FLY_APP_NAME'."
}

ensure_fly_app() {
  if fly status -a "$FLY_APP_NAME" >/dev/null 2>&1; then
    return
  fi
  echo "Creating Fly app: $FLY_APP_NAME"
  fly apps create "$FLY_APP_NAME"
}

ensure_passcode() {
  if [ "$ROTATE_PASSCODE" -eq 1 ] || [ -z "${ANDIAMO_SERVER_PASSCODE:-}" ]; then
    ANDIAMO_SERVER_PASSCODE="$(generate_passcode)"
    upsert_env_value "ANDIAMO_SERVER_PASSCODE" "$ANDIAMO_SERVER_PASSCODE"
    export ANDIAMO_SERVER_PASSCODE
    if [ "$ROTATE_PASSCODE" -eq 1 ]; then
      echo "Generated a new ANDIAMO_SERVER_PASSCODE and saved it to $ENV_FILE."
    else
      echo "Generated missing ANDIAMO_SERVER_PASSCODE and saved it to $ENV_FILE."
    fi
  else
    echo "Using existing ANDIAMO_SERVER_PASSCODE from $ENV_FILE."
  fi
}

import_fly_secrets() {
  local secrets_payload
  local key
  local value

  secrets_payload="ANDIAMO_SERVER_PASSCODE=$ANDIAMO_SERVER_PASSCODE"$'\n'
  echo "Setting Fly secret: ANDIAMO_SERVER_PASSCODE"

  for key in OPENAI_API_KEY GROQ_API_KEY ELEVENLABS_API_KEY; do
    value="${!key:-}"
    if [ -z "$value" ]; then
      echo "Skipping optional Fly secret $key; not set locally."
      continue
    fi
    echo "Setting Fly secret: $key"
    secrets_payload+="$key=$value"$'\n'
  done

  printf '%s' "$secrets_payload" | fly secrets import -a "$FLY_APP_NAME" --stage
}

ensure_volume() {
  if [ -z "$FLY_VOLUME_NAME" ]; then
    echo "No Fly volume configured in fly.toml; skipping volume creation."
    return
  fi
  if fly volumes list -a "$FLY_APP_NAME" --json \
    | "$PYTHON_BIN" -c 'import json, sys
target = sys.argv[1]
data = json.load(sys.stdin)
if isinstance(data, dict):
    data = data.get("volumes") or data.get("Volumes") or data.get("data") or []
for volume in data:
    if isinstance(volume, dict) and (volume.get("name") or volume.get("Name")) == target:
        raise SystemExit(0)
raise SystemExit(1)
' "$FLY_VOLUME_NAME"; then
    return
  fi
  echo "Creating Fly volume '$FLY_VOLUME_NAME' in region '$FLY_REGION'."
  fly volumes create "$FLY_VOLUME_NAME" \
    --app "$FLY_APP_NAME" \
    --size "$FLY_VOLUME_SIZE" \
    --region "$FLY_REGION"
}

main() {
  require_command fly
  detect_python

  load_env_file "$ENV_FILE"
  apply_env_defaults
  ensure_fly_config
  ensure_fly_app

  ANDIAMO_SERVER_URL="${ANDIAMO_SERVER_URL:-${SERVER_URL:-https://$FLY_APP_NAME.fly.dev}}"
  ANDIAMO_SERVER_URL="${ANDIAMO_SERVER_URL%/}"
  upsert_env_value "ANDIAMO_SERVER_URL" "$ANDIAMO_SERVER_URL"
  export ANDIAMO_SERVER_URL

  ensure_passcode

  echo "Using Andiamo server URL: $ANDIAMO_SERVER_URL"
  import_fly_secrets

  ensure_volume

  echo "Deploying Fly app: $FLY_APP_NAME"
  fly deploy -a "$FLY_APP_NAME"

  echo "Writing Chrome extension local config..."
  "$SCRIPT_DIR/extension/configure_from_env.sh"

  echo "Done."
  echo "Server URL and passcode were cascaded to:"
  echo "  $ENV_FILE"
  echo "  $SCRIPT_DIR/extension/local-config.json"
  echo "Next: run ../app/deploy.sh to build the iOS dev client with the same values."
}

main "$@"
