"""Subtitle Tool — GUI application."""
import os
import sys
import json
import shutil
import tempfile
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

# Ensure working directory is always the project root so .claude/commands/ is found
_APP_DIR = Path(__file__).resolve().parent
os.chdir(_APP_DIR)

# Add local bin/ to PATH so ffmpeg/ffprobe are found by yt-dlp and faster-whisper
_BIN_DIR = _APP_DIR / "bin"
if _BIN_DIR.exists():
    os.environ["PATH"] = str(_BIN_DIR) + os.pathsep + os.environ.get("PATH", "")

import srt as srtlib
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QScrollArea, QLabel, QTextEdit, QFrame, QFileDialog, QMessageBox,
    QToolBar, QDialog, QDialogButtonBox, QLineEdit,
    QFormLayout, QComboBox, QCheckBox, QPushButton, QRadioButton, QButtonGroup,
    QProgressBar,
)
from PySide6.QtGui import QAction, QFont
from PySide6.QtCore import Qt, QThread, Signal


_opencc_s2twp = None

def _simp_to_trad(text: str) -> str:
    """Convert Simplified Chinese to Traditional Chinese (Taiwan) via OpenCC s2twp."""
    global _opencc_s2twp
    try:
        if _opencc_s2twp is None:
            import opencc
            _opencc_s2twp = opencc.OpenCC("s2t")
        return _opencc_s2twp.convert(text)
    except ImportError:
        return text


_LANG_PROMPTS = {
    "ja": "以下は日本語の音声です。",
    "zh": "以下是繁體中文（台灣用語）內容，請使用繁體中文字輸出，不要使用簡體字。",
    "en": "",
}

_SKILL_FILES = {
    "translate": "translate-subtitle",
    "proofread": "proofread-subtitle",
}

def _load_default_prompts() -> dict[str, str]:
    result = {}
    for key, name in _SKILL_FILES.items():
        p = _APP_DIR / ".claude" / "commands" / f"{name}.rules.md"
        result[key] = p.read_text(encoding="utf-8") if p.exists() else ""
    return result

_DEFAULT_PROMPTS: dict[str, str] = _load_default_prompts()


# ── SRT helpers ───────────────────────────────────────────────────────────────

def _ts(td) -> str:
    return srtlib.timedelta_to_srt_timestamp(td)


def _parse_srt_file(path: str) -> list[dict]:
    text = Path(path).read_text(encoding="utf-8-sig")
    return [
        {
            "index": sub.index,
            "start": _ts(sub.start),
            "end": _ts(sub.end),
            "original": sub.content,
            "translation": "",
            "proofread": "",
            "ai_suggestions": [],
            "include": True,
        }
        for sub in srtlib.parse(text)
    ]


def _entries_to_srt(entries: list[dict], field: str = "original") -> str:
    """Write entries to SRT using the specified field, falling back to 'original'."""
    subs = []
    for e in entries:
        content = e.get(field) or e["original"]
        subs.append(srtlib.Subtitle(
            index=e["index"],
            start=srtlib.srt_timestamp_to_timedelta(e["start"]),
            end=srtlib.srt_timestamp_to_timedelta(e["end"]),
            content=content,
        ))
    return srtlib.compose(subs)


def _write_temp_srt(entries: list[dict], field: str = "original") -> str:
    path = tempfile.mktemp(suffix=".srt")
    Path(path).write_text(_entries_to_srt(entries, field), encoding="utf-8")
    return path


def _write_temp_txt_for_proofread(entries: list[dict], field: str = "original") -> str:
    """Write entries as index+text only (no timestamps) for proofread."""
    lines = []
    for e in entries:
        content = (e.get(field) or e["original"]).strip()
        lines.append(f"{e['index']}\n{content}\n")
    path = tempfile.mktemp(suffix=".txt")
    Path(path).write_text("\n".join(lines), encoding="utf-8")
    return path


def _format_proofread_issues(issues: list) -> str:
    """Extract the final corrected text from a list of issues for one subtitle."""
    corrected = ""
    for issue in issues:
        c = (issue.get("corrected") or issue.get("suggestion") or "").strip()
        if c:
            corrected = c
    return corrected


def _format_ai_notes(issues: list) -> str:
    """Format issue explanations for the AI 建議 field."""
    lines = []
    for issue in issues:
        t = (issue.get("type") or issue.get("category", "")).strip()
        expl = issue.get("explanation", "").strip()
        orig = issue.get("original", "").strip()
        sugg = (issue.get("corrected") or issue.get("suggestion") or "").strip()
        line = f"[{t}]" if t else ""
        if expl:
            line = (line + " " + expl).strip()
        if orig and sugg and orig != sugg:
            line += f"\n  {orig} → {sugg}"
        if line:
            lines.append(line)
    return "\n".join(lines)


# ── Shared transcription logic ────────────────────────────────────────────────

def _run_transcribe(audio_path: str, language: str, model: str, log_fn, hotwords: str = "") -> list[dict]:
    """Run faster-whisper with per-segment progress. Returns entries list."""
    from faster_whisper import WhisperModel

    device = "cpu"
    try:
        import torch
        device = "cuda" if torch.cuda.is_available() else "cpu"
    except ImportError:
        pass

    high_quality = (model == "large-v3")
    compute_type = "float16" if (high_quality and device == "cuda") else "int8"
    log_fn(f"載入模型：{model}（{device} / {compute_type}）")
    wm = WhisperModel(model, device=device, compute_type=compute_type)

    log_fn("分析音訊...")
    segments, info = wm.transcribe(
        audio_path,
        language=language,
        initial_prompt=_LANG_PROMPTS.get(language, ""),
        word_timestamps=False,
        vad_filter=True,
        beam_size=10 if high_quality else 5,
        patience=2.0 if high_quality else 1.0,
        repetition_penalty=1.2 if high_quality else 1.1,
        hotwords=hotwords if hotwords else None,
    )

    duration = info.duration
    log_fn(f"音訊長度：{duration:.1f} 秒，開始轉錄...")

    subs = []
    for i, seg in enumerate(segments, start=1):
        content = seg.text.strip()
        if language == "zh":
            content = _simp_to_trad(content)
        subs.append(srtlib.Subtitle(
            index=i,
            start=timedelta(seconds=seg.start),
            end=timedelta(seconds=seg.end),
            content=content,
        ))
        pct = int(seg.end / duration * 100) if duration > 0 else 0
        log_fn(f"[{pct:3d}%] {content[:60]}")

    subs = _split_long_subtitles(subs)
    return [
        {
            "index": s.index,
            "start": _ts(s.start),
            "end": _ts(s.end),
            "original": s.content,
            "translation": "",
            "proofread": "",
            "ai_suggestions": [],
            "include": True,
        }
        for s in subs
    ]


_MAX_SUBTITLE_CHARS = 50


def _split_long_subtitles(subs: list, max_chars: int = _MAX_SUBTITLE_CHARS) -> list:
    """Split any subtitle longer than max_chars into proportionally timed pieces."""
    result = []
    for sub in subs:
        text = sub.content
        if len(text) <= max_chars:
            result.append(sub)
            continue
        pieces = [text[i:i + max_chars] for i in range(0, len(text), max_chars)]
        duration = (sub.end - sub.start) / len(pieces)
        for j, piece in enumerate(pieces):
            result.append(srtlib.Subtitle(
                index=0,
                start=sub.start + duration * j,
                end=sub.start + duration * (j + 1),
                content=piece.strip(),
            ))
    for i, sub in enumerate(result, start=1):
        sub.index = i
    return result


# ── Workers ───────────────────────────────────────────────────────────────────

class TranscribeWorker(QThread):
    finished = Signal(list)
    error = Signal(str)
    log = Signal(str)

    def __init__(self, audio_path: str, language: str = "ja", model: str = "large-v3", hotwords: str = ""):
        super().__init__()
        self.audio_path = audio_path
        self.language = language
        self.model = model
        self.hotwords = hotwords

    def run(self):
        try:
            entries = _run_transcribe(self.audio_path, self.language, self.model, self.log.emit, self.hotwords)
            self.finished.emit(entries)
        except Exception as e:
            self.error.emit(str(e))


class DownloadWorker(QThread):
    """Download only — no transcription."""
    finished = Signal(str, str)  # video_path, project_dir
    error = Signal(str)
    log = Signal(str)

    def __init__(self, url: str):
        super().__init__()
        self._url = url

    def run(self):
        try:
            from subtitle.core.downloader import download

            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            proj_dir = Path("results") / ts
            proj_dir.mkdir(parents=True, exist_ok=True)

            self.log.emit(f"下載中：{self._url}")
            video = download(url=self._url, output_dir=str(proj_dir), audio_only=False)
            self.log.emit(f"下載完成：{Path(video).name}")
            self.finished.emit(str(Path(video).resolve()), str(proj_dir.resolve()))
        except Exception as e:
            self.error.emit(str(e))


