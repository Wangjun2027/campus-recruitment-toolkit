"""解析回归测试：姓名 / 城市 / 重复章节。

用法：
    .venv\\Scripts\\python.exe scripts\\test_parsing.py

复现 2026-11-17 诊断里的三个问题：
1. 首行是「长沙理工大学」时，学校名被当成姓名；
2. 城市只扫头 6 行且不排除学校行，真实简历的「籍贯 河北省邢台市威县」取不到；
3. 源文件重复出现「工作/实习经历」时，解析结果里出现两份同名章节。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import parsing  # noqa: E402


def main() -> int:
    wrong = []

    def check(name: str, got, want):
        if got != want:
            wrong.append(f"{name}: 期望 {want!r}，实际 {got!r}")

    school_first = parsing.parse_resume_text(
        "长沙理工大学\n交通运输 本科\n电话 13800000000\n邮箱 a@b.com"
    )
    check("学校首行不当姓名", school_first["basics"]["name"], "")
    check("学校名不当城市", school_first["basics"]["city"], "")

    labeled = parsing.parse_resume_text(
        "个人简历\n姓名：李明\n籍贯：河北省邢台市威县\n电话 13800000000"
    )
    check("姓名标签优先", labeled["basics"]["name"], "李明")
    check("籍贯里的城市", labeled["basics"]["city"], "邢台")

    table_name = parsing.parse_resume_text(
        "姓名 张伟 | 生日 2006/03\n民族 | 籍贯 河北省邢台市威县\n联系电话 13800000000"
    )
    check("表格行里的姓名", table_name["basics"]["name"], "张伟")
    check("表格行里的籍贯城市", table_name["basics"]["city"], "邢台")

    duplicate = parsing.parse_resume_text(
        "教育经历\n2020-2024 某大学 本科\n工作/实习经历\nA 公司 | 实习生\n做了 A\n"
        "工作/实习经历\nB 公司 | 助理\n做了 B"
    )
    titles = [section["title"] for section in duplicate["sections"]]
    check("同名章节只保留一份", titles.count("工作/实习经历"), 1)
    work = next(section for section in duplicate["sections"] if section["title"] == "工作/实习经历")
    check("两份章节条目合并", len(work["entries"]), 2)

    real = ROOT / "data" / "uploads"
    wjz = next(real.glob("*张伟*.pdf"), None) if real.exists() else None
    if wjz:
        data = parsing.parse_resume_text(parsing.extract_text(wjz.name, wjz.read_bytes()))
        check("真实简历姓名", data["basics"]["name"], "张伟")
        check("真实简历籍贯城市", data["basics"]["city"], "邢台")
        work_titles = [s["title"] for s in data["sections"]]
        check("真实简历无重复章节", len(work_titles), len(set(work_titles)))

    if wrong:
        print("解析回归失败：")
        for line in wrong:
            print(" -", line)
        return 1
    print("解析回归通过：学校名隔离、姓名/籍贯标签、重复章节合并")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
