# Video Merger

Desktop GUI (PySide6) that joins videos losslessly with ffmpeg's concat demuxer (`-c copy`, no re-encoding). Runs on Linux and macOS.

## Files

- `video_merger_gui.py`: the whole app
- `merge.py`: older standalone CLI script (`Videos/*.mp4` → `output.mp4`); not used by the GUI
- `build.sh`: PyInstaller build
- `.github/workflows/build-macos.yml`: Apple Silicon and Intel builds, on pushes to `main`, PRs and manual runs

## Commands

```bash
.venv/bin/python video_merger_gui.py   # run from source
./build.sh                             # build, then copy the app to the Desktop
CI=1 ./build.sh                        # build without touching the Desktop
```

`build.sh` creates `.venv` if it is missing. Python 3.10+ is required, and `ffmpeg`/`ffprobe` must be installed: they are not bundled.

There is no test suite. To check changes without a display, set `QT_QPA_PLATFORM=offscreen` and drive `MainWindow` from a script. Replace the `QMessageBox` static methods first, because real dialogs block. Generate small inputs with ffmpeg's `testsrc` and `sine` sources.

## Behaviour to preserve

- **Never write directly to the output file.** ffmpeg writes to a hidden `.videomerger-<pid>` file beside it, which replaces the output only on success. Cancelling or failing must leave an existing file untouched.
- **ffmpeg can exit 0 on mismatched inputs and still produce a broken file.** `find_mismatches()` compares streams first and the user confirms.
- **Start ffmpeg and ffprobe with `tool_env()`.** PyInstaller changes `LD_LIBRARY_PATH`, which can make system binaries load the wrong libraries.
- **Locate tools with `find_tool()`.** Apps opened from Finder don't inherit the shell's `PATH`.
- **Run merges through `QProcess`**, not a blocking `subprocess` call, so the window stays responsive.

## Build notes

- Linux builds a single file (`--onefile`); macOS builds an `.app` (`--onedir`) and must be built on a Mac.
- Keep `build.sh` compatible with macOS's bash 3.2 and BSD tools.
- `VideoMerger.spec` is generated and ignored by git. Change the PyInstaller flags in `build.sh` instead.
- The macOS app is not signed with a Developer ID or notarized.
- `Videos/` holds large personal files. Never commit or modify them.
