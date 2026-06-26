#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
DEFAULT_ANDIAMO_SERVER_URL="http://localhost:8080"

IOS_DEVICE="${ANDIAMO_IOS_DEVICE:-}"
IOS_CONFIGURATION="${ANDIAMO_IOS_CONFIGURATION:-}"
RUN_CLEAN_PREBUILD=0

usage() {
  cat <<'EOF'
Usage: app/deploy.sh [options]

Build and install the Andiamo Expo dev client for iOS.

Options:
  --device VALUE         Device name or UDID passed to `npx expo run:ios --device`
  --configuration VALUE  Xcode configuration, for example Debug or Release
  --clean-prebuild       Run `npx expo prebuild --clean` before building
  -h, --help             Show this help

Environment:
  ANDIAMO_IOS_DEVICE
  ANDIAMO_IOS_CONFIGURATION
  ANDIAMO_SERVER_URL
  ANDIAMO_SERVER_PASSCODE
  EXPO_PUBLIC_ANDIAMO_SERVER_URL
  EXPO_PUBLIC_ANDIAMO_SERVER_PASSCODE
EOF
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --device)
      if [ $# -lt 2 ] || [[ "${2:-}" == --* ]]; then
        echo "Missing value for $1"
        usage
        exit 2
      fi
      IOS_DEVICE="${2:-}"
      shift 2
      ;;
    --configuration)
      if [ $# -lt 2 ] || [[ "${2:-}" == --* ]]; then
        echo "Missing value for $1"
        usage
        exit 2
      fi
      IOS_CONFIGURATION="${2:-}"
      shift 2
      ;;
    --clean-prebuild)
      RUN_CLEAN_PREBUILD=1
      shift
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

require_command() {
  local command_name="$1"
  if ! command -v "$command_name" >/dev/null 2>&1; then
    echo "Missing required command: $command_name"
    exit 1
  fi
}

configure_server_env() {
  load_env_file "$REPO_ROOT/.env"
  load_env_file "$SCRIPT_DIR/.env"
  load_env_file "$SCRIPT_DIR/.env.local"

  EXPO_PUBLIC_ANDIAMO_SERVER_URL="${EXPO_PUBLIC_ANDIAMO_SERVER_URL:-${ANDIAMO_SERVER_URL:-${SERVER_URL:-$DEFAULT_ANDIAMO_SERVER_URL}}}"
  EXPO_PUBLIC_ANDIAMO_SERVER_URL="${EXPO_PUBLIC_ANDIAMO_SERVER_URL%/}"
  export EXPO_PUBLIC_ANDIAMO_SERVER_URL
  EXPO_PUBLIC_ANDIAMO_SERVER_PASSCODE="${EXPO_PUBLIC_ANDIAMO_SERVER_PASSCODE:-${ANDIAMO_SERVER_PASSCODE:-${LESSON_API_KEY:-}}}"
  export EXPO_PUBLIC_ANDIAMO_SERVER_PASSCODE
}

print_summary() {
  echo "=========================================="
  echo "  Andiamo iOS Dev Client"
  echo "=========================================="
  echo "  Server URL: $EXPO_PUBLIC_ANDIAMO_SERVER_URL"
  if [ -n "$EXPO_PUBLIC_ANDIAMO_SERVER_PASSCODE" ]; then
    echo "  Server passcode: loaded from local env"
  else
    echo "  Server passcode: not set; app will prompt if required"
  fi
  if [ -n "$IOS_DEVICE" ]; then
    echo "  iOS device: $IOS_DEVICE"
  else
    echo "  iOS device: Expo/Xcode default"
  fi
  if [ -n "$IOS_CONFIGURATION" ]; then
    echo "  Configuration: $IOS_CONFIGURATION"
  fi
  echo ""
}

run_ios_build() {
  local cmd=(npx expo run:ios)
  if [ -n "$IOS_DEVICE" ]; then
    cmd+=(--device "$IOS_DEVICE")
  fi
  if [ -n "$IOS_CONFIGURATION" ]; then
    cmd+=(--configuration "$IOS_CONFIGURATION")
  fi

  if [ "$RUN_CLEAN_PREBUILD" -eq 1 ]; then
    CI=1 npx expo prebuild --clean
  fi

  "${cmd[@]}"
}

main() {
  require_command npx
  cd "$SCRIPT_DIR"
  configure_server_env
  print_summary
  run_ios_build
}

main "$@"
