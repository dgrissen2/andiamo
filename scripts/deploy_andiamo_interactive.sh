#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
ENV_FILE="$REPO_ROOT/.env"
DEFAULT_SERVER_URL="http://localhost:8080"

usage() {
  cat <<'EOF'
Usage: scripts/deploy_andiamo_interactive.sh [mode]

Modes:
  rotate        Deploy server with a new ANDIAMO_SERVER_PASSCODE, then cascade clients
  redeploy      Deploy server without key rotation
  extension     Regenerate Chrome extension local config and open extensions page
  app           Deploy the iPhone app only
  smoke         Run live server smoke tests only
  passcode      Copy the current server passcode to the clipboard

Environment overrides:
  ANDIAMO_SERVER_URL
  ANDIAMO_SERVER_PASSCODE
  ANDIAMO_FLY_APP_NAME
  ANDIAMO_FLY_REGION
  ANDIAMO_IOS_DEVICE
  ANDIAMO_IOS_CONFIGURATION

With no mode, the script opens an interactive menu.
EOF
}

header() {
  printf '\n==========================================\n'
  printf '  %s\n' "$1"
  printf '==========================================\n\n'
}

load_env() {
  if [ -f "$ENV_FILE" ]; then
    set -a
    # shellcheck disable=SC1090
    source "$ENV_FILE"
    set +a
  fi
  SERVER_URL="${ANDIAMO_SERVER_URL:-${SERVER_URL:-$DEFAULT_SERVER_URL}}"
  SERVER_URL="${SERVER_URL%/}"
}

prompt_yes_no() {
  local question="$1"
  local default="${2:-y}"
  local prompt answer

  if [ "$default" = "y" ]; then
    prompt="[Y/n]"
  else
    prompt="[y/N]"
  fi

  while true; do
    read -r -p "$question $prompt " answer
    answer="${answer:-$default}"
    case "$answer" in
      y|Y|yes|YES|Yes) return 0 ;;
      n|N|no|NO|No) return 1 ;;
      *) echo "Please answer y or n." ;;
    esac
  done
}

require_command() {
  local command_name="$1"
  if ! command -v "$command_name" >/dev/null 2>&1; then
    echo "Missing required command: $command_name"
    exit 1
  fi
}

open_url_best_effort() {
  local url="$1"

  if open "$url" >/dev/null 2>&1; then
    return 0
  fi

  if open -a "Google Chrome" "$url" >/dev/null 2>&1; then
    return 0
  fi

  echo "Could not open $url automatically. Open it manually in Chrome."
  return 0
}

mask_passcode() {
  local passcode="$1"
  local length="${#passcode}"

  if [ "$length" -le 8 ]; then
    printf '<%s chars>' "$length"
    return
  fi

  printf '%s...%s (%s chars)' "${passcode:0:4}" "${passcode: -4}" "$length"
}

copy_to_clipboard() {
  local value="$1"

  if command -v pbcopy >/dev/null 2>&1; then
    printf '%s' "$value" | pbcopy
    return 0
  fi

  if command -v wl-copy >/dev/null 2>&1; then
    printf '%s' "$value" | wl-copy
    return 0
  fi

  if command -v xclip >/dev/null 2>&1; then
    printf '%s' "$value" | xclip -selection clipboard
    return 0
  fi

  echo "No supported clipboard command found. Install pbcopy, wl-copy, or xclip."
  return 1
}

copy_server_passcode() {
  load_env
  header "Copy Server Passcode"

  if [ -z "${ANDIAMO_SERVER_PASSCODE:-}" ]; then
    echo "ANDIAMO_SERVER_PASSCODE is missing from $ENV_FILE"
    return 1
  fi

  copy_to_clipboard "$ANDIAMO_SERVER_PASSCODE"
  echo "Copied ANDIAMO_SERVER_PASSCODE from $ENV_FILE to the clipboard."
  echo "Server: $SERVER_URL"
  printf 'Passcode: %s\n' "$(mask_passcode "$ANDIAMO_SERVER_PASSCODE")"
}

