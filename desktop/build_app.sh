#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
APP_DIR="${ROOT_DIR}/Dotline.app"
MACOS_DIR="${APP_DIR}/Contents/MacOS"
RES_DIR="${APP_DIR}/Contents/Resources"

mkdir -p "${MACOS_DIR}" "${RES_DIR}"
cp "${ROOT_DIR}/desktop/Info.plist" "${APP_DIR}/Contents/Info.plist"

clang \
  -fobjc-arc \
  -fmodules \
  -fmodules-cache-path=/tmp/clang_cache_dotline \
  -framework Cocoa \
  -framework WebKit \
  "${ROOT_DIR}/desktop/main.m" \
  -o "${MACOS_DIR}/Dotline"

chmod +x "${MACOS_DIR}/Dotline"
echo "Built native macOS desktop app at: ${APP_DIR}"