class ClaudeWorker(QThread):
    finished = Signal(int)
    log = Signal(str)

    def __init__(self, cmd: list[str]):
        super().__init__()
        self.cmd = cmd

    def run(self):
        proc = subprocess.Popen(
            self.cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=str(_APP_DIR),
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
                                self.log.emit(text[:120])
                        elif block.get("type") == "tool_use":
                            self.log.emit(f"[{block.get('name', '?')}]")
                elif etype == "result" and event.get("subtype") == "error":
                    self.log.emit(f"[錯誤] {event.get('error', '')}")
            except json.JSONDecodeError:
                # Non-JSON output from claude CLI (error messages, etc.)
                self.log.emit(f"  {raw_line[:150]}")
        proc.wait()
        self.finished.emit(proc.returncode)


# ── ProofreadWorker ───────────────────────────────────────────────────────────

class ProofreadWorker(QThread):
    """Two-phase proofread: scan full text → correction table, then chunk-by-chunk."""
    finished = Signal(int, str)   # rc, merged_json_path
    log = Signal(str)

    def __init__(self, entries: list, field: str):
        super().__init__()
        self._entries = entries
        self._field = field
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        # Phase 1: scan full text
        full_txt = _write_temp_txt_for_proofread(self._entries, self._field)
        corrections_json = tempfile.mktemp(suffix=".corrections.json")
        self.log.emit("🔍 第一階段：掃描全文建立錯字糾正表...")
        cmd1 = [
            "claude", "--allowedTools", "Read,Write,Bash",
            "--output-format", "stream-json", "--verbose",
            "-p", f'/proofread-subtitle-scan "{full_txt}" "{corrections_json}"',
        ]
        rc1 = self._run_claude(cmd1)
        Path(full_txt).unlink(missing_ok=True)
        if self._cancelled:
            self.finished.emit(1, "")
            return
        if rc1 != 0:
            self.log.emit(f"[警告] 掃描失敗 (rc={rc1})，繼續用空糾正表")

        corr_count = 0
        if Path(corrections_json).exists():
            try:
                corr_data = json.loads(Path(corrections_json).read_text(encoding="utf-8"))
                corr_count = len(corr_data.get("corrections", []))
            except Exception:
                pass
        self.log.emit(f"  找到 {corr_count} 個疑似錯字模式")

        # Phase 2: chunk proofread
        chunks = [self._entries[i:i + 10] for i in range(0, len(self._entries), 10)]
        self.log.emit(f"✏️ 第二階段：分 {len(chunks)} 批校對（每批最多10筆）...")
        all_issues: list = []

        for k, chunk in enumerate(chunks, start=1):
            if self._cancelled:
                break
            self.log.emit(f"  批次 {k}/{len(chunks)}...")
            chunk_txt = _write_temp_txt_for_proofread(chunk, self._field)
            chunk_json = tempfile.mktemp(suffix=".chunk.json")
            cmd2 = [
                "claude", "--allowedTools", "Read,Write,Bash",
                "--output-format", "stream-json", "--verbose",
                "-p", f'/proofread-subtitle "{chunk_txt}" "{corrections_json}" "{chunk_json}"',
            ]
            rc2 = self._run_claude(cmd2)
            Path(chunk_txt).unlink(missing_ok=True)
            if rc2 == 0 and Path(chunk_json).exists():
                try:
                    data = json.loads(Path(chunk_json).read_text(encoding="utf-8"))
                    all_issues.extend(data.get("issues", []))
                except Exception:
                    pass
                Path(chunk_json).unlink(missing_ok=True)

        Path(corrections_json).unlink(missing_ok=True)

        merged_json = tempfile.mktemp(suffix=".merged.json")
        Path(merged_json).write_text(
            json.dumps({"issues": all_issues}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        self.finished.emit(0, merged_json)

    def _run_claude(self, cmd: list) -> int:
        proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", cwd=str(_APP_DIR),
        )
        for raw_line in proc.stdout:
            if self._cancelled:
                proc.terminate()
                break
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
                                self.log.emit(text[:120])
                        elif block.get("type") == "tool_use":
                            self.log.emit(f"[{block.get('name', '?')}]")
                elif etype == "result" and event.get("subtype") == "error":
                    self.log.emit(f"[錯誤] {event.get('error', '')}")
            except json.JSONDecodeError:
                pass
        proc.wait()
        return proc.returncode


# ── TranscribeDialog ──────────────────────────────────────────────────────────

class TranscribeDialog(QDialog):
    """Configure and run speech recognition; emits transcribe_done(entries, language)."""
    transcribe_done = Signal(list, str)

    def __init__(self, video_path: str, src_lang: str = "ja",
                 whisper_model: str = "large-v3", parent=None):
        super().__init__(parent)
        self.setWindowTitle("語音辨識")
        self.setMinimumWidth(520)
        self._video_path = video_path
        self._worker = None
        layout = QVBoxLayout(self)
        _BOX_SS = "QFrame { border: 1px solid #ccc; border-radius: 4px; }"

        # ── Language ──
        lang_box = QFrame(); lang_box.setStyleSheet(_BOX_SS)
        lang_layout = QHBoxLayout(lang_box)
        lang_layout.addWidget(QLabel("語言："))
        self._lang_grp = QButtonGroup(self)
        _LANGS = [("ja", "日語"), ("zh", "中文"), ("en", "英語")]
        for i, (code, label) in enumerate(_LANGS):
            rb = QRadioButton(label)
            self._lang_grp.addButton(rb, i)
            lang_layout.addWidget(rb)
            if code == src_lang:
                rb.setChecked(True)
        lang_layout.addStretch()
        layout.addWidget(lang_box)

        # ── Quality ──
        quality_box = QFrame(); quality_box.setStyleSheet(_BOX_SS)
        quality_layout = QHBoxLayout(quality_box)
        quality_layout.addWidget(QLabel("品質："))
        self._quality_grp = QButtonGroup(self)
        rb_hi = QRadioButton("高（large-v3，準確但較慢）")
        rb_lo = QRadioButton("低（medium，較快）")
        self._quality_grp.addButton(rb_hi, 0)
        self._quality_grp.addButton(rb_lo, 1)
        (rb_hi if whisper_model == "large-v3" else rb_lo).setChecked(True)
        quality_layout.addWidget(rb_hi)
        quality_layout.addWidget(rb_lo)
        quality_layout.addStretch()
        layout.addWidget(quality_box)

        # ── Hotwords ──
        hw_box = QFrame(); hw_box.setStyleSheet(_BOX_SS)
        hw_form = QFormLayout(hw_box)
        hw_form.setContentsMargins(8, 6, 8, 6)
        self._hotwords_edit = QLineEdit()
        self._hotwords_edit.setPlaceholderText("以空格分隔，例：田中 鈴木 東京大學（提升特定詞彙辨識率）")
        hw_form.addRow("關鍵詞提示：", self._hotwords_edit)
        layout.addWidget(hw_box)

        # ── Log ──
        self._log_area = QTextEdit()
        self._log_area.setReadOnly(True)
        self._log_area.setFixedHeight(180)
        self._log_area.setFont(QFont("Consolas", 10))
        self._log_area.setStyleSheet("background: #1e1e1e; color: #d4d4d4;")
        layout.addWidget(self._log_area)

        # ── Buttons ──
        btn_row = QHBoxLayout()
        self._start_btn = QPushButton("▶ 開始語音辨識")
        self._start_btn.setDefault(True)
        self._start_btn.clicked.connect(self._on_start)
        btn_row.addWidget(self._start_btn)
        btn_row.addStretch()
        self._close_btn = QPushButton("關閉")
        self._close_btn.clicked.connect(self.reject)
        btn_row.addWidget(self._close_btn)
        layout.addLayout(btn_row)

    def _append_log(self, text: str):
        self._log_area.append(text)
        self._log_area.verticalScrollBar().setValue(
            self._log_area.verticalScrollBar().maximum()
        )

    def _on_start(self):
        self._start_btn.setEnabled(False)
        self._log_area.clear()
        self._append_log(f"▶ 開始辨識：{Path(self._video_path).name}")
        worker = TranscribeWorker(
            self._video_path,
            language=self.language,
            model=self.whisper_model,
            hotwords=self.hotwords,
        )
        worker.finished.connect(self._on_done)
        worker.log.connect(self._append_log)
        worker.error.connect(lambda e: (
            self._append_log(f"[錯誤] {e}"),
            self._start_btn.setEnabled(True),
        ))
        self._worker = worker
        worker.start()

    def _on_done(self, entries: list):
        self._append_log(f"✅ 完成，共 {len(entries)} 筆字幕")
        self._start_btn.setEnabled(True)
        self._close_btn.setText("完成並關閉")
        self.transcribe_done.emit(entries, self.language)

    @property
    def language(self) -> str:
        return ["ja", "zh", "en"][self._lang_grp.checkedId()]

    @property
    def whisper_model(self) -> str:
        return "large-v3" if self._quality_grp.checkedId() == 0 else "medium"

    @property
    def hotwords(self) -> str:
        return self._hotwords_edit.text().strip()


# ── RowWidget ─────────────────────────────────────────────────────────────────

class RowWidget(QFrame):
    """
    Layout:
      [#] [time] [orig (top) / trans (bottom)] [proofread (top) / AI notes (bottom)] [☑]
    """

    def __init__(self, entry: dict, parent=None):
        super().__init__(parent)
        self._index = entry["index"]
        self.setFrameShape(QFrame.NoFrame)
        self.setStyleSheet("RowWidget { border-bottom: 1px solid #e0e0e0; }")

        outer = QHBoxLayout(self)
        outer.setContentsMargins(6, 4, 6, 4)
        outer.setSpacing(8)

        # Index label
        lbl_idx = QLabel(str(entry["index"]))
        lbl_idx.setFixedWidth(30)
        lbl_idx.setAlignment(Qt.AlignCenter)
        lbl_idx.setStyleSheet("color: #999; font-size: 11px;")
        outer.addWidget(lbl_idx)

        # Timestamp label
        lbl_ts = QLabel(f"{entry['start'][:12]}\n─\n{entry['end'][:12]}")
        lbl_ts.setFixedWidth(108)
        lbl_ts.setAlignment(Qt.AlignCenter)
        lbl_ts.setStyleSheet("color: #555; font-size: 10px; font-family: Consolas, monospace;")
        outer.addWidget(lbl_ts)

        # Left column: original (top) + translation (bottom)
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.setSpacing(3)

        self._orig = QTextEdit()
        self._orig.setReadOnly(True)
        self._orig.setPlainText(entry["original"])
        self._orig.setFixedHeight(54)
        self._orig.setStyleSheet(
            "font-size: 13px; background: #fafafa; border: 1px solid #e0e0e0;"
        )
        lv.addWidget(self._orig)

        self._trans = QTextEdit()
        self._trans.setPlainText(entry.get("translation", ""))
        self._trans.setFixedHeight(54)
        self._trans.setStyleSheet(
            "font-size: 13px; background: #ffffff; border: 1px solid #b8d4f8;"
        )
        lv.addWidget(self._trans)

        outer.addWidget(left, 4)

        # Right column: proofread (top, editable) + AI notes (bottom, read-only)
        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(3)

        self._proofread = QTextEdit()
        self._proofread.setPlainText(entry.get("proofread", ""))
        self._proofread.setFixedHeight(54)
        self._refresh_proofread_style()
        rv.addWidget(self._proofread)

        self._ai = QTextEdit()
        self._ai.setReadOnly(True)
        self._ai.setFixedHeight(54)
        ai_notes = _format_ai_notes(entry.get("ai_suggestions", []))
        self._ai.setPlainText(ai_notes)
        self._refresh_ai_style(bool(ai_notes))
        rv.addWidget(self._ai)

        outer.addWidget(right, 3)

        # Include checkbox
        self._include = QCheckBox()
        self._include.setChecked(entry.get("include", True))
        self._include.setFixedWidth(24)
        self._include.setToolTip("匯出時包含此字幕")
        outer.addWidget(self._include)

    def _refresh_proofread_style(self):
        has = bool(self._proofread.toPlainText().strip())
        self._proofread.setStyleSheet(
            "font-size: 12px; background: #fff8e1; border: 1px solid #ffe082;"
            if has else
            "font-size: 12px; background: #f9f9f9; border: 1px solid #e8e8e8; color: #bbb;"
        )

    def _refresh_ai_style(self, has: bool):
        self._ai.setStyleSheet(
            "font-size: 11px; background: #f0f4ff; border: 1px solid #c5d5f8; color: #333;"
            if has else
            "font-size: 11px; background: #f9f9f9; border: 1px solid #e8e8e8; color: #bbb;"
        )

    def append_proofread(self, corrected: str, notes: str):
        existing = self._proofread.toPlainText().strip()
        self._proofread.setPlainText((existing + "\n---\n" + corrected) if existing else corrected)
        self._refresh_proofread_style()

        existing_ai = self._ai.toPlainText().strip()
        self._ai.setPlainText((existing_ai + "\n---\n" + notes) if existing_ai else notes)
        self._refresh_ai_style(True)

    def set_translation(self, text: str):
        self._trans.setPlainText(text)

    def get_entry(self) -> dict:
        return {
            "index": self._index,
            "original": self._orig.toPlainText(),
            "translation": self._trans.toPlainText(),
            "proofread": self._proofread.toPlainText(),
            "include": self._include.isChecked(),
        }

    def export_text(self) -> str | None:
        """Priority: proofread > translation > original. Returns None if excluded."""
        if not self._include.isChecked():
            return None
        for text in [
            self._proofread.toPlainText().strip(),
            self._trans.toPlainText().strip(),
            self._orig.toPlainText().strip(),
        ]:
            if text:
                return text
        return None


# ── New project dialog ────────────────────────────────────────────────────────

class NewProjectDialog(QDialog):
    """Choose source for a new project: YouTube / local video / SRT file."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("建立新專案")
        self.setMinimumWidth(520)
        layout = QVBoxLayout(self)

        # Source type radio buttons
        type_row = QHBoxLayout()
        self._type_grp = QButtonGroup(self)
        for i, label in enumerate(["YouTube 下載", "本地影片", "字幕檔"]):
            rb = QRadioButton(label)
            self._type_grp.addButton(rb, i)
            type_row.addWidget(rb)
        type_row.addStretch()
        self._type_grp.button(0).setChecked(True)
        self._type_grp.idToggled.connect(self._on_type_change)
        layout.addLayout(type_row)

        # YouTube URL
        self._yt_widget = QWidget()
        yt_form = QFormLayout(self._yt_widget)
        yt_form.setContentsMargins(0, 4, 0, 0)
        self._url_edit = QLineEdit()
        self._url_edit.setPlaceholderText("https://www.youtube.com/watch?v=...")
        yt_form.addRow("URL：", self._url_edit)
        layout.addWidget(self._yt_widget)

        # Local video
        self._video_widget = QWidget()
        video_form = QFormLayout(self._video_widget)
        video_form.setContentsMargins(0, 4, 0, 0)
        vpath_row = QHBoxLayout()
        self._video_path_edit = QLineEdit()
        self._video_path_edit.setReadOnly(True)
        self._video_path_edit.setPlaceholderText("選擇影片檔案…")
        video_browse = QPushButton("瀏覽")
        video_browse.clicked.connect(self._browse_video)
        vpath_row.addWidget(self._video_path_edit, 1)
        vpath_row.addWidget(video_browse)
        video_form.addRow("影片：", vpath_row)
        layout.addWidget(self._video_widget)
        self._video_widget.hide()

        # SRT file
        self._srt_widget = QWidget()
        srt_form = QFormLayout(self._srt_widget)
        srt_form.setContentsMargins(0, 4, 0, 0)
        spath_row = QHBoxLayout()
        self._srt_path_edit = QLineEdit()
        self._srt_path_edit.setReadOnly(True)
        self._srt_path_edit.setPlaceholderText("選擇 SRT 字幕檔…")
        srt_browse = QPushButton("瀏覽")
        srt_browse.clicked.connect(self._browse_srt)
        spath_row.addWidget(self._srt_path_edit, 1)
        spath_row.addWidget(srt_browse)
        srt_form.addRow("字幕檔：", spath_row)
        layout.addWidget(self._srt_widget)
        self._srt_widget.hide()

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def _on_type_change(self, id: int, checked: bool):
        if not checked:
            return
        self._yt_widget.setVisible(id == 0)
        self._video_widget.setVisible(id == 1)
        self._srt_widget.setVisible(id == 2)
        self.adjustSize()

    def _browse_video(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "選擇影片", "",
            "影片/音訊 (*.mp4 *.mkv *.avi *.mov *.mp3 *.wav *.m4a)",
        )
        if path:
            self._video_path_edit.setText(path)

    def _browse_srt(self):
        path, _ = QFileDialog.getOpenFileName(self, "選擇字幕檔", "", "SRT 字幕 (*.srt)")
        if path:
            self._srt_path_edit.setText(path)

    @property
    def mode(self) -> str:
        return ["youtube", "video", "srt"][self._type_grp.checkedId()]

    @property
    def url(self) -> str:
        return self._url_edit.text().strip()

    @property
    def video_path(self) -> str:
        return self._video_path_edit.text()

    @property
    def srt_path(self) -> str:
        return self._srt_path_edit.text()


# ── Prompt editor dialog ─────────────────────────────────────────────────────

class PromptEditorDialog(QDialog):
    """View and edit a prompt in memory; optionally reset to default."""

    def __init__(self, title: str, current_text: str, default_text: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(720, 560)
        self._default_text = default_text

        layout = QVBoxLayout(self)

        self._editor = QTextEdit()
        self._editor.setFont(QFont("Consolas", 11))
        self._editor.setPlainText(current_text)
        layout.addWidget(self._editor)

        lbl = QLabel("（客製指示，附加於內建規則之後；留空則使用預設規則；儲存於專案中，不影響其他專案）")
        lbl.setStyleSheet("color: #888; font-size: 10px;")
        layout.addWidget(lbl)

        btn_row = QHBoxLayout()
        reset_btn = QPushButton("恢復預設")
        reset_btn.clicked.connect(self._reset_to_default)
        btn_row.addWidget(reset_btn)
        btn_row.addStretch()
        btns = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        btns.button(QDialogButtonBox.Save).setText("儲存")
        btns.button(QDialogButtonBox.Cancel).setText("取消")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        btn_row.addWidget(btns)
        layout.addLayout(btn_row)

    def get_text(self) -> str:
        return self._editor.toPlainText()

    def _reset_to_default(self):
        self._editor.setPlainText(self._default_text)


# ── Batch processing helpers ──────────────────────────────────────────────────

import re as _re

def _safe_stem(name: str) -> str:
    return _re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip()[:80] or "untitled"


def _unique_proj_dir(name: str) -> Path:
    base = _APP_DIR / "results" / _safe_stem(name)
    if not base.exists():
        base.mkdir(parents=True, exist_ok=True)
        return base
    ts = datetime.now().strftime("%H%M%S")
    p = _APP_DIR / "results" / f"{_safe_stem(name)}_{ts}"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _scan_local_folder(folder: str) -> list[dict]:
    """Scan folder; if SRT and video share a stem, process SRT only."""
    VIDEO_EXT = {".mp4", ".mkv", ".avi", ".mov", ".mp3", ".wav", ".m4a"}
    p = Path(folder)
    srt_stems = {f.stem: f for f in p.iterdir() if f.suffix.lower() == ".srt"}
    items = [{"type": "srt", "path": str(f), "name": stem}
             for stem, f in sorted(srt_stems.items())]
    for f in sorted(p.iterdir()):
        if f.suffix.lower() in VIDEO_EXT and f.stem not in srt_stems:
            items.append({"type": "video", "path": str(f), "name": f.stem})
    return items


def _write_skill_files(prompts: dict) -> None:
    """Merge project prompts into skill files (needed before claude -p)."""
    for key, name in _SKILL_FILES.items():
        scaffold = (_APP_DIR / ".claude" / "commands" / f"{name}.scaffold.md")
        skill = (_APP_DIR / ".claude" / "commands" / f"{name}.md")
        if scaffold.exists():
            skill.write_text(
                scaffold.read_text(encoding="utf-8").replace(
                    "{{USER_PROMPT}}", prompts.get(key, _DEFAULT_PROMPTS.get(key, ""))
                ),
                encoding="utf-8",
            )


def _export_entries_srt(entries: list[dict]) -> str:
    """Export entries to SRT string using proofread > translation > original."""
    subs = []
    for e in entries:
        text = (e.get("proofread") or e.get("translation") or e.get("original") or "").strip()
        subs.append(srtlib.Subtitle(
            index=len(subs) + 1,
            start=srtlib.srt_timestamp_to_timedelta(e["start"]),
            end=srtlib.srt_timestamp_to_timedelta(e["end"]),
            content=text,
        ))
    return srtlib.compose(subs)


# ── Batch worker ──────────────────────────────────────────────────────────────

class BatchWorker(QThread):
    progress   = Signal(int, int)   # current, total
    item_log   = Signal(str)        # log line
    item_start = Signal(str)        # item name
    item_done  = Signal(str, bool)  # name, success
    all_done   = Signal(list)       # list of completed srt paths

    def __init__(self, items: list[dict], src_lang: str, out_lang: str,
                 do_translate: bool, do_proofread: bool,
                 copy_dest: str, prompts: dict, audio_only: bool = False,
                 whisper_model: str = "large-v3", hotwords: str = ""):
        super().__init__()
        self._items          = items
        self._src_lang       = src_lang
        self._out_lang       = out_lang
        self._do_translate   = do_translate
        self._do_proofread   = do_proofread
        self._copy_dest      = copy_dest
        self._prompts        = prompts
        self._audio_only     = audio_only
        self._whisper_model  = whisper_model
        self._hotwords       = hotwords
        self._cancelled      = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        _write_skill_files(self._prompts)
        completed_srts: list[str] = []
        total = len(self._items)

        for i, item in enumerate(self._items):
            if self._cancelled:
                break
            self.progress.emit(i, total)
            self.item_start.emit(item["name"])
            try:
                srt_path = self._process_item(item)
                if srt_path:
                    completed_srts.append(srt_path)
                    self.item_done.emit(item["name"], True)
                else:
                    self.item_done.emit(item["name"], False)
            except Exception as e:
                self.item_log.emit(f"[錯誤] {item['name']}: {e}")
                self.item_done.emit(item["name"], False)

        self.progress.emit(total, total)

        # Optional: copy all SRTs to destination folder
        if self._copy_dest and not self._cancelled:
            dest = Path(self._copy_dest)
            dest.mkdir(parents=True, exist_ok=True)
            for srt in completed_srts:
                try:
                    shutil.copy2(srt, dest / Path(srt).name)
                    self.item_log.emit(f"📋 複製：{Path(srt).name} → {dest}")
                except Exception as e:
                    self.item_log.emit(f"[警告] 複製失敗：{e}")

        self.all_done.emit(completed_srts)

    def _process_item(self, item: dict) -> str | None:
        itype = item["type"]
        name  = item["name"]

        # ── Step 1-2: Download / detect file ─────────────────────────────────
        if itype == "youtube":
            self.item_log.emit(f"▶ 下載：{item['path']}")
            proj_dir = _unique_proj_dir("_yt_tmp")
            from subtitle.core.downloader import download as _dl
            video_path = _dl(url=item["path"], output_dir=str(proj_dir), audio_only=self._audio_only)
            name = Path(video_path).stem
            # Rename project dir to video title
            new_dir = _unique_proj_dir(name)
            if new_dir != proj_dir:
                try:
                    proj_dir.rename(new_dir)
                    proj_dir = new_dir
                    video_path = str(proj_dir / Path(video_path).name)
                except Exception:
                    pass
            entries = self._transcribe(video_path)

        elif itype == "video":
            proj_dir = _unique_proj_dir(name)
            entries = self._transcribe(item["path"])

        else:  # srt
            proj_dir = _unique_proj_dir(name)
            dest_srt = proj_dir / Path(item["path"]).name
            shutil.copy2(item["path"], dest_srt)
            entries = _parse_srt_file(str(dest_srt))
            self.item_log.emit(f"📄 載入字幕：{len(entries)} 筆")

        if self._cancelled or not entries:
            return None

        # ── Step 3: Translate ─────────────────────────────────────────────────
        if self._do_translate and self._src_lang != self._out_lang:
            self.item_log.emit("🌐 翻譯中...")
            entries = self._translate(entries, proj_dir)

        if self._cancelled:
            return None

        # ── Step 4: Proofread ─────────────────────────────────────────────────
        if self._do_proofread:
            self.item_log.emit("✏️ 校對中...")
            entries = self._proofread(entries, proj_dir)

        if self._cancelled:
            return None

        # ── Step 5: Export SRT ────────────────────────────────────────────────
        srt_name = _safe_stem(name) + ".srt"
        srt_path = proj_dir / srt_name
        srt_path.write_text(_export_entries_srt(entries), encoding="utf-8")
        self.item_log.emit(f"💾 輸出：{srt_path}")

        # Save project JSON
        proj_data = {
            "version": "1.0", "source": item["path"],
            "saved_at": datetime.now().isoformat(),
            "src_lang": self._src_lang, "out_lang": self._out_lang,
            "prompts": self._prompts, "entries": entries,
        }
        (proj_dir / "project.sproj").write_text(
            json.dumps(proj_data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return str(srt_path)

    def _transcribe(self, audio_path: str) -> list[dict]:
        self.item_log.emit(f"🎙 語音辨識：{Path(audio_path).name}（{self._whisper_model}）")
        return _run_transcribe(audio_path, self._src_lang, self._whisper_model, self.item_log.emit, self._hotwords)

    def _run_claude(self, cmd: list[str]) -> int:
        proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", cwd=str(_APP_DIR),
        )
        for raw in proc.stdout:
            if self._cancelled:
                proc.terminate()
                break
            raw = raw.rstrip()
            if not raw:
                continue
            try:
                ev = json.loads(raw)
                if ev.get("type") == "assistant":
                    for blk in ev.get("message", {}).get("content", []):
                        if blk.get("type") == "text" and blk["text"].strip():
                            self.item_log.emit(f"  {blk['text'].strip()[:120]}")
                        elif blk.get("type") == "tool_use":
                            self.item_log.emit(f"  [{blk.get('name', '?')}]")
                elif ev.get("type") == "result" and ev.get("subtype") == "error":
                    self.item_log.emit(f"[錯誤] {ev.get('error', '')}")
            except json.JSONDecodeError:
                pass
        proc.wait()
        return proc.returncode

    def _translate(self, entries: list[dict], proj_dir: Path) -> list[dict]:
        tmp_in  = _write_temp_srt(entries, field="original")
        tmp_out = tempfile.mktemp(suffix=".srt")
        cmd = ["claude", "--allowedTools", "Read,Write",
               "--output-format", "stream-json", "--verbose",
               "-p", f'/translate-subtitle "{tmp_in}" "{tmp_out}"']
        rc = self._run_claude(cmd)
        Path(tmp_in).unlink(missing_ok=True)
        if rc != 0 or not Path(tmp_out).exists():
            self.item_log.emit(f"[警告] 翻譯失敗 (rc={rc})")
            return entries
        text = Path(tmp_out).read_text(encoding="utf-8-sig")
        translated = {sub.index: sub.content for sub in srtlib.parse(text)}
        Path(tmp_out).unlink(missing_ok=True)
        idx_map = {e["index"]: e for e in entries}
        for idx, content in translated.items():
            if idx in idx_map:
                idx_map[idx]["translation"] = content
        self.item_log.emit(f"  翻譯完成 {len(translated)} 筆")
        return entries

    def _proofread(self, entries: list[dict], proj_dir: Path) -> list[dict]:
        has_trans = any(e.get("translation", "").strip() for e in entries)
        field = "translation" if has_trans else "original"

        # Phase 1: scan full text → correction table
        full_txt = _write_temp_txt_for_proofread(entries, field=field)
        corrections_json = tempfile.mktemp(suffix=".corrections.json")
        self.item_log.emit("  🔍 第一階段：掃描全文建立糾正表...")
        cmd1 = ["claude", "--allowedTools", "Read,Write,Bash",
                "--output-format", "stream-json", "--verbose",
                "-p", f'/proofread-subtitle-scan "{full_txt}" "{corrections_json}"']
        rc1 = self._run_claude(cmd1)
        Path(full_txt).unlink(missing_ok=True)
        if rc1 != 0:
            self.item_log.emit(f"[警告] 掃描失敗 (rc={rc1})，繼續用空糾正表")

        # Phase 2: chunk proofread (10 entries per session)
        chunks = [entries[i:i + 10] for i in range(0, len(entries), 10)]
        self.item_log.emit(f"  ✏️ 第二階段：{len(chunks)} 批校對（每批10筆）...")
        all_issues: list = []

        for k, chunk in enumerate(chunks, start=1):
            if self._cancelled:
                break
            self.item_log.emit(f"    批次 {k}/{len(chunks)}...")
            chunk_txt = _write_temp_txt_for_proofread(chunk, field=field)
            chunk_json = tempfile.mktemp(suffix=".chunk.json")
            cmd2 = ["claude", "--allowedTools", "Read,Write,Bash",
                    "--output-format", "stream-json", "--verbose",
                    "-p", f'/proofread-subtitle "{chunk_txt}" "{corrections_json}" "{chunk_json}"']
            rc2 = self._run_claude(cmd2)
            Path(chunk_txt).unlink(missing_ok=True)
            if rc2 == 0 and Path(chunk_json).exists():
                try:
                    data = json.loads(Path(chunk_json).read_text(encoding="utf-8"))
                    all_issues.extend(data.get("issues", []))
                except Exception:
                    pass
                Path(chunk_json).unlink(missing_ok=True)

        Path(corrections_json).unlink(missing_ok=True)

        by_idx: dict[int, list] = {}
        for issue in all_issues:
            idx = issue.get("index")
            if idx is not None:
                by_idx.setdefault(idx, []).append(issue)
        idx_map = {e["index"]: e for e in entries}
        for idx, issues in by_idx.items():
            corrected = _format_proofread_issues(issues)
            if corrected and idx in idx_map:
                idx_map[idx]["proofread"] = corrected
            if idx in idx_map:
                idx_map[idx]["ai_suggestions"] = (
                    idx_map[idx].get("ai_suggestions", []) + issues
                )
        self.item_log.emit(f"  校對完成，{sum(len(v) for v in by_idx.values())} 個問題")
        return entries


# ── Channel list worker & dialog ─────────────────────────────────────────────

class ChannelListWorker(QThread):
    url_found = Signal(str, str)   # url, title
    finished  = Signal(int)        # total count
    error     = Signal(str)

    def __init__(self, channel_url: str):
        super().__init__()
        self._url = channel_url

    def run(self):
        try:
            import yt_dlp
            opts = {
                "extract_flat": "in_playlist",
                "quiet": True,
                "no_warnings": True,
            }
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(self._url, download=False)
            entries = info.get("entries") or []
            for entry in entries:
                vid_id = entry.get("id") or ""
                title  = entry.get("title") or vid_id
                if vid_id:
                    self.url_found.emit(f"https://www.youtube.com/watch?v={vid_id}", title)
            self.finished.emit(len(entries))
        except Exception as e:
            self.error.emit(str(e))


class ChannelListDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("頻道影片列表")
        self.resize(640, 520)
        layout = QVBoxLayout(self)

        # URL input row
        url_row = QHBoxLayout()
        self._url_edit = QLineEdit()
        self._url_edit.setPlaceholderText("YouTube 頻道網址（頻道、播放清單皆可）…")
        self._fetch_btn = QPushButton("列出影片")
        self._fetch_btn.clicked.connect(self._fetch)
        url_row.addWidget(self._url_edit, 1)
        url_row.addWidget(self._fetch_btn)
        layout.addLayout(url_row)

        self._status = QLabel("輸入頻道網址後按「列出影片」")
        self._status.setStyleSheet("color: #666; font-size: 11px;")
        layout.addWidget(self._status)

        self._result = QTextEdit()
        self._result.setReadOnly(True)
        self._result.setFont(QFont("Consolas", 10))
        self._result.setPlaceholderText("影片 URL 將顯示於此…")
        layout.addWidget(self._result, 1)

        btn_row = QHBoxLayout()
        copy_btn = QPushButton("複製全部 URL")
        copy_btn.clicked.connect(self._copy_all)
        btn_row.addWidget(copy_btn)
        btn_row.addStretch()
        close_btn = QPushButton("關閉")
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

        self._worker: ChannelListWorker | None = None
        self._count = 0

    def _fetch(self):
        url = self._url_edit.text().strip()
        if not url:
            return
        self._result.clear()
        self._count = 0
        self._fetch_btn.setEnabled(False)
        self._status.setText("擷取中…")

        self._worker = ChannelListWorker(url)
        self._worker.url_found.connect(self._on_url)
        self._worker.finished.connect(self._on_done)
        self._worker.error.connect(self._on_error)
        self._worker.start()

    def _on_url(self, url: str, title: str):
        self._count += 1
        self._result.append(url)
        self._status.setText(f"已找到 {self._count} 部影片…")

    def _on_done(self, total: int):
        self._fetch_btn.setEnabled(True)
        self._status.setText(f"完成，共 {total} 部影片")

    def _on_error(self, msg: str):
        self._fetch_btn.setEnabled(True)
        self._status.setText(f"錯誤：{msg}")

    def _copy_all(self):
        text = self._result.toPlainText().strip()
        if text:
            QApplication.clipboard().setText(text)
            self._status.setText(f"已複製 {text.count(chr(10)) + 1} 個 URL")


# ── Batch process dialog ──────────────────────────────────────────────────────

class BatchProcessDialog(QDialog):
    def __init__(self, src_lang: str = "ja", out_lang: str = "zh", parent=None):
        super().__init__(parent)
        self.setWindowTitle("批次處理")
        self.setMinimumWidth(580)
        layout = QVBoxLayout(self)
        _BOX_SS = "QFrame { border: 1px solid #ccc; border-radius: 4px; }"
        _LANGS  = [("zh", "中文"), ("ja", "日語"), ("en", "英語")]

        self._prompts = dict(_DEFAULT_PROMPTS)

        # ── Input source ──────────────────────────────────────────────────────
        src_box = QFrame(); src_box.setStyleSheet(_BOX_SS)
        src_vbox = QVBoxLayout(src_box)

        src_type_row = QHBoxLayout()
        self._src_type_grp = QButtonGroup(self)
        for i, lbl in enumerate(["YouTube 影片列表", "本地資料夾"]):
            rb = QRadioButton(lbl)
            self._src_type_grp.addButton(rb, i)
            src_type_row.addWidget(rb)
        self._src_type_grp.button(0).setChecked(True)
        src_type_row.addStretch()
        src_vbox.addLayout(src_type_row)

        self._yt_edit = QTextEdit()
        self._yt_edit.setPlaceholderText("每行一個 YouTube URL…")
        self._yt_edit.setFixedHeight(90)
        src_vbox.addWidget(self._yt_edit)

        folder_row = QHBoxLayout()
        self._folder_edit = QLineEdit(); self._folder_edit.setReadOnly(True)
        self._folder_edit.setPlaceholderText("選擇包含影片/字幕的資料夾…")
        folder_btn = QPushButton("瀏覽"); folder_btn.clicked.connect(self._browse_folder)
        folder_row.addWidget(self._folder_edit, 1); folder_row.addWidget(folder_btn)
        self._folder_widget = QWidget(); self._folder_widget.setLayout(folder_row)
        self._folder_widget.hide()
        src_vbox.addWidget(self._folder_widget)

        self._src_type_grp.idToggled.connect(self._on_src_type)
        layout.addWidget(src_box)

        # ── Download mode (YouTube only) ──────────────────────────────────────
        dl_box = QFrame(); dl_box.setStyleSheet(_BOX_SS)
        dl_layout = QHBoxLayout(dl_box)
        dl_layout.addWidget(QLabel("下載模式："))
        self._dl_grp = QButtonGroup(self)
        rb_vid = QRadioButton("下載影片"); rb_aud = QRadioButton("只下載聲音")
        self._dl_grp.addButton(rb_vid, 0); self._dl_grp.addButton(rb_aud, 1)
        rb_vid.setChecked(True)
        dl_layout.addWidget(rb_vid); dl_layout.addWidget(rb_aud); dl_layout.addStretch()
        layout.addWidget(dl_box)

        # ── Whisper quality ───────────────────────────────────────────────────
        wq_box = QFrame(); wq_box.setStyleSheet(_BOX_SS)
        wq_layout = QHBoxLayout(wq_box)
        wq_layout.addWidget(QLabel("語音辨識品質："))
        self._whisper_grp = QButtonGroup(self)
        rb_hi = QRadioButton("高（large-v3，較慢）")
        rb_lo = QRadioButton("低（medium，較快）")
        self._whisper_grp.addButton(rb_hi, 0)
        self._whisper_grp.addButton(rb_lo, 1)
        rb_hi.setChecked(True)
        wq_layout.addWidget(rb_hi); wq_layout.addWidget(rb_lo); wq_layout.addStretch()
        layout.addWidget(wq_box)

        # ── Hotwords ──────────────────────────────────────────────────────────
        hw_box = QFrame(); hw_box.setStyleSheet(_BOX_SS)
        hw_form = QFormLayout(hw_box)
        hw_form.setContentsMargins(8, 6, 8, 6)
        self._hotwords_edit = QLineEdit()
        self._hotwords_edit.setPlaceholderText("以空格分隔，例：田中 鈴木 東京大學")
        hw_form.addRow("關鍵詞提示：", self._hotwords_edit)
        layout.addWidget(hw_box)

        # ── Language ──────────────────────────────────────────────────────────
        lang_box = QFrame(); lang_box.setStyleSheet(_BOX_SS)
        lang_vbox = QVBoxLayout(lang_box)

        src_lang_row = QHBoxLayout()
        src_lang_row.addWidget(QLabel("原始文字語言："))
        self._src_lang_grp = QButtonGroup(self)
        for i, (code, lbl) in enumerate(_LANGS):
            rb = QRadioButton(lbl); self._src_lang_grp.addButton(rb, i)
            src_lang_row.addWidget(rb)
            if code == src_lang: rb.setChecked(True)
        src_lang_row.addStretch(); lang_vbox.addLayout(src_lang_row)

        out_lang_row = QHBoxLayout()
        out_lang_row.addWidget(QLabel("輸出語言：        "))
        self._out_lang_grp = QButtonGroup(self)
        for i, (code, lbl) in enumerate(_LANGS):
            rb = QRadioButton(lbl); self._out_lang_grp.addButton(rb, i)
            out_lang_row.addWidget(rb)
            if code == out_lang: rb.setChecked(True)
        out_lang_row.addStretch(); lang_vbox.addLayout(out_lang_row)

        self._src_lang_grp.idClicked.connect(lambda _: self._update_translate_state())
        self._out_lang_grp.idClicked.connect(lambda _: self._update_translate_state())
        layout.addWidget(lang_box)

        # ── Steps ─────────────────────────────────────────────────────────────
        steps_box = QFrame(); steps_box.setStyleSheet(_BOX_SS)
        steps_vbox = QVBoxLayout(steps_box)

        def req(text):
            lbl = QLabel(f"☑ {text}（必要）"); lbl.setStyleSheet("color: #666;"); return lbl

        steps_vbox.addWidget(req("建立專案資料夾"))
        steps_vbox.addWidget(req("下載 / 讀取本地檔案"))
        steps_vbox.addWidget(req("語音辨識（SRT 輸入則略過）"))

        translate_row = QHBoxLayout()
        self._cb_translate = QCheckBox("翻譯")
        translate_prompt_btn = QPushButton("📝 Prompt")
        translate_prompt_btn.setFixedHeight(22)
        translate_prompt_btn.clicked.connect(lambda: self._edit_prompt("translate"))
        translate_row.addWidget(self._cb_translate)
        translate_row.addWidget(translate_prompt_btn)
        translate_row.addStretch()
        steps_vbox.addLayout(translate_row)

        proofread_row = QHBoxLayout()
        self._cb_proofread = QCheckBox("校對")
        proofread_prompt_btn = QPushButton("📝 Prompt")
        proofread_prompt_btn.setFixedHeight(22)
        proofread_prompt_btn.clicked.connect(lambda: self._edit_prompt("proofread"))
        proofread_row.addWidget(self._cb_proofread)
        proofread_row.addWidget(proofread_prompt_btn)
        proofread_row.addStretch()
        steps_vbox.addLayout(proofread_row)

        steps_vbox.addWidget(req("輸出 SRT（檔名與影片相同）"))

        copy_row = QHBoxLayout()
        self._cb_copy = QCheckBox("複製全部 SRT 到指定資料夾")
        self._copy_dest_edit = QLineEdit(); self._copy_dest_edit.setReadOnly(True)
        self._copy_dest_edit.setPlaceholderText("選擇目標資料夾…")
        self._copy_dest_edit.setEnabled(False)
        copy_dest_btn = QPushButton("瀏覽"); copy_dest_btn.clicked.connect(self._browse_copy_dest)
        self._cb_copy.toggled.connect(self._copy_dest_edit.setEnabled)
        self._cb_copy.toggled.connect(copy_dest_btn.setEnabled)
        copy_dest_btn.setEnabled(False)
        copy_row.addWidget(self._cb_copy)
        copy_row.addWidget(self._copy_dest_edit, 1); copy_row.addWidget(copy_dest_btn)
        steps_vbox.addLayout(copy_row)

        layout.addWidget(steps_box)
        self._update_translate_state()

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.button(QDialogButtonBox.Ok).setText("開始批次處理")
        btns.accepted.connect(self.accept); btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def _on_src_type(self, id: int, checked: bool):
        if not checked: return
        self._yt_edit.setVisible(id == 0)
        self._folder_widget.setVisible(id == 1)
        self.adjustSize()

    def _browse_folder(self):
        d = QFileDialog.getExistingDirectory(self, "選擇資料夾")
        if d: self._folder_edit.setText(d)

    def _browse_copy_dest(self):
        d = QFileDialog.getExistingDirectory(self, "選擇目標資料夾")
        if d: self._copy_dest_edit.setText(d)

    def _edit_prompt(self, key: str):
        titles = {"translate": "翻譯 Prompt（批次）", "proofread": "校對 Prompt（批次）"}
        dlg = PromptEditorDialog(
            titles[key],
            self._prompts.get(key, _DEFAULT_PROMPTS.get(key, "")),
            _DEFAULT_PROMPTS.get(key, ""),
            self,
        )
        if dlg.exec() == QDialog.Accepted:
            self._prompts[key] = dlg.get_text()

    def _update_translate_state(self):
        same = (self.src_lang == self.out_lang)
        self._cb_translate.setEnabled(not same)
        if same: self._cb_translate.setChecked(False)

    @property
    def mode(self) -> str:
        return "youtube" if self._src_type_grp.checkedId() == 0 else "local"

    @property
    def audio_only(self) -> bool:
        return self._dl_grp.checkedId() == 1

    @property
    def whisper_model(self) -> str:
        return "large-v3" if self._whisper_grp.checkedId() == 0 else "medium"

    @property
    def hotwords(self) -> str:
        return self._hotwords_edit.text().strip()

    @property
    def items(self) -> list[dict]:
        if self.mode == "youtube":
            return [{"type": "youtube", "path": u.strip(), "name": u.strip()}
                    for u in self._yt_edit.toPlainText().splitlines() if u.strip()]
        return _scan_local_folder(self._folder_edit.text())

    @property
    def src_lang(self) -> str:
        return ["zh", "ja", "en"][self._src_lang_grp.checkedId()]

    @property
    def out_lang(self) -> str:
        return ["zh", "ja", "en"][self._out_lang_grp.checkedId()]

    @property
    def do_translate(self) -> bool:
        return self._cb_translate.isChecked()

    @property
    def do_proofread(self) -> bool:
        return self._cb_proofread.isChecked()

    @property
    def copy_dest(self) -> str:
        return self._copy_dest_edit.text() if self._cb_copy.isChecked() else ""


# ── Batch progress dialog ─────────────────────────────────────────────────────

class BatchProgressDialog(QDialog):
    cancelled = Signal()

    def __init__(self, total: int, parent=None):
        super().__init__(parent)
        self.setWindowTitle("批次處理進度")
        self.setMinimumWidth(600)
        self.setMinimumHeight(400)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)
        layout = QVBoxLayout(self)

        self._progress = QProgressBar()
        self._progress.setRange(0, total)
        self._progress.setValue(0)
        layout.addWidget(self._progress)

        self._status = QLabel("準備中…")
        layout.addWidget(self._status)

        self._log = QTextEdit()
        self._log.setReadOnly(True)
        self._log.setFont(QFont("Consolas", 10))
        self._log.setStyleSheet("background:#1e1e1e; color:#d4d4d4;")
        layout.addWidget(self._log, 1)

        cancel_btn = QPushButton("取消")
        cancel_btn.clicked.connect(self._on_cancel)
        layout.addWidget(cancel_btn)

    def _on_cancel(self):
        self._status.setText("正在取消…")
        self.cancelled.emit()

    def set_progress(self, current: int, total: int):
        self._progress.setMaximum(total)
        self._progress.setValue(current)

    def set_item(self, name: str):
        self._status.setText(f"處理中：{name}")

    def append_log(self, text: str):
        self._log.append(text)
        self._log.verticalScrollBar().setValue(self._log.verticalScrollBar().maximum())

    def item_done(self, name: str, ok: bool):
        icon = "✅" if ok else "❌"
        self.append_log(f"{icon} {name}")

    def all_done(self, count: int):
        self._status.setText(f"完成！共處理 {count} 個項目")
        self._progress.setValue(self._progress.maximum())


# ── MainWindow ────────────────────────────────────────────────────────────────

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Subtitle Tool")
        self.resize(1280, 820)

        self._entries: list[dict] = []
        self._row_widgets: list[RowWidget] = []
        self._source_info: str = ""
        self._worker = None
        self._prompts: dict[str, str] = dict(_DEFAULT_PROMPTS)
        self._project_dir: Path | None = None
        self._video_path: str = ""
        self._src_lang: str = "ja"
        self._out_lang: str = "zh"
        self._whisper_model: str = "large-v3"

        self._build_toolbar()
        self._build_central()
        self.statusBar().showMessage("就緒")

    # ── Build UI ──────────────────────────────────────────────────────────────

    def _build_toolbar(self):
        _TS = "QToolBar { spacing: 4px; padding: 4px; }"

        tb = QToolBar("工具列")
        tb.setMovable(False)
        tb.setStyleSheet(_TS)
        self.addToolBar(tb)

        def act(toolbar, label, slot, tip=""):
            a = QAction(label, self)
            a.triggered.connect(slot)
            if tip:
                a.setToolTip(tip)
            toolbar.addAction(a)

        act(tb, "📁 建立新專案", self._on_new_project, "從 YouTube、本地影片或字幕檔建立新專案")
        act(tb, "📂 開啟專案", self._on_open_project, "開啟已儲存的 .sproj 專案")
        act(tb, "🎙 語音辨識", self._on_transcribe, "開啟語音辨識面板（選擇語言、品質、關鍵詞）")
        act(tb, "⚡ 批次處理", self._on_batch, "批次下載/轉錄/翻譯/校對多個影片")
        act(tb, "📋 頻道影片列表", self._on_channel_list, "輸入頻道網址，列出所有影片 URL")
        tb.addSeparator()
        act(tb, "🌐 翻譯", self._on_translate, "使用 Claude 翻譯字幕")
        act(tb, "📝 翻譯 Prompt", self._on_edit_translate_prompt, "檢視並編輯翻譯 skill prompt")
        tb.addSeparator()
        act(tb, "✏️ 校對", self._on_proofread, "校對字幕（有翻譯文字則校對翻譯，否則校對原始文字）")
        act(tb, "📝 校對 Prompt", self._on_edit_proofread_prompt, "檢視並編輯校對 skill prompt")
        tb.addSeparator()
        act(tb, "📦 儲存專案", self._on_save_project, "儲存 .sproj 專案（含原始字幕、翻譯、校對、AI建議）")
        act(tb, "💾 匯出字幕", self._on_export_srt, "匯出字幕（優先順序：校對 > 翻譯 > 原始，未勾選列略過）")

        # Second toolbar: language selectors
        self.addToolBarBreak()
        tb2 = QToolBar("語言設定")
        tb2.setMovable(False)
        tb2.setStyleSheet(_TS)
        self.addToolBar(tb2)

        lang_widget = QWidget()
        lang_layout = QHBoxLayout(lang_widget)
        lang_layout.setContentsMargins(4, 0, 4, 0)
        lang_layout.setSpacing(6)

        _LANGS = [("zh", "中文"), ("ja", "日語"), ("en", "英語")]

        lang_layout.addWidget(QLabel("原始文字語言："))
        self._src_lang_grp = QButtonGroup(self)
        for i, (code, label) in enumerate(_LANGS):
            rb = QRadioButton(label)
            self._src_lang_grp.addButton(rb, i)
            lang_layout.addWidget(rb)
            if code == self._src_lang:
                rb.setChecked(True)
        self._src_lang_grp.idClicked.connect(
            lambda i: setattr(self, "_src_lang", _LANGS[i][0])
        )

        sep = QFrame()
        sep.setFrameShape(QFrame.VLine)
        sep.setStyleSheet("color: #ccc;")
        lang_layout.addSpacing(8)
        lang_layout.addWidget(sep)
        lang_layout.addSpacing(8)

        lang_layout.addWidget(QLabel("輸出語言："))
        self._out_lang_grp = QButtonGroup(self)
        for i, (code, label) in enumerate(_LANGS):
            rb = QRadioButton(label)
            self._out_lang_grp.addButton(rb, i)
            lang_layout.addWidget(rb)
            if code == self._out_lang:
                rb.setChecked(True)
        self._out_lang_grp.idClicked.connect(
            lambda i: setattr(self, "_out_lang", _LANGS[i][0])
        )

        lang_layout.addStretch()
        tb2.addWidget(lang_widget)

    def _build_central(self):
        central = QWidget()
        self.setCentralWidget(central)
        vbox = QVBoxLayout(central)
        vbox.setContentsMargins(0, 0, 0, 0)
        vbox.setSpacing(0)

        # Column header bar
        header = QFrame()
        header.setStyleSheet("QFrame { background: #f0f0f0; border-bottom: 1px solid #ccc; }")
        hdr = QHBoxLayout(header)
        hdr.setContentsMargins(6, 3, 6, 3)
        hdr.setSpacing(8)

        def h(text, fixed=None, stretch=0):
            lbl = QLabel(text)
            lbl.setStyleSheet("font-weight: bold; font-size: 12px; color: #444;")
            if fixed is not None:
                lbl.setFixedWidth(fixed)
            hdr.addWidget(lbl, stretch)

        h("#", fixed=30)
        h("時間", fixed=108)
        h("原始文字（上）/ 翻譯（下，可編輯）", stretch=4)
        h("校對（上，可編輯）/ AI 建議（下）", stretch=3)
        h("輸出", fixed=24)
        vbox.addWidget(header)

        # Project info bar
        info_bar = QFrame()
        info_bar.setStyleSheet("QFrame { background: #f5f5f5; border-bottom: 1px solid #ddd; }")
        info_layout = QHBoxLayout(info_bar)
        info_layout.setContentsMargins(8, 3, 8, 3)
        info_layout.setSpacing(10)
        self._proj_dir_label = QLabel("專案資料夾：（未建立）")
        self._proj_dir_label.setStyleSheet("color: #555; font-size: 11px;")
        self._proj_dir_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        info_layout.addWidget(self._proj_dir_label, 2)
        self._video_path_label = QLabel("影片：（無）")
        self._video_path_label.setStyleSheet("color: #555; font-size: 11px;")
        self._video_path_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        info_layout.addWidget(self._video_path_label, 3)
        reselect_btn = QPushButton("重新選擇影片")
        reselect_btn.setFixedHeight(22)
        reselect_btn.clicked.connect(self._on_reselect_video)
        info_layout.addWidget(reselect_btn)
        vbox.addWidget(info_bar)

        # Scroll area
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._content = QWidget()
        self._content_layout = QVBoxLayout(self._content)
        self._content_layout.setContentsMargins(0, 0, 0, 0)
        self._content_layout.setSpacing(0)
        self._content_layout.addStretch()
        self._scroll.setWidget(self._content)
        vbox.addWidget(self._scroll, 1)

        # Log area
        self._log_area = QTextEdit()
        self._log_area.setReadOnly(True)
        self._log_area.setFixedHeight(110)
        self._log_area.setStyleSheet(
            "background: #1e1e1e; color: #d4d4d4;"
            "font-family: Consolas, monospace; font-size: 11px;"
            "border: 0; border-top: 1px solid #333;"
        )
        vbox.addWidget(self._log_area)

    # ── Toolbar actions ───────────────────────────────────────────────────────

    def _make_project_dir(self) -> Path:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        p = _APP_DIR / "results" / ts
        p.mkdir(parents=True, exist_ok=True)
        return p

    def _set_lang_ui(self):
        _CODES = ["zh", "ja", "en"]
        if self._src_lang in _CODES:
            self._src_lang_grp.button(_CODES.index(self._src_lang)).setChecked(True)
        if self._out_lang in _CODES:
            self._out_lang_grp.button(_CODES.index(self._out_lang)).setChecked(True)

    def _update_project_info(self):
        self._proj_dir_label.setText(
            f"專案資料夾：{self._project_dir}" if self._project_dir else "專案資料夾：（未建立）"
        )
        self._video_path_label.setText(
            f"影片：{self._video_path}" if self._video_path else "影片：（無）"
        )

    def _on_reselect_video(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "重新選擇影片", self._video_path or "",
            "影片/音訊 (*.mp4 *.mkv *.avi *.mov *.mp3 *.wav *.m4a)",
        )
        if not path:
            return
        self._video_path = path
        self._update_project_info()
        if self._project_dir:
            self._save_project_to(self._project_dir / "project.sproj", self._entries)

    def _on_channel_list(self):
        ChannelListDialog(self).exec()

    def _on_batch(self):
        dlg = BatchProcessDialog(self._src_lang, self._out_lang, self)
        if dlg.exec() != QDialog.Accepted:
            return
        items = dlg.items
        if not items:
            QMessageBox.warning(self, "批次處理", "沒有找到可處理的項目")
            return

        progress_dlg = BatchProgressDialog(len(items), self)
        worker = BatchWorker(
            items=items,
            src_lang=dlg.src_lang,
            out_lang=dlg.out_lang,
            do_translate=dlg.do_translate,
            do_proofread=dlg.do_proofread,
            copy_dest=dlg.copy_dest,
            prompts=dlg._prompts,
            audio_only=dlg.audio_only,
            whisper_model=dlg.whisper_model,
        )
        worker.progress.connect(progress_dlg.set_progress)
        worker.item_start.connect(progress_dlg.set_item)
        worker.item_log.connect(progress_dlg.append_log)
        worker.item_done.connect(progress_dlg.item_done)
        worker.all_done.connect(
            lambda srts: (
                progress_dlg.all_done(len(srts)),
                self._log(f"⚡ 批次完成：{len(srts)} 個 SRT"),
            )
        )
        progress_dlg.cancelled.connect(worker.cancel)
        self._worker = worker
        worker.start()
        progress_dlg.exec()

    def _on_new_project(self):
        dlg = NewProjectDialog(self)
        if dlg.exec() != QDialog.Accepted:
            return

        self._prompts = dict(_DEFAULT_PROMPTS)
        self._video_path = ""
        self._project_dir = None
        self._src_lang = "ja"
        self._out_lang = "zh"
        self._set_lang_ui()
        self._update_project_info()

        if dlg.mode == "youtube":
            if not dlg.url:
                QMessageBox.warning(self, "錯誤", "請輸入 YouTube URL")
                return
            self._log(f"▶ YouTube 下載：{dlg.url}")
            self._set_busy(True)
            worker = DownloadWorker(dlg.url)
            worker.finished.connect(self._on_yt_download_done)
            worker.log.connect(self._log)
            worker.error.connect(lambda e: (self._set_busy(False), self._log(f"[錯誤] {e}")))
            self._worker = worker
            worker.start()

        elif dlg.mode == "video":
            if not dlg.video_path:
                QMessageBox.warning(self, "錯誤", "請選擇影片檔案")
                return
            self._project_dir = self._make_project_dir()
            self._video_path = dlg.video_path
            self._source_info = dlg.video_path
            self._update_project_info()
            self._save_project_to(self._project_dir / "project.sproj", [])
            self._log(f"📂 影片已載入：{Path(dlg.video_path).name}（請按「語音辨識」開始轉錄）")
            self.statusBar().showMessage("請按語音辨識")

        else:  # srt
            if not dlg.srt_path:
                QMessageBox.warning(self, "錯誤", "請選擇字幕檔")
                return
            try:
                self._project_dir = self._make_project_dir()
                dest = self._project_dir / Path(dlg.srt_path).name
                shutil.copy2(dlg.srt_path, dest)
                entries = _parse_srt_file(str(dest))
                self._source_info = str(dest)
                self._update_project_info()
                self._load_entries(entries)
                self._save_project_to(self._project_dir / "project.sproj", entries)
                self._log(f"📄 載入字幕：{dest.name}  共 {len(entries)} 筆")
                self.statusBar().showMessage(f"已載入 {len(entries)} 筆字幕")
            except Exception as e:
                QMessageBox.critical(self, "錯誤", str(e))

    def _on_yt_done(self, entries: list):
        self._set_busy(False)
        self._load_entries(entries)
        worker = self._worker
        if isinstance(worker, DownloadTranscribeWorker) and worker.project_dir:
            self._video_path = worker.video_path or ""
            self._source_info = self._video_path or worker.project_dir
            self._project_dir = Path(worker.project_dir)
            self._update_project_info()
            proj_path = self._project_dir / "project.sproj"
            self._save_project_to(proj_path, entries)
            self._log(f"📦 專案已自動儲存：{proj_path}")
        self._log(f"✅ 完成，共 {len(entries)} 筆字幕")
        self.statusBar().showMessage(f"已載入 {len(entries)} 筆字幕")

    def _write_claude_cmd(self, label: str, cmd: list[str], input_path: str):
        """Write the full Claude command + input content to a txt file in the project folder."""
        if not self._project_dir:
            return
        ts = datetime.now().strftime("%H%M%S")
        out = self._project_dir / f"claude_{label}_{ts}.txt"
        input_content = Path(input_path).read_text(encoding="utf-8")
        out.write_text(
            "## Command\n" + " ".join(cmd) + "\n\n## Input\n" + input_content,
            encoding="utf-8",
        )
        self._log(f"📄 指令記錄：{out.name}")

    def _apply_project_prompt(self, key: str):
        """Merge project rules into the skill scaffold and write to the skill file."""
        name = _SKILL_FILES[key]
        scaffold_path = _APP_DIR / ".claude" / "commands" / f"{name}.scaffold.md"
        skill_path = _APP_DIR / ".claude" / "commands" / f"{name}.md"
        scaffold = scaffold_path.read_text(encoding="utf-8")
        rules = self._prompts.get(key, _DEFAULT_PROMPTS.get(key, ""))
        skill_path.write_text(scaffold.replace("{{USER_PROMPT}}", rules), encoding="utf-8")

    def _on_translate(self):
        if not self._check_entries():
            return
        self._collect_from_ui()
        self._apply_project_prompt("translate")
        tmp_in = _write_temp_srt(self._entries, field="original")
        tmp_out = tempfile.mktemp(suffix=".srt")
        cmd = [
            "claude", "--allowedTools", "Read,Write", "--output-format", "stream-json", "--verbose",
            "-p", f'/translate-subtitle "{tmp_in}" "{tmp_out}"',
        ]
        self._write_claude_cmd("translate", cmd, tmp_in)
        self._log("🌐 開始翻譯...")
        self._set_busy(True)
        worker = ClaudeWorker(cmd)
        worker.finished.connect(lambda rc: self._on_translate_done(rc, tmp_in, tmp_out))
        worker.log.connect(self._log)
        self._worker = worker
        worker.start()

    def _on_translate_done(self, rc: int, tmp_in: str, tmp_out: str):
        self._set_busy(False)
        Path(tmp_in).unlink(missing_ok=True)
        if rc != 0:
            self._log(f"[錯誤] 翻譯失敗 (rc={rc})")
            return
        if not Path(tmp_out).exists():
            self._log("[錯誤] 翻譯輸出檔不存在")
            return
        try:
            text = Path(tmp_out).read_text(encoding="utf-8-sig")
            translated = {sub.index: sub.content for sub in srtlib.parse(text)}
            Path(tmp_out).unlink(missing_ok=True)

            idx_map = {e["index"]: e for e in self._entries}
            for idx, content in translated.items():
                if idx in idx_map:
                    idx_map[idx]["translation"] = content
            for rw in self._row_widgets:
                e = idx_map.get(rw._index)
                if e:
                    rw.set_translation(e["translation"])

            self._log(f"✅ 翻譯完成，共 {len(translated)} 筆")
            self.statusBar().showMessage(f"翻譯完成 {len(translated)} 筆")
        except Exception as ex:
            self._log(f"[錯誤] {ex}")

    def _on_proofread(self):
        if not self._check_entries():
            return
        self._collect_from_ui()

        has_any_translation = any(e.get("translation", "").strip() for e in self._entries)
        field = "translation" if has_any_translation else "original"
        src_label = "翻譯" if has_any_translation else "原始"

        self._apply_project_prompt("proofread")
        self._log(f"✏️ 開始校對{src_label}文字（兩階段）...")
        self._set_busy(True)
        worker = ProofreadWorker(self._entries, field)
        worker.finished.connect(self._on_proofread_done)
        worker.log.connect(self._log)
        self._worker = worker
        worker.start()

    def _on_proofread_done(self, rc: int, tmp_json: str):
        self._set_busy(False)
        if rc != 0:
            self._log(f"[錯誤] 校對失敗 (rc={rc})")
            return
        if not tmp_json or not Path(tmp_json).exists():
            self._log("[錯誤] 校對報告不存在")
            return
        try:
            report = json.loads(Path(tmp_json).read_text(encoding="utf-8"))
            Path(tmp_json).unlink(missing_ok=True)

            by_index: dict[int, list] = {}
            for issue in report.get("issues", []):
                idx = issue.get("index")
                if idx is not None:
                    by_index.setdefault(idx, []).append(issue)

            rw_map = {rw._index: rw for rw in self._row_widgets}
            idx_map = {e["index"]: e for e in self._entries}
            for idx, issues in by_index.items():
                corrected = _format_proofread_issues(issues)
                notes = _format_ai_notes(issues)
                rw = rw_map.get(idx)
                if rw and (corrected or notes):
                    rw.append_proofread(corrected, notes)
                if idx in idx_map:
                    idx_map[idx]["ai_suggestions"] = (
                        idx_map[idx].get("ai_suggestions", []) + issues
                    )

            total = sum(len(v) for v in by_index.values())
            self._log(f"✅ 校對完成，共 {total} 個問題")
            self.statusBar().showMessage(f"校對完成，{total} 個問題")
        except Exception as ex:
            self._log(f"[錯誤] {ex}")

    def _on_export_srt(self):
        if not self._check_entries():
            return
        path, _ = QFileDialog.getSaveFileName(self, "匯出字幕", "", "SRT 字幕 (*.srt)")
        if not path:
            return
        self._collect_from_ui()
        subs, skipped = [], 0
        for e, rw in zip(self._entries, self._row_widgets):
            text = rw.export_text()
            if text is None:
                skipped += 1
                continue
            subs.append(srtlib.Subtitle(
                index=len(subs) + 1,
                start=srtlib.srt_timestamp_to_timedelta(e["start"]),
                end=srtlib.srt_timestamp_to_timedelta(e["end"]),
                content=text,
            ))
        Path(path).write_text(srtlib.compose(subs), encoding="utf-8")
        msg = f"💾 匯出完成：{path}（{len(subs)} 筆"
        if skipped:
            msg += f"，略過 {skipped} 筆"
        self._log(msg + "）")
        self.statusBar().showMessage(f"已匯出 {path}")

    def _on_save_project(self):
        if not self._check_entries():
            return
        path, _ = QFileDialog.getSaveFileName(self, "儲存專案", "", "字幕專案 (*.sproj)")
        if not path:
            return
        self._collect_from_ui()
        self._project_dir = Path(path).parent
        self._update_project_info()
        self._save_project_to(Path(path), self._entries)
        self._log(f"📦 專案已儲存：{path}")
        self.statusBar().showMessage(f"已儲存：{path}")

    def _on_open_project(self):
        path, _ = QFileDialog.getOpenFileName(self, "開啟專案", "", "字幕專案 (*.sproj)")
        if not path:
            return
        try:
            project = json.loads(Path(path).read_text(encoding="utf-8"))
            self._source_info = project.get("source", path)
            self._video_path = project.get("video_path", "")
            self._src_lang = project.get("src_lang", "ja")
            self._out_lang = project.get("out_lang", "zh")
            self._prompts = {**_DEFAULT_PROMPTS, **project.get("prompts", {})}
            self._project_dir = Path(path).parent
            self._set_lang_ui()
            self._update_project_info()
            entries = project.get("entries", [])
            self._load_entries(entries)
            self._log(f"📁 專案已載入：{path}  共 {len(entries)} 筆")
            self.statusBar().showMessage(f"已開啟專案，{len(entries)} 筆字幕")
        except Exception as e:
            QMessageBox.critical(self, "錯誤", str(e))

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _save_project_to(self, path: Path, entries: list[dict]):
        project = {
            "version": "1.0",
            "source": self._source_info,
            "video_path": self._video_path,
            "src_lang": self._src_lang,
            "out_lang": self._out_lang,
            "saved_at": datetime.now().isoformat(),
            "prompts": self._prompts,
            "entries": entries,
        }
        path.write_text(json.dumps(project, ensure_ascii=False, indent=2), encoding="utf-8")

    def _load_entries(self, entries: list[dict]):
        self._entries = entries
        self._row_widgets.clear()
        while self._content_layout.count() > 1:
            item = self._content_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for entry in entries:
            rw = RowWidget(entry)
            self._row_widgets.append(rw)
            self._content_layout.insertWidget(self._content_layout.count() - 1, rw)

    def _collect_from_ui(self):
        idx_map = {e["index"]: e for e in self._entries}
        for rw in self._row_widgets:
            e = idx_map.get(rw._index)
            if e:
                d = rw.get_entry()
                e["translation"] = d["translation"]
                e["proofread"] = d["proofread"]
                e["include"] = d["include"]

    def _attach_and_start(self, worker: QThread, on_finished):
        worker.finished.connect(on_finished)
        worker.log.connect(self._log)
        worker.error.connect(lambda msg: (self._set_busy(False), self._log(f"[錯誤] {msg}")))
        self._worker = worker
        worker.start()

    def _on_transcribe_done(self, entries: list):
        self._set_busy(False)
        self._load_entries(entries)
        if self._project_dir:
            proj_path = self._project_dir / "project.sproj"
            self._save_project_to(proj_path, entries)
            self._log(f"📦 專案已自動儲存：{proj_path}")
        self._log(f"✅ 完成，共 {len(entries)} 筆字幕")
        self.statusBar().showMessage(f"已載入 {len(entries)} 筆字幕")

    def _on_edit_translate_prompt(self):
        dlg = PromptEditorDialog(
            "翻譯 Prompt",
            self._prompts.get("translate", _DEFAULT_PROMPTS.get("translate", "")),
            _DEFAULT_PROMPTS.get("translate", ""),
            self,
        )
        if dlg.exec() == QDialog.Accepted:
            self._prompts["translate"] = dlg.get_text()

    def _on_edit_proofread_prompt(self):
        dlg = PromptEditorDialog(
            "校對 Prompt",
            self._prompts.get("proofread", _DEFAULT_PROMPTS.get("proofread", "")),
            _DEFAULT_PROMPTS.get("proofread", ""),
            self,
        )
        if dlg.exec() == QDialog.Accepted:
            self._prompts["proofread"] = dlg.get_text()

    def _check_entries(self) -> bool:
        if not self._entries:
            QMessageBox.warning(self, "提示", "請先載入字幕")
            return False
        return True

    def _set_busy(self, busy: bool):
        self.statusBar().showMessage("處理中..." if busy else "就緒")

    def _log(self, text: str):
        self._log_area.append(text)
        self._log_area.verticalScrollBar().setValue(
            self._log_area.verticalScrollBar().maximum()
        )


# ── Entry point ───────────────────────────────────────────────────────────────

def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    win = MainWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
