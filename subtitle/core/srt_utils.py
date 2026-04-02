"""SRT parsing, chunking, and merging utilities."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Generator

import srt

MAX_CHARS_PER_CHUNK = 12_000
OVERLAP_SUBTITLES = 3


def parse_srt(path: str) -> list[srt.Subtitle]:
    text = Path(path).read_text(encoding="utf-8-sig")
    return list(srt.parse(text))


def serialize_srt(subtitles: list[srt.Subtitle], path: str) -> None:
    Path(path).write_text(srt.compose(subtitles), encoding="utf-8")


def _format_entry(sub: srt.Subtitle) -> str:
    return f"[{sub.index}] {srt.timedelta_to_srt_timestamp(sub.start)} --> {srt.timedelta_to_srt_timestamp(sub.end)}\n{sub.content}\n\n"


def format_chunk_for_prompt(subtitles: list[srt.Subtitle]) -> str:
    return "".join(_format_entry(s) for s in subtitles)


def format_paired_chunk_for_prompt(
    source: list[srt.Subtitle],
    translated: list[srt.Subtitle],
) -> str:
    """Format source+translated side-by-side for QC prompts."""
    lines = []
    trans_by_idx = {s.index: s for s in translated}
    for s in source:
        t = trans_by_idx.get(s.index)
        ts = srt.timedelta_to_srt_timestamp(s.start)
        te = srt.timedelta_to_srt_timestamp(s.end)
        lines.append(f"[{s.index}] {ts} --> {te}")
        lines.append(f"JA: {s.content}")
        lines.append(f"ZH: {t.content if t else '(missing)'}")
        lines.append("")
    return "\n".join(lines)


def chunk_subtitles(
    subtitles: list[srt.Subtitle],
    max_chars: int = MAX_CHARS_PER_CHUNK,
    overlap: int = OVERLAP_SUBTITLES,
) -> Generator[list[srt.Subtitle], None, None]:
    current_chunk: list[srt.Subtitle] = []
    current_size = 0

    for sub in subtitles:
        entry_size = len(_format_entry(sub))
        if current_size + entry_size > max_chars and current_chunk:
            yield current_chunk
            current_chunk = current_chunk[-overlap:]
            current_size = sum(len(_format_entry(s)) for s in current_chunk)
        current_chunk.append(sub)
        current_size += entry_size

    if current_chunk:
        yield current_chunk


def merge_chunks(chunks: list[list[srt.Subtitle]]) -> list[srt.Subtitle]:
    seen: set[int] = set()
    merged: list[srt.Subtitle] = []
    for chunk in chunks:
        for sub in chunk:
            if sub.index not in seen:
                seen.add(sub.index)
                merged.append(sub)
    return sorted(merged, key=lambda s: s.index)


def parse_chunk_from_response(
    response_text: str,
    original_chunk: list[srt.Subtitle],
) -> list[srt.Subtitle]:
    """
    Parse [N] tagged response back into subtitles.
    Timestamps are always taken from the originals.
    Falls back to original content on parse failure.
    """
    orig_by_idx = {s.index: s for s in original_chunk}

    # Match blocks: [N] <timestamp line>\n<content until next [N] or EOF>
    pattern = re.compile(
        r"\[(\d+)\][^\n]*\n(.*?)(?=\[\d+\]|\Z)",
        re.DOTALL,
    )

    found: dict[int, str] = {}
    for m in pattern.finditer(response_text):
        idx = int(m.group(1))
        content = m.group(2).strip()
        found[idx] = content

    result: list[srt.Subtitle] = []
    for orig in original_chunk:
        content = found.get(orig.index, orig.content)
        result.append(
            srt.Subtitle(
                index=orig.index,
                start=orig.start,
                end=orig.end,
                content=content,
            )
        )
    return result
