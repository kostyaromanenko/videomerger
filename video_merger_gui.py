"""Video Merger — a small GUI around ffmpeg's concat demuxer (lossless, no re-encode)."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PySide6.QtCore import QProcess, QProcessEnvironment, QStandardPaths, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

VIDEO_EXTS = {".mp4", ".mkv", ".mov", ".m4v", ".ts", ".webm", ".avi"}


# Apps opened from Finder don't inherit the shell's PATH, so check the usual
# Homebrew (Apple Silicon, Intel) and MacPorts locations explicitly.
MACOS_TOOL_DIRS = ("/opt/homebrew/bin", "/usr/local/bin", "/opt/local/bin")


def natural_key(path: Path):
    return [int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", path.name)]


def find_tool(name: str) -> str | None:
    """Look next to the executable first (for bundled builds), then on PATH, then in macOS package manager dirs."""
    base = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
    for candidate in (base / name, base / f"{name}.exe"):
        if candidate.is_file():
            return str(candidate)
    found = shutil.which(name)
    if not found and sys.platform == "darwin":
        found = shutil.which(name, path=":".join(MACOS_TOOL_DIRS))
    return found


def default_output() -> Path:
    """The system's videos folder, or its "Videos" subfolder if there is one."""
    movies = QStandardPaths.writableLocation(QStandardPaths.MoviesLocation)
    folder = Path(movies) if movies else Path.home()
    if (folder / "Videos").is_dir():
        folder = folder / "Videos"
    return folder / "merged.mp4"


def tool_env() -> dict[str, str]:
    """Environment for ffmpeg/ffprobe.

    PyInstaller points LD_LIBRARY_PATH at the bundled libraries, which could make
    the system's ffmpeg load the wrong ones. Restore the original value.
    """
    env = dict(os.environ)
    if getattr(sys, "frozen", False):
        original = env.pop("LD_LIBRARY_PATH_ORIG", None)
        env.pop("LD_LIBRARY_PATH", None)
        if original:
            env["LD_LIBRARY_PATH"] = original
    return env


def probe(ffprobe: str, path: Path) -> tuple[float, list[dict] | None]:
    """Return (duration in seconds, audio/video streams); (0.0, None) if unreadable."""
    try:
        out = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries",
             "format=duration:stream=codec_type,codec_name,width,height,pix_fmt,"
             "sample_rate,channels,time_base:stream_disposition=attached_pic",
             "-of", "json", str(path)],
            capture_output=True, encoding="utf-8", errors="replace", check=True, env=tool_env(),
        ).stdout
        info = json.loads(out)
    except (OSError, subprocess.SubprocessError, ValueError):
        return 0.0, None
    streams = [
        s for s in info.get("streams", [])
        if s.get("codec_type") in ("video", "audio")
        and not s.get("disposition", {}).get("attached_pic")  # cover art
    ]
    try:
        duration = float(info["format"]["duration"])
    except (KeyError, ValueError):
        duration = 0.0
    return duration, streams


STREAM_FIELDS = {
    "codec_type": "stream type",
    "codec_name": "codec",
    "width": "width",
    "height": "height",
    "pix_fmt": "pixel format",
    "sample_rate": "sample rate",
    "channels": "audio channels",
    "time_base": "time base",
}


def find_mismatches(videos: list[Path], streams: list[list[dict] | None]) -> list[str]:
    """Describe how each video differs from the first one; empty if all match."""
    problems = [f"{v.name}: could not be read" for v, s in zip(videos, streams) if s is None]
    readable = [(v, s) for v, s in zip(videos, streams) if s is not None]
    if not readable:
        return problems
    reference = readable[0][1]
    for video, own in readable[1:]:
        if len(own) != len(reference):
            problems.append(f"{video.name}: {len(own)} audio/video streams instead of {len(reference)}")
            continue
        for ref, cur in zip(reference, own):
            for field, label in STREAM_FIELDS.items():
                if ref.get(field) != cur.get(field):
                    problems.append(f"{video.name}: {ref.get('codec_type')} {label} is "
                                    f"{cur.get(field)} instead of {ref.get(field)}")
    return problems


def human_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} PB"


class MainWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Video Merger")
        self.resize(720, 560)
        self.setAcceptDrops(True)

        self.ffmpeg = find_tool("ffmpeg")
        self.ffprobe = find_tool("ffprobe")
        self.process: QProcess | None = None
        self.list_path: Path | None = None
        self.partial: Path | None = None
        self.total_seconds = 0.0

        # File list
        self.list = QListWidget()
        self.list.setDragDropMode(QAbstractItemView.InternalMove)
        self.list.setSelectionMode(QAbstractItemView.ExtendedSelection)

        btn_add = QPushButton("Add files…")
        btn_folder = QPushButton("Add folder…")
        btn_up = QPushButton("▲ Up")
        btn_down = QPushButton("▼ Down")
        btn_sort = QPushButton("Sort by name")
        btn_remove = QPushButton("Remove")
        btn_clear = QPushButton("Clear")
        btn_add.clicked.connect(self.add_files)
        btn_folder.clicked.connect(self.add_folder)
        btn_up.clicked.connect(lambda: self.move_selected(-1))
        btn_down.clicked.connect(lambda: self.move_selected(1))
        btn_sort.clicked.connect(self.sort_items)
        btn_remove.clicked.connect(self.remove_selected)
        btn_clear.clicked.connect(self.list.clear)

        side = QVBoxLayout()
        for b in (btn_add, btn_folder, btn_up, btn_down, btn_sort, btn_remove, btn_clear):
            side.addWidget(b)
        side.addStretch()

        top = QHBoxLayout()
        top.addWidget(self.list, 1)
        top.addLayout(side)

        # Output
        self.output_edit = QLineEdit(str(default_output()))
        btn_out = QPushButton("Browse…")
        btn_out.clicked.connect(self.choose_output)
        out_row = QHBoxLayout()
        out_row.addWidget(QLabel("Output:"))
        out_row.addWidget(self.output_edit, 1)
        out_row.addWidget(btn_out)

        # Run controls
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setFormat("%p%")
        self.btn_merge = QPushButton("Merge")
        self.btn_merge.setDefault(True)
        self.btn_merge.clicked.connect(self.start_merge)
        self.btn_cancel = QPushButton("Cancel")
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self.cancel_merge)
        run_row = QHBoxLayout()
        run_row.addWidget(self.progress, 1)
        run_row.addWidget(self.btn_merge)
        run_row.addWidget(self.btn_cancel)

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(2000)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Videos to merge (drag to reorder, or drop files here):"))
        layout.addLayout(top, 3)
        layout.addLayout(out_row)
        layout.addLayout(run_row)
        layout.addWidget(self.log, 2)

        if not self.ffmpeg:
            self.write_log("⚠ ffmpeg not found. Install ffmpeg or place it next to this program.")

    # ---------- list management ----------
    def add_paths(self, paths):
        existing = {self.list.item(i).data(Qt.UserRole) for i in range(self.list.count())}
        for p in paths:
            p = Path(p).resolve()
            if p.suffix.lower() in VIDEO_EXTS and p.is_file() and str(p) not in existing:
                item = QListWidgetItem(f"{p.name}   ({human_size(p.stat().st_size)})")
                item.setData(Qt.UserRole, str(p))
                item.setToolTip(str(p))
                self.list.addItem(item)
                existing.add(str(p))

    def add_files(self):
        exts = " ".join(f"*{e}" for e in sorted(VIDEO_EXTS))
        files, _ = QFileDialog.getOpenFileNames(self, "Select videos", "", f"Videos ({exts});;All files (*)")
        self.add_paths(sorted(map(Path, files), key=natural_key))

    def add_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Select folder")
        if folder:
            self.add_paths(sorted(Path(folder).iterdir(), key=natural_key))

    def move_selected(self, delta):
        rows = sorted((self.list.row(i) for i in self.list.selectedItems()), reverse=delta > 0)
        edge = 0 if delta < 0 else self.list.count() - 1
        moved = []
        for row in rows:
            if row == edge:  # already as far as it can go; later items stop next to it
                edge -= delta
                moved.append(self.list.item(row))
                continue
            item = self.list.takeItem(row)
            self.list.insertItem(row + delta, item)
            moved.append(item)
        self.list.clearSelection()
        for item in moved:
            item.setSelected(True)

    def sort_items(self):
        paths = [Path(self.list.item(i).data(Qt.UserRole)) for i in range(self.list.count())]
        self.list.clear()
        self.add_paths(sorted(paths, key=natural_key))

    def remove_selected(self):
        for item in self.list.selectedItems():
            self.list.takeItem(self.list.row(item))

    def choose_output(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save merged video", self.output_edit.text(),
                                              "MP4 (*.mp4);;MKV (*.mkv);;All files (*)")
        if path:
            self.output_edit.setText(path)

    # drag & drop from file manager
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = []
        for url in e.mimeData().urls():
            p = Path(url.toLocalFile())
            paths.extend(sorted(p.iterdir(), key=natural_key) if p.is_dir() else [p])
        self.add_paths(paths)

    # ---------- merging ----------
    def write_log(self, text):
        self.log.appendPlainText(text)

    def set_running(self, running):
        self.btn_merge.setEnabled(not running)
        self.btn_cancel.setEnabled(running)
        self.list.setEnabled(not running)

    def confirm_mismatches(self, problems):
        if not problems:
            return True
        shown = "\n".join(f"• {p}" for p in problems[:8])
        if len(problems) > 8:
            shown += f"\n…and {len(problems) - 8} more"
        answer = QMessageBox.warning(
            self, "Videos don't match",
            "These videos differ, so the merged file may not play correctly:\n\n"
            f"{shown}\n\nMerge anyway?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        return answer == QMessageBox.Yes

    def start_merge(self):
        if not self.ffmpeg:
            QMessageBox.critical(self, "ffmpeg missing", "ffmpeg was not found on this system.")
            return
        videos = [Path(self.list.item(i).data(Qt.UserRole)) for i in range(self.list.count())]
        if len(videos) < 2:
            QMessageBox.information(self, "Video Merger", "Add at least two videos.")
            return
        output = Path(self.output_edit.text()).expanduser()
        if output.resolve() in {v.resolve() for v in videos}:
            QMessageBox.warning(self, "Video Merger", "The output file can't be one of the inputs.")
            return
        if output.is_dir():
            QMessageBox.warning(self, "Video Merger", "The output path is a folder. Add a file name.")
            return

        self.total_seconds = 0.0
        if self.ffprobe:
            durations, streams = zip(*(probe(self.ffprobe, v) for v in videos))
            # One unknown duration would make the percentage wrong
            self.total_seconds = sum(durations) if all(durations) else 0.0
            if not self.confirm_mismatches(find_mismatches(videos, list(streams))):
                return

        if output.exists():
            if QMessageBox.question(self, "Overwrite?", f"{output.name} exists. Overwrite?") != QMessageBox.Yes:
                return
        output.parent.mkdir(parents=True, exist_ok=True)

        with tempfile.NamedTemporaryFile("w", suffix=".txt", encoding="utf-8", delete=False) as f:
            for v in videos:
                f.write("file '{}'\n".format(v.resolve().as_posix().replace("'", "'\\''")))
            self.list_path = Path(f.name)

        self.progress.setValue(0)
        if not self.total_seconds:
            self.progress.setRange(0, 0)  # busy indicator

        self.log.clear()
        self.write_log(f"Merging {len(videos)} videos → {output}")
        for i, v in enumerate(videos, 1):
            self.write_log(f"  {i}. {v.name}")

        # Write next to the target and rename on success, so that a cancelled or
        # failed merge never damages an existing file.
        self.output = output
        self.partial = output.with_name(f".videomerger-{os.getpid()}{output.suffix}")
        env = QProcessEnvironment()
        for key, value in tool_env().items():
            env.insert(key, value)
        self.process = QProcess(self)
        self.process.setProcessEnvironment(env)
        self.process.readyReadStandardOutput.connect(self.on_stdout)
        self.process.readyReadStandardError.connect(self.on_stderr)
        self.process.finished.connect(self.on_finished)
        self.process.errorOccurred.connect(self.on_error)
        self.process.start(self.ffmpeg, [
            "-y", "-hide_banner", "-loglevel", "error", "-nostats",
            "-f", "concat", "-safe", "0", "-i", str(self.list_path),
            "-c", "copy", "-progress", "pipe:1",
            str(self.partial),
        ])
        self.set_running(True)

    def on_stdout(self):
        data = bytes(self.process.readAllStandardOutput()).decode(errors="replace")
        for line in data.splitlines():
            if line.startswith("out_time_us=") and self.total_seconds:
                try:
                    secs = int(line.split("=", 1)[1]) / 1_000_000
                except ValueError:
                    continue
                self.progress.setValue(min(1000, int(secs / self.total_seconds * 1000)))

    def on_stderr(self):
        data = bytes(self.process.readAllStandardError()).decode(errors="replace").strip()
        if data:
            self.write_log(data)

    def on_error(self, err):
        if err == QProcess.FailedToStart:
            self.write_log("Failed to start ffmpeg.")
            self.cleanup()

    def on_finished(self, code, status):
        cancelled = getattr(self, "_cancelled", False)
        self._cancelled = False
        error = None
        if not cancelled and status == QProcess.NormalExit and code == 0:
            try:
                os.replace(self.partial, self.output)
                self.partial = None
            except OSError as e:
                error = e
        self.cleanup()
        if cancelled:
            self.write_log("Cancelled.")
        elif error:
            self.write_log(f"\n✖ Could not save {self.output}: {error}")
        elif status == QProcess.NormalExit and code == 0:
            self.progress.setValue(1000)
            self.write_log(f"\n✔ Done: {self.output}  ({human_size(self.output.stat().st_size)})")
            QMessageBox.information(self, "Video Merger", f"Done!\n{self.output}")
        else:
            self.write_log(f"\n✖ ffmpeg failed (exit code {code}). "
                           "Inputs must share the same codecs/resolution for lossless merging.")

    def cancel_merge(self):
        if self.process and self.process.state() != QProcess.NotRunning:
            self._cancelled = True
            self.process.kill()

    def cleanup(self):
        self.progress.setRange(0, 1000)
        self.set_running(False)
        if self.list_path:
            self.list_path.unlink(missing_ok=True)
            self.list_path = None
        if self.partial:
            self.partial.unlink(missing_ok=True)
            self.partial = None

    def closeEvent(self, e):
        if self.process and self.process.state() != QProcess.NotRunning:
            if QMessageBox.question(self, "Quit?", "A merge is running. Cancel it and quit?") != QMessageBox.Yes:
                e.ignore()
                return
            self.cancel_merge()
            self.process.waitForFinished(3000)
        e.accept()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Video Merger")
    win = MainWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
