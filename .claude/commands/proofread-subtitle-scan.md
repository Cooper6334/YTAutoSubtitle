瀏覽全部繁體中文字幕，找出疑似錯字模式，建立錯字糾正表。

$ARGUMENTS 格式：`"<txt_path>" "<corrections_json_path>"`（路徑可能含雙引號，解析時去除）

輸入格式（每筆字幕）：
```
<序號>
<字幕文字>
```

## 任務
讀取所有字幕，統整出現的疑似錯字，輸出錯字糾正表。

## 規則
- 只標記確定的錯字：形近字混用、音近字混用（語音辨識常見）、與主題明顯不符的詞
- 不標記：語氣詞、口語表達、風格差異、標點偏好、自然的口語省略
- 有疑慮時寧願不標記
- 相同錯誤模式跨多行出現，可信度更高

## 輸出格式（JSON）
```json
{
  "corrections": [
    {
      "wrong": "<錯誤字/詞>",
      "correct": "<正確字/詞>",
      "type": "音近字|形近字|詞彙錯誤",
      "reason": "<說明>"
    }
  ]
}
```
若無錯誤，回傳 `{"corrections": []}`

## 步驟
1. 使用 Read 工具讀取 txt_path 的內容
2. 仔細掃描全文，找出疑似錯字模式
3. 使用 Write 工具將 JSON 結果寫入暫存檔（路徑：corrections_json_path 加上 `.tmp` 後綴）
4. 使用 Bash 執行驗證並儲存（將路徑中的雙引號去除後填入）：
   `python "subtitle/tools/save_corrections.py" "<corrections_json_path>.tmp" "<corrections_json_path>"`
