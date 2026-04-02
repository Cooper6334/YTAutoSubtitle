"""Proofread Chinese SRT via claude -p."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from rich.console import Console


def proofread_srt(
    srt_path: str,
    output_report: str | None = None,
    model: str | None = None,
) -> dict:
    """Proofread a Chinese SRT for typos and grammar errors. Returns report dict."""
    if output_report is None:
        p = Path(srt_path)
        output_report = str(p.with_suffix(".proofread.json"))

    srt_abs = str(Path(srt_path).resolve())
    report_abs = str(Path(output_report).resolve())

    console = Console()

    cmd = ["claude", "--allowedTools", "Read,Write,Bash", "--output-format", "stream-json", "--verbose"]
    if model:
        cmd += ["--model", model]
    cmd += ["-p", f"/proofread-subtitle {srt_abs} {report_abs}"]

    rc = _run_claude(cmd, console)

    if rc != 0:
        raise RuntimeError(f"claude 指令失敗（return code {rc}）")
    if not Path(report_abs).exists():
        raise RuntimeError(f"校對報告不存在：{report_abs}")

    return json.loads(Path(report_abs).read_text(encoding="utf-8"))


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
