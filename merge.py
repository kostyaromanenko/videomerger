
import subprocess
from pathlib import Path
import tempfile
import re


INPUT_FOLDER = Path("Videos")
OUTPUT_FILE = Path("output.mp4")


def natural_sort(path):
    return [
        int(part) if part.isdigit() else part.lower()
        for part in re.split(r"(\d+)", path.name)
    ]


def merge_videos(input_folder, output_file):
    videos = sorted(
        (
            path for path in input_folder.glob("*.mp4")
            if path.resolve() != output_file.resolve()
        ),
        key=natural_sort
    )

    if not videos:
        print("MP4-файлы не найдены.")
        return

    print(f"Найдено видео: {len(videos)}")

    for index, video in enumerate(videos, 1):
        print(f"{index}. {video.name}")

    with tempfile.NamedTemporaryFile(
        mode="w",
        suffix=".txt",
        encoding="utf-8",
        delete=False
    ) as file:
        list_path = Path(file.name)

        for video in videos:
            path = video.resolve().as_posix()
            path = path.replace("'", "'\\''")
            file.write(f"file '{path}'\n")

    command = [
        "ffmpeg",
        "-y",
        "-f", "concat",
        "-safe", "0",
        "-i", str(list_path),
        "-c", "copy",
        str(output_file)
    ]

    try:
        subprocess.run(command, check=True)
        print(f"\nГотово: {output_file.resolve()}")

    except subprocess.CalledProcessError:
        print("Ошибка при объединении видео.")

    except FileNotFoundError:
        print("FFmpeg не установлен.")

    finally:
        list_path.unlink(missing_ok=True)


if __name__ == "__main__":
    merge_videos(INPUT_FOLDER, OUTPUT_FILE)
