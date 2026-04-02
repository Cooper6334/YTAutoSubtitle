"""Translate SRT subtitles from Japanese to Traditional Chinese via claude -p."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from rich.console import Console


def translate_srt(
    input_srt: str,
    output_srt: str | None = None,
    model: str | None = None,
    **_kwargs,
) -> str:
    """Translate a Japanese SRT file to Traditional Chinese. Returns output path."""
    if output_srt is None:
        p = Path(input_srt)
        output_srt = str(p.with_stem(p.stem + ".zh"))

    input_abs = str(Path(input_srt).resolve())
    output_abs = str(Path(output_srt).resolve())

    console = Console()

    cmd = ["claude", "--allowedTools", "Read,Write", "--output-format", "stream-json", "--verbose"]
    if model:
        cmd += ["--model", model]
    cmd += ["-p", f"/translate-subtitle {input_abs} {output_abs}"]

    rc = _run_claude(cmd, console)

    if rc != 0:
        raise RuntimeError(f"claude 指令失敗（return code {rc}）")
    if not Path(output_abs).exists():
        raise RuntimeError(f"輸出檔案不存在：{output_abs}")

    return output_srt


def _run_claude(cmd: list[str], console: Console) -> int:
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    for raw_line in proc.stdout:
        raw_line = raw_line.rstrip()
        if not raw_line:
            continue
        try:
            event = json.loads(raw_line)
            etype = event.get("type", "")
            if etype == "assistant":
                for block in event.get("message", {}).get("content", []):
                    if block.get("type") == "text":
                        text = block["text"].strip()
                        if text:
                            console.print(f"  [dim]{text[:120]}[/dim]")
                    elif block.get("type") == "tool_use":
                        console.print(f"  [dim][{block.get('name', '?')}][/dim]")
            elif etype == "result" and event.get("subtype") == "error":
                console.print(f"[red]錯誤:[/red] {event.get('error', '')}")
        except json.JSONDecodeError:
            pass
    proc.wait()
    return proc.returncode
