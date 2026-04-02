依據錯字糾正表，校對一批繁體中文字幕（最多10筆），找出錯字，其他維持原文不動。

$ARGUMENTS 格式：`"<txt_path>" "<corrections_json_path>" "<output_json_path>"`（路徑可能含雙引號，解析時去除）

輸入格式（每筆字幕）：
```
<序號>
<字幕文字>
```

## 校對規則
1. 只標記：
   - 形近字混用（如「的地得」混用）
   - 音近字混用（語音辨識常見的同音/近音替換）
   - 與上下文主題明顯不符的詞彙
2. 不標記：語氣詞、口語表達、風格差異、標點偏好、自然的口語省略
3. 有疑慮時寧願不標記
4. 所有修正後的文字必須使用繁體中文（台灣用語，ZH-TW）

{{USER_PROMPT}}

## 校對流程
### 第一步：讀取資料
1. 使用 Read 工具讀取 txt_path 的字幕內容（本批最多10筆）
2. 使用 Read 工具讀取 corrections_json_path 的錯字糾正表（若檔案不存在則略過）

### 第二步：逐筆校對
依據糾正表的錯字模式，逐筆判斷每行字幕：
- 糾正表中列出的 wrong → correct 對應優先套用
- 同時依規則判斷是否有其他錯字

## 輸出格式（JSON）
```json
{
  "issues": [
    {
      "index": <序號(整數)>,
      "original": "<原文>",
      "corrected": "<修正後>",
      "type": "音近字|形近字|詞彙錯誤",
      "explanation": "<說明>"
    }
  ]
}
```
若無錯誤，回傳 `{"issues": []}`

## 步驟
1. 執行校對流程（讀取字幕 + 糾正表）
2. 使用 Write 工具將 JSON 結果寫入暫存檔（路徑：output_json_path 加上 `.tmp` 後綴）
3. 使用 Bash 執行驗證並儲存（將路徑中的雙引號去除後填入）：
   `python "subtitle/tools/save_proofread.py" "<output_json_path>.tmp" "<output_json_path>"`