run_server_deploy() {
  local mode="$1"
  local flag="--keep-passcode"

  if [ "$mode" = "rotate" ]; then
    flag="--rotate-passcode"
  fi

  require_command fly
  header "Deploy Server"
  (cd "$REPO_ROOT/translation_helper" && ./deploy.sh "$flag")
  load_env
}

configure_extension() {
  header "Configure Chrome Extension"
  (cd "$REPO_ROOT" && translation_helper/extension/configure_from_env.sh)

  if prompt_yes_no "Open chrome://extensions so you can reload Andiamo?" "y"; then
    open_url_best_effort "chrome://extensions"
  fi
}

deploy_iphone_app() {
  header "Deploy iPhone App"
  if [ -x "$REPO_ROOT/app/deploy.sh" ]; then
    (cd "$REPO_ROOT/app" && ./deploy.sh)
    return
  fi

  if [ -f "$REPO_ROOT/app/deploy.sh" ]; then
    echo "app/deploy.sh is not executable; running it with bash."
    (cd "$REPO_ROOT/app" && bash ./deploy.sh)
    return
  fi

  echo "app/deploy.sh is missing; falling back to npx expo run:ios."
  (cd "$REPO_ROOT/app" && npx expo run:ios)
}

open_web_uis() {
  load_env
  header "Open Web UIs"
  open_url_best_effort "$SERVER_URL/capture"
  open_url_best_effort "$SERVER_URL/console"
  open_url_best_effort "$SERVER_URL/conjugation"
}

curl_status() {
  local url="$1"
  shift
  curl -sS -o /dev/null -w "%{http_code}" --max-time 20 "$@" "$url"
}

expect_status() {
  local label="$1"
  local expected="$2"
  local actual="$3"

  if [ "$actual" = "$expected" ]; then
    printf 'PASS  %-34s %s\n' "$label" "$actual"
  else
    printf 'FAIL  %-34s expected %s, got %s\n' "$label" "$expected" "$actual"
    return 1
  fi
}

smoke_test_server() {
  load_env
  header "Smoke Test Server"

  if [ -z "${ANDIAMO_SERVER_PASSCODE:-}" ]; then
    echo "ANDIAMO_SERVER_PASSCODE is missing from $ENV_FILE"
    exit 1
  fi

  echo "Server: $SERVER_URL"
  echo ""

  local failures=0
  local status

  status="$(curl_status "$SERVER_URL/capture")"
  expect_status "public /capture" "200" "$status" || failures=$((failures + 1))

  status="$(curl_status "$SERVER_URL/console")"
  expect_status "public /console" "200" "$status" || failures=$((failures + 1))

  status="$(curl_status "$SERVER_URL/conjugation")"
  expect_status "public /conjugation" "200" "$status" || failures=$((failures + 1))

  local page_path page_html
  for page_path in capture console conjugation; do
    page_html="$(
      curl -fsS --max-time 20 "$SERVER_URL/$page_path" 2>/dev/null || true
    )"
    if printf '%s' "$page_html" | grep -q 'id="auth-gate"' \
      && printf '%s' "$page_html" | grep -q 'id="app-shell"' \
      && ! printf '%s' "$page_html" | grep -q "server-passcode-input" \
      && ! printf '%s' "$page_html" | grep -q "api-key-input" \
      && ! printf '%s' "$page_html" | grep -q "Unlock maintenance"; then
      printf 'PASS  %-34s %s\n' "$page_path auth gate" "clean"
    else
      printf 'FAIL  %-34s expected clean auth gate without passcode form\n' "$page_path auth gate"
      failures=$((failures + 1))
    fi
  done

  local conjugation_js
  conjugation_js="$(
    curl -fsS --max-time 20 "$SERVER_URL/conjugation/assets/conjugation.js" 2>/dev/null || true
  )"
  if printf '%s' "$conjugation_js" | grep -q 'frame_mode: "deterministic"' \
    && printf '%s' "$conjugation_js" | grep -q "/review/production/conjugation" \
    && ! printf '%s' "$conjugation_js" | grep -q "web pending"; then
    printf 'PASS  %-34s %s\n' "conjugation js version" "deterministic backend"
  else
    printf 'FAIL  %-34s expected deterministic backend JS\n' "conjugation js version"
    failures=$((failures + 1))
  fi

  status="$(curl_status "$SERVER_URL/health")"
  expect_status "private /health without passcode" "401" "$status" || failures=$((failures + 1))

  status="$(curl_status "$SERVER_URL/lessons")"
  expect_status "private /lessons without passcode" "401" "$status" || failures=$((failures + 1))

  status="$(curl_status "$SERVER_URL/srs/stats")"
  expect_status "private /srs/stats without passcode" "401" "$status" || failures=$((failures + 1))

  status="$(curl_status "$SERVER_URL/health" -H "X-API-Key: $ANDIAMO_SERVER_PASSCODE")"
  expect_status "auth /health" "200" "$status" || failures=$((failures + 1))

  status="$(curl_status "$SERVER_URL/lessons" -H "X-API-Key: $ANDIAMO_SERVER_PASSCODE")"
  expect_status "auth /lessons" "200" "$status" || failures=$((failures + 1))

  status="$(curl_status "$SERVER_URL/srs/stats" -H "X-API-Key: $ANDIAMO_SERVER_PASSCODE")"
  expect_status "auth /srs/stats" "200" "$status" || failures=$((failures + 1))

  echo ""
  if [ "$failures" -gt 0 ]; then
    echo "$failures smoke check(s) failed."
    return 1
  fi
  echo "Smoke checks passed."
}

