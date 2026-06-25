#!/usr/bin/env bash
set -euo pipefail

DEVICE_NAME="${1:-iPhone (123)}"
BUNDLE_ID="${2:-dev.andiamo.mobile}"
DURATION_SECONDS="${3:-180}"

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT_DIR="$ROOT_DIR/build/device-logs"
TS="$(date +%Y%m%d_%H%M%S)"
APP_LOG="$OUT_DIR/app_console_${TS}.log"
POST_LOG="$OUT_DIR/post_shortcuts_${TS}.log"

mkdir -p "$OUT_DIR"

if ! command -v xcrun >/dev/null 2>&1; then
  echo "xcrun not found. Install Xcode command line tools first."
  exit 1
fi

if ! command -v /usr/bin/log >/dev/null 2>&1; then
  echo "macOS log tool not found at /usr/bin/log"
  exit 1
fi

echo "Checking device lock state for: $DEVICE_NAME"
LOCK_STATE="$(xcrun devicectl device info lockState --device "$DEVICE_NAME" 2>&1 || true)"
if echo "$LOCK_STATE" | grep -q "passcodeRequired: true"; then
  echo "Device is locked. Unlock the phone and run again."
  echo "$LOCK_STATE"
  exit 2
fi

START_TIME="$(date '+%Y-%m-%d %H:%M:%S')"

echo "Launching app console capture -> $APP_LOG"
echo "Reproduce the issue now (open app, try Shortcuts search/control center) for ${DURATION_SECONDS}s."
echo "This script will collect app console and a post-run AppIntents log window."

xcrun devicectl device process launch \
  --device "$DEVICE_NAME" \
  --terminate-existing \
  --activate \
  --payload-url "andiamo://listen" \
  --console \
  "$BUNDLE_ID" >"$APP_LOG" 2>&1 &
LAUNCH_PID=$!

sleep "$DURATION_SECONDS"

if kill -0 "$LAUNCH_PID" >/dev/null 2>&1; then
  kill "$LAUNCH_PID" >/dev/null 2>&1 || true
fi
wait "$LAUNCH_PID" 2>/dev/null || true
END_TIME="$(date '+%Y-%m-%d %H:%M:%S')"

/usr/bin/log show \
  --style compact \
  --start "$START_TIME" \
  --end "$END_TIME" \
  --predicate '(process == "linkd") OR (process == "shortcutsd") OR (subsystem CONTAINS[c] "AppIntents") OR (eventMessage CONTAINS[c] "dev.andiamo.mobile") OR (eventMessage CONTAINS[c] "ListenIntent") OR (eventMessage CONTAINS[c] "AndiamoShortcuts")' \
  >"$POST_LOG"

echo
echo "Capture complete."
echo "app log:  $APP_LOG"
echo "post log: $POST_LOG"
echo "window:   $START_TIME -> $END_TIME"

echo
echo "Quick grep hints:"
echo "  rg -n \"AppIntent|AppShortcut|linkd|shortcutsd|error|fail|RBSRequestErrorDomain\" \"$POST_LOG\" \"$APP_LOG\""
