#!/usr/bin/env bash
# Build the app and copy it to the Desktop (the copy is skipped in CI).
#   Linux: dist/VideoMerger      (single-file executable)
#   macOS: dist/VideoMerger.app  (app bundle; must be built on a Mac)
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -d .venv ]; then
  python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' || {
    echo "Python 3.10 or newer is required (on macOS: brew install python)." >&2
    exit 1
  }
  python3 -m venv .venv
fi
.venv/bin/python -m pip install -q PySide6-Essentials pyinstaller

if [ "$(uname -s)" = "Darwin" ]; then
  MODE=--onedir
  BUILT=dist/VideoMerger.app
  COPY_NAME="Video Merger.app"
else
  MODE=--onefile
  BUILT=dist/VideoMerger
  COPY_NAME="Video Merger"
fi

.venv/bin/python -m PyInstaller --noconfirm "$MODE" --windowed --name VideoMerger \
  --exclude-module PySide6.QtNetwork --exclude-module PySide6.QtQml --exclude-module PySide6.QtQuick \
  video_merger_gui.py
echo "Built: $(pwd)/$BUILT"

if [ -z "${CI:-}" ]; then
  DESKTOP="$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Desktop")"
  TARGET="$DESKTOP/$COPY_NAME"
  if [ "$(uname -s)" = "Darwin" ]; then
    # An .app is a directory: remove the old copy, or cp would nest inside it
    rm -rf "$TARGET"
    cp -R "$BUILT" "$TARGET"
  else
    cp -f "$BUILT" "$TARGET"
  fi
  echo "Copied to: $TARGET"
fi
