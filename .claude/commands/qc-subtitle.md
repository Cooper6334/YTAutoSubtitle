校對日語→繁體中文字幕翻譯品質，輸出 JSON 報告。

$ARGUMENTS 格式：`<source_srt_path> <translated_srt_path> <output_json_path>`

## 問題類型
- MISTRANSLATION：翻譯意思與日語原文差異太大
- SIMPLIFIED_CHINESE：使用了簡體字而非繁體字（例如 爱→愛、说→說）
- INCONSISTENCY：同一個日語詞彙在不同字幕中翻譯不一致
- UNNATURAL：文法正確但在口語繁體中文中聽起來不自然
- UNTRANSLATED：輸出中仍有日語文字
- FORMATTING：換行問題、多餘空格或編碼問題

## 輸出格式（嚴格 JSON）
```json
{
  "issues": [
    {
      "index": 42,
      "timestamp": "00:01:23,000 --> 00:01:25,500",
      "category": "SIMPLIFIED_CHINESE",
      "japanese_original": "愛してる",
      "translated_text": "我爱你",
      "suggestion": "我愛你",
      "explanation": "'爱' 是簡體字，繁體應為 '愛'"
    }
  ],
  "summary": {
    "total_issues": 1,
    "by_category": {"SIMPLIFIED_CHINESE": 1}
  }
}
```

若無問題，輸出 `{"issues": [], "summary": {"total_issues": 0, "by_category": {}}}`

## 步驟
1. 使用 Read 工具讀取 source_srt_path（日語原文）
2. 使用 Read 工具讀取 translated_srt_path（繁體中文翻譯）
3. 逐一比對每條字幕，找出翻譯問題
4. 使用 Write 工具將 JSON 報告寫入 output_json_path
