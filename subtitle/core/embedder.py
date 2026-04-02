"""Embed subtitles into video using FFmpeg."""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
from pathlib import Path


def check_ffmpeg() -> str:
    path = shutil.which("ffmpeg")
    if not path:
        raise EnvironmentError(
            "ffmpeg not found in PATH.\n"
            "Install via:\n"
            "  Windows: winget install ffmpeg\n"
            "  macOS:   brew install ffmpeg\n"
            "  Linux:   sudo apt install ffmpeg"
        )
    return path


def hardcode_subtitles(
    video_path: str,
    srt_path: str,
    output_path: str,
    font_name: str = "Noto Sans TC",
    font_size: int = 24,
) -> None:
    """Burn subtitles permanently into video frames."""
    ffmpeg = check_ffmpeg()

    # On Windows, the subtitles filter path needs forward slashes and escaped colon
    srt_filter_path = _escape_filter_path(srt_path)

    style = f"FontName={font_name},FontSize={font_size},Alignment=2"
    vf = f"subtitles={srt_filter_path}:force_style='{style}'"

    cmd = [
        ffmpeg,
        "-i", video_path,
        "-vf", vf,
        "-c:a", "copy",
        "-y",
        output_path,
    ]
    _run(cmd)


def softcode_subtitles(
    video_path: str,
    srt_path: str,
    output_path: str,
    subtitle_language: str = "zho",
    subtitle_title: str = "Traditional Chinese",
) -> None:
    """
    Mux subtitles as a separate stream.
    Forces MKV output for proper CJK subtitle support.
    """
    ffmpeg = check_ffmpeg()

    out = Path(output_path)
    if out.suffix.lower() == ".mp4":
        out = out.with_suffix(".mkv")
        output_path = str(out)

    cmd = [
        ffmpeg,
        "-i", video_path,
        "-i", srt_path,
        "-c", "copy",
        "-c:s", "srt",
        "-metadata:s:s:0", f"language={subtitle_language}",
        "-metadata:s:s:0", f"title={subtitle_title}",
        "-y",
        output_path,
    ]
    _run(cmd)


def _escape_filter_path(path: str) -> str:
    """Escape a file path for use in FFmpeg's subtitles= filter."""
    # Convert to absolute path with forward slashes
    abs_path = str(Path(path).resolve())

    if platform.system() == "Windows":
        # Replace backslashes and escape the drive colon: C:\foo → C\\:/foo
        abs_path = abs_path.replace("\\", "/")
        if len(abs_path) >= 2 and abs_path[1] == ":":
            abs_path = abs_path[0] + "\\\\:" + abs_path[2:]

    # Escape special filter graph characters
    abs_path = abs_path.replace("'", "\\'").replace("[", "\\[").replace("]", "\\]")
    return abs_path


def _run(cmd: list[str]) -> None:
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
        if result.returncode != 0:
            raise RuntimeError(
                f"FFmpeg failed (exit {result.returncode}):\n{result.stderr}"
            )
    except FileNotFoundError:
        raise EnvironmentError("ffmpeg not found in PATH")
