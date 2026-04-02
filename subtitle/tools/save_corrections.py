"""
由 proofread-subtitle-scan skill 呼叫，驗證並儲存錯字糾正表 JSON。

使用方式：
    python save_corrections.py <temp_json_path> <output_path>
"""
import sys
import json
from pathlib import Path


def main():
    if len(sys.argv) < 3:
        print("Usage: python save_corrections.py <temp_json_path> <output_path>", file=sys.stderr)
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

    if not isinstance(data, dict) or "corrections" not in data:
        print("Error: expected a JSON object with 'corrections' field", file=sys.stderr)
        sys.exit(1)

    output_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    temp_path.unlink(missing_ok=True)
    print(f"CORRECTIONS_SAVED: {len(data['corrections'])} corrections → {output_path}")


if __name__ == "__main__":
    main()
