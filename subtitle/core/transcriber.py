"""Speech-to-text using faster-whisper (local) or OpenAI Whisper API."""
from __future__ import annotations

import os
from datetime import timedelta
from pathlib import Path

import srt

MAX_OPENAI_FILE_BYTES = 25 * 1024 * 1024  # 25 MB

_DEFAULT_PROMPTS: dict[str, str] = {
    "ja": "以下は日本語の音声です。",
    "zh": "以下是普通話內容。",
    "en": "",
}


def transcribe(
    audio_path: str,
    output_srt: str | None = None,
    backend: str = "local",
    model: str = "large-v3",
    language: str = "ja",
    initial_prompt: str | None = None,
    device: str = "auto",
    compute_type: str = "int8",
    api_key: str | None = None,
) -> str:
    """Transcribe audio/video to SRT. Returns path to written SRT file."""
    if initial_prompt is None:
        initial_prompt = _DEFAULT_PROMPTS.get(language, "")

    input_path = Path(audio_path)
    if output_srt is None:
        output_srt = str(input_path.with_suffix(".srt"))

    if backend == "local":
        subtitles = _transcribe_local(
            audio_path, model, language, initial_prompt, device, compute_type
        )
    elif backend == "openai-api":
        key = api_key or os.environ.get("OPENAI_API_KEY")
        if not key:
            raise ValueError("OPENAI_API_KEY not set")
        subtitles = _transcribe_openai_api(audio_path, language, initial_prompt, key)
    else:
        raise ValueError(f"Unknown backend: {backend}")

    from .srt_utils import serialize_srt
    serialize_srt(subtitles, output_srt)
    return output_srt


def _transcribe_local(
    audio_path: str,
    model: str,
    language: str,
    initial_prompt: str,
    device: str,
    compute_type: str,
) -> list[srt.Subtitle]:
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        raise ImportError(
            "faster-whisper is not installed.\n"
            "Run: pip install faster-whisper"
        )

    resolved_device = device
    if device == "auto":
        try:
            import torch
            resolved_device = "cuda" if torch.cuda.is_available() else "cpu"
        except ImportError:
            resolved_device = "cpu"

    wm = WhisperModel(model, device=resolved_device, compute_type=compute_type)
    segments, _ = wm.transcribe(
        audio_path,
        language=language,
        initial_prompt=initial_prompt,
        word_timestamps=False,
        vad_filter=True,
    )

    subtitles = []
    for i, seg in enumerate(segments, start=1):
        subtitles.append(
            srt.Subtitle(
                index=i,
                start=timedelta(seconds=seg.start),
                end=timedelta(seconds=seg.end),
                content=seg.text.strip(),
            )
        )
    return subtitles


def _transcribe_openai_api(
    audio_path: str,
    language: str,
    initial_prompt: str,
    api_key: str,
) -> list[srt.Subtitle]:
    try:
        from openai import OpenAI
    except ImportError:
        raise ImportError("openai is not installed.\nRun: pip install openai")

    file_size = os.path.getsize(audio_path)
    if file_size > MAX_OPENAI_FILE_BYTES:
        raise ValueError(
            f"File size {file_size / 1024 / 1024:.1f} MB exceeds OpenAI limit of 25 MB.\n"
            "Split the file first using ffmpeg: ffmpeg -i input.mp4 -ss 0 -t 600 part1.mp4"
        )

    client = OpenAI(api_key=api_key)
    with open(audio_path, "rb") as f:
        result = client.audio.transcriptions.create(
            model="whisper-1",
            file=f,
            response_format="srt",
            language=language,
            prompt=initial_prompt,
        )

    return list(srt.parse(result))
