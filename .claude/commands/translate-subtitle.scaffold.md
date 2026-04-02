將日語 SRT 字幕翻譯成繁體中文（台灣用語）。

$ARGUMENTS 格式：`"<input_srt_path>" "<output_srt_path>"`（路徑可能含雙引號，解析時去除）

{{USER_PROMPT}}

## 步驟
1. 使用 Read 工具讀取 input_srt_path 的內容
2. 翻譯所有字幕文字（序號與時間戳記保持完全不變）
3. 使用 Write 工具將翻譯結果寫入 output_srt_path
