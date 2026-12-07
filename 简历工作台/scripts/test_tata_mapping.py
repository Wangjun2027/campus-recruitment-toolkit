"""校验简历 → 塔塔字段映射：所有写出的 key 必须在塔塔 formatter 目录里。

用法：
    .venv\\Scripts\\python.exe scripts\\test_tata_mapping.py [简历名]
不传简历名时取数据库里最新更新的一份。
"""
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import db, tata  # noqa: E402


def main() -> int:
    name = sys.argv[1] if len(sys.argv) > 1 else ""
    conn = sqlite3.connect(db.DB_PATH)
    conn.row_factory = sqlite3.Row
    if name:
        row = conn.execute(
            "SELECT name, data_json FROM resumes WHERE name=? ORDER BY updated_at DESC LIMIT 1",
            (name,),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT name, data_json FROM resumes ORDER BY updated_at DESC LIMIT 1"
        ).fetchone()
    if not row:
        print("数据库里没有简历")
        return 1

    data = __import__("json").loads(row["data_json"])
    schema = tata.get_schema()
    built = tata.build_payload(data)
    formatter = schema["formatter"]

    invalid = []
    for key, value in built["payload"].items():
        if key == "resume_name":
            continue
        if isinstance(value, list):
            valid = set((formatter.get(key) or {}).get("keys") or {})
            for item in value:
                invalid.extend(f"{key}.{field}" for field in item if field not in valid)
        elif key not in formatter:
            invalid.append(key)

    print(f"简历：{row['name']} → 塔塔名：{built['resume_name']}")
    print(f"schema：{schema['source']} / {len(formatter)} 字段")
    print(f"计数：{built['counts']}")
    print("提醒：")
    for warning in built["warnings"]:
        print(f"  - {warning}")
    if invalid:
        print("非法字段：", sorted(set(invalid)))
        return 1
    print("非法字段：无")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
