"""Download YouTube (and other) videos via yt-dlp."""
from __future__ import annotations

from pathlib import Path

# Local ffmpeg binary (downloaded by download_ffmpeg.py)
_BIN_DIR = Path(__file__).resolve().parent.parent.parent / "bin"


def _ffmpeg_location() -> str | None:
    """Return path to local bin/ if ffmpeg.exe is present, else None."""
    return str(_BIN_DIR) if (_BIN_DIR / "ffmpeg.exe").exists() else None


def download(
    url: str,
    output_dir: str = ".",
    filename: str | None = None,
    audio_only: bool = False,
    quality: str = "best",
) -> str:
    """Download a video or audio from URL. Returns path to downloaded file."""
    try:
        import yt_dlp
    except ImportError:
        raise ImportError("yt-dlp is not installed.\nRun: pip install yt-dlp")

    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    outtmpl = str(out_dir / (filename if filename else "%(title)s.%(ext)s"))

    if audio_only:
        ydl_opts = {
            "format": "bestaudio[ext=m4a]/bestaudio[ext=webm]/bestaudio/best",
            "outtmpl": outtmpl,
        }
    else:
        fmt = _build_video_format(quality)
        ydl_opts = {
            "format": fmt,
            "outtmpl": outtmpl,
            "merge_output_format": "mp4",
        }

    ffmpeg = _ffmpeg_location()
    if ffmpeg:
        ydl_opts["ffmpeg_location"] = ffmpeg

    ydl_opts["progress_hooks"] = []

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        ydl.download([url])

    # yt-dlp merges video+audio after downloading parts, so the hook would
    # capture the pre-merge filename. Instead, scan the output directory for
    # the final file directly.
    prefer_ext = "m4a" if audio_only else "mp4"
    candidates = sorted(
        [f for f in out_dir.iterdir() if f.suffix == f".{prefer_ext}" and not f.name.startswith("_")],
        key=lambda f: f.stat().st_mtime,
        reverse=True,
    )
    if candidates:
        return str(candidates[0])

    # Fallback: any video/audio file in the directory
    for ext in ("mp4", "mkv", "webm", "m4a", "mp3", "wav"):
        fallback = sorted(
            [f for f in out_dir.iterdir() if f.suffix == f".{ext}" and not f.name.startswith("_")],
            key=lambda f: f.stat().st_mtime,
            reverse=True,
        )
        if fallback:
            return str(fallback[0])

    raise RuntimeError("Download finished but output file could not be found.")


def _build_video_format(quality: str) -> str:
    if quality == "best":
        return "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best"
    if quality == "1080p":
        return "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=1080]+bestaudio/best"
    if quality == "720p":
        return "bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=720]+bestaudio/best"
    if quality == "480p":
        return "bestvideo[height<=480][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=480]+bestaudio/best"
    return quality  # allow raw yt-dlp format string
