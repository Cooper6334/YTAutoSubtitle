校對繁體中文字幕，找出錯字，其他維持原文不動。

$ARGUMENTS 格式：`"<txt_path>" "<output_json_path>"`（路徑可能含雙引號，解析時去除）

輸入格式（每筆字幕）：
```
<序號>
<字幕文字>
```

{{USER_PROMPT}}

## 校對流程
### 第一步：全局掃描
讀完全部字幕後，先列出所有疑似錯誤的候選詞，尤其注意：
- 同一個詞在不同行出現，但寫法不一致
- 與字幕主題/語境明顯衝突的詞

### 第二步：逐行判斷
針對每一筆字幕，判斷第一步找到的候選詞是否確實是錯字，確認後才加入 issues。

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
1. 使用 Read 工具讀取 txt_path 的內容
2. 執行第一步全局掃描，在思考中列出候選詞
3. 執行第二步逐行判斷，確認哪些是真正的錯字
4. 使用 Write 工具將 JSON 結果寫入暫存檔（路徑：output_json_path 加上 `.tmp` 後綴）
5. 使用 Bash 執行驗證並儲存（將路徑中的雙引號去除後填入）：
   `python "subtitle/tools/save_proofread.py" "<output_json_path>.tmp" "<output_json_path>"`
