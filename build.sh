#!/usr/bin/env bash
# Build a single-file executable: dist/VideoMerger
set -euo pipefail
cd "$(dirname "$0")"
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install -q PySide6-Essentials pyinstaller
.venv/bin/pyinstaller --noconfirm --onefile --windowed --name VideoMerger \
  --exclude-module PySide6.QtNetwork --exclude-module PySide6.QtQml --exclude-module PySide6.QtQuick \
  video_merger_gui.py
echo "Built: $(pwd)/dist/VideoMerger"
