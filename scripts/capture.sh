#!/usr/bin/env bash
# capture.sh — grab a raw screenshot from a booted iOS Simulator into an
# app's screenshots/ folder, ready for `make generate`.
#
# This is intentionally NOT a full XCUITest capture pipeline. It just wraps
# `xcrun simctl io booted screenshot`, which only captures whatever is
# currently on screen. That means:
#
#   1. YOU manually navigate the app in the Simulator to the screen you
#      want (tap to the right tab/page, let content load, etc).
#   2. THEN you run this script to save that exact frame.
#
# ⚠️ FOR FINAL / REAL App Store marketing screenshots: the app MUST be
# running as a release (or at least profile) build. For Flutter apps, e.g.
#   flutter run --release -d <simulator-udid>
# A debug build (the default `flutter run`) stamps a "DEBUG" ribbon in the
# top-right corner — that's baked into whatever this script captures, and
# `generate.py` has no way to remove it afterwards. Debug captures are fine
# for previewing the pipeline, NOT fine to actually submit. Re-capture from
# a release/profile build before the real App Store Connect upload.
#
# Usage:
#   scripts/capture.sh <AppName> <output-filename.png> [device-udid-or-"booted"]
#
# Examples:
#   scripts/capture.sh MyApp 01_screen1.png
#   scripts/capture.sh MyApp 02_screen2.png booted
#   scripts/capture.sh MyApp 03_extra.png D9EEF77A-6534-4E62-8350-0247F47F7A73
#
# Output goes to apps/<AppName>/screenshots/<output-filename.png>
# (or apps/<AppName>/screenshots/iphone/ if you want a device-specific
# override — see the main README's "Adding a new app" section).

set -euo pipefail

APP_NAME="${1:?Usage: capture.sh <AppName> <output-filename.png> [device]}"
OUT_FILE="${2:?Usage: capture.sh <AppName> <output-filename.png> [device]}"
DEVICE="${3:-booted}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(dirname "$SCRIPT_DIR")"
OUT_DIR="$REPO_ROOT/apps/$APP_NAME/screenshots"
OUT_PATH="$OUT_DIR/$OUT_FILE"

mkdir -p "$OUT_DIR"

echo "▶ Capturing from simulator ($DEVICE) -> $OUT_PATH"
echo "  (make sure the app is already showing the screen you want before this runs)"

xcrun simctl io "$DEVICE" screenshot "$OUT_PATH"

echo "✓ Saved: $OUT_PATH"
