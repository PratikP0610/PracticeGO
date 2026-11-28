#!/usr/bin/env bash
set -euo pipefail

# PracticeGO macOS Tauri 2 Packaging Script
# Compiles backend, copies sidecars, builds .app bundle, and generates .dmg installer

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DESKTOP_DIR="${ROOT_DIR}/apps/desktop"
TAURI_DIR="${DESKTOP_DIR}/src-tauri"
RELEASE_DIR="${TAURI_DIR}/target/release"
BUNDLE_DIR="${RELEASE_DIR}/bundle"
APP_PATH="${BUNDLE_DIR}/macos/PracticeGO.app"
DMG_DIR="${BUNDLE_DIR}/dmg"
DMG_PATH="${DMG_DIR}/PracticeGO_1.0.0_aarch64.dmg"

echo "=== 1. Building Standalone Python Backend via PyInstaller ==="
"${ROOT_DIR}/backend/.venv/bin/pyinstaller" --clean -y "${ROOT_DIR}/practicego-backend.spec"

echo "=== 2. Syncing Sidecar Binaries into Tauri ==="
mkdir -p "${TAURI_DIR}/binaries"
cp "${ROOT_DIR}/dist/practicego-backend" "${TAURI_DIR}/binaries/practicego-backend-aarch64-apple-darwin"
chmod +x "${TAURI_DIR}/binaries/practicego-backend-aarch64-apple-darwin"

if [ -f "${ROOT_DIR}/backend/bin/practicego-vision" ]; then
  cp "${ROOT_DIR}/backend/bin/practicego-vision" "${TAURI_DIR}/binaries/practicego-vision-aarch64-apple-darwin"
  chmod +x "${TAURI_DIR}/binaries/practicego-vision-aarch64-apple-darwin"
fi

echo "=== 3. Building Tauri 2 macOS Application Bundle (.app) ==="
cd "${DESKTOP_DIR}"
npx tauri build --bundles app --no-sign

echo "=== 4. Packaging Apple Disk Image Installer (.dmg) ==="
mkdir -p "${DMG_DIR}"
rm -f "${DMG_PATH}"

hdiutil create \
  -volname "PracticeGO" \
  -srcfolder "${APP_PATH}" \
  -ov \
  -format UDZO \
  "${DMG_PATH}"

echo "=== Packaging Complete ==="
echo "Application Bundle: ${APP_PATH} ($(du -sh "${APP_PATH}" | cut -f1))"
echo "DMG Installer:      ${DMG_PATH} ($(du -sh "${DMG_PATH}" | cut -f1))"