full_rotate_flow() {
  header "Rotate Key + Deploy Everything"
  echo "This generates a new ANDIAMO_SERVER_PASSCODE."
  echo "Old installed clients will fail auth until the extension is reloaded and the phone app is redeployed."
  echo ""

  if ! prompt_yes_no "Rotate the server passcode now?" "n"; then
    echo "Cancelled."
    exit 0
  fi

  run_server_deploy "rotate"
  configure_extension

  if prompt_yes_no "Deploy the iPhone app now?" "y"; then
    deploy_iphone_app
  fi

  if prompt_yes_no "Run server smoke tests now?" "y"; then
    smoke_test_server
  fi

  if prompt_yes_no "Open capture/console/conjugation in the browser?" "n"; then
    open_web_uis
  fi
}

same_key_redeploy_flow() {
  header "Redeploy Without Key Rotation"
  run_server_deploy "redeploy"

  if prompt_yes_no "Did the Chrome extension change? Regenerate config and open extensions page?" "n"; then
    configure_extension
  fi

  if prompt_yes_no "Did the iPhone app change? Deploy it now?" "n"; then
    deploy_iphone_app
  fi

  if prompt_yes_no "Run server smoke tests now?" "y"; then
    smoke_test_server
  fi

  if prompt_yes_no "Open capture/console/conjugation in the browser?" "n"; then
    open_web_uis
  fi
}

interactive_menu() {
  while true; do
    header "Andiamo Deploy"
    cat <<'EOF'
1) Full deploy WITH key rotation
2) Redeploy server WITHOUT key rotation
3) Configure/reload Chrome extension only
4) Deploy iPhone app only
5) Run server smoke tests only
6) Open capture/console/conjugation
7) Copy current server passcode to clipboard
q) Quit
EOF
    echo ""
    read -r -p "Choose an option: " choice
    case "$choice" in
      1) full_rotate_flow; return ;;
      2) same_key_redeploy_flow; return ;;
      3) configure_extension; return ;;
      4) deploy_iphone_app; return ;;
      5) smoke_test_server; return ;;
      6) open_web_uis; return ;;
      7) copy_server_passcode; return ;;
      q|Q) return ;;
      *) echo "Unknown choice: $choice" ;;
    esac
  done
}

main() {
  local mode="${1:-}"

  case "$mode" in
    "")
      interactive_menu
      ;;
    rotate|--rotate|--rotate-passcode)
      full_rotate_flow
      ;;
    redeploy|--redeploy|--keep-passcode)
      same_key_redeploy_flow
      ;;
    extension|--extension)
      configure_extension
      ;;
    app|--app)
      deploy_iphone_app
      ;;
    smoke|--smoke)
      smoke_test_server
      ;;
    passcode|--passcode)
      copy_server_passcode
      ;;
    -h|--help|help)
      usage
      ;;
    *)
      echo "Unknown mode: $mode"
      usage
      exit 2
      ;;
  esac
}

main "$@"
