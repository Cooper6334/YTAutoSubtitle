"""
由 proofread-subtitle skill 呼叫，驗證並儲存校對結果 JSON。

使用方式：
    python save_proofread.py <temp_json_path> <output_path>

temp_json_path : skill 用 Write 工具寫入的暫存 JSON 檔
output_path    : 驗證通過後寫入此路徑
"""
import sys
import json
from pathlib import Path


def main():
    if len(sys.argv) < 3:
        print("Usage: python save_proofread.py <temp_json_path> <output_path>", file=sys.stderr)
        sys.exit(1)

    temp_path = Path(sys.argv[1])
    output_path = Path(sys.argv[2])

    if not temp_path.exists():
        print(f"Error: temp file not found: {temp_path}", file=sys.stderr)
        sys.exit(1)

    try:
        data = json.loads(temp_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        print(f"JSON parse error: {e}", file=sys.stderr)
        sys.exit(1)

    if not isinstance(data, dict) or "issues" not in data:
        print("Error: expected a JSON object with 'issues' field", file=sys.stderr)
        sys.exit(1)

    required = {"index", "original", "corrected", "type"}
    for i, issue in enumerate(data["issues"]):
        missing = required - issue.keys()
        if missing:
            print(f"Error: issues[{i}] missing fields: {missing}", file=sys.stderr)
            sys.exit(1)

    output_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"PROOFREAD_SAVED: {len(data['issues'])} issues → {output_path}")


if __name__ == "__main__":
    main()
