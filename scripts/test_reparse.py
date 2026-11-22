"""重解析回归：章节 ID 稳定性、按标题合并、用户章节保留。

用法：
    .venv\\Scripts\\python.exe scripts\\test_reparse.py

对应诊断 R4：旧版 reparse 用当前解析器整份重建 sections，只保留 basics 与模板，
手工改过的章节内容/排序/隐藏状态会被冲掉；章节 ID 又依赖全局序号，任何增删都串号。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import parsing  # noqa: E402
from app.routers import resumes as resume_routes  # noqa: E402


def entries(header: str, bullets: list[str]) -> dict:
    return {"header": header, "meta": "", "bullets": bullets}


def main_test() -> int:
    wrong: list[str] = []

    def check(name: str, got, want):
        if got != want:
            wrong.append(f"{name}: 期望 {want!r}，实际 {got!r}")

    # 1. 章节 ID 只跟「标题 + 同名序号」有关：在中间插一个别的章节，后面的 ID 不能变
    text = "\n".join([
        "教育经历", "长沙理工大学 | 交通运输", "2021.09 - 2025.06",
        "工作/实习经历", "某公司 | 实习生", "2024.07 - 2024.09",
        "技能证书", "英语六级",
    ])
    base = {s["title"]: s["id"] for s in parsing.parse_resume_text(text)["sections"]}
    with_extra = "\n".join([
        "教育经历", "长沙理工大学 | 交通运输", "2021.09 - 2025.06",
        "荣誉奖项", "校级三好学生",
        "工作/实习经历", "某公司 | 实习生", "2024.07 - 2024.09",
        "技能证书", "英语六级",
    ])
    extra = {s["title"]: s["id"] for s in parsing.parse_resume_text(with_extra)["sections"]}
    check("插入新章节后教育经历 ID 不变", extra.get("教育经历"), base.get("教育经历"))
    check("插入新章节后技能证书 ID 不变", extra.get("技能证书"), base.get("技能证书"))

    # 2. 合并：ID / 隐藏状态保留，用户自己加的章节原样接在后面
    old_sections = [
        {"id": "edu1", "title": "教育经历", "type": "entries",
         "entries": [entries("长沙理工大学 | 交通运输", ["手工改过的要点"])]},
        {"id": "exp1", "title": "工作/实习经历", "type": "entries", "hidden": True,
         "entries": [entries("某公司 | 实习生", ["旧要点"])]},
        {"id": "mine", "title": "我的补充", "type": "text", "text": "自己写的一段"},
    ]
    new_sections = [
        {"id": "x1", "title": "教育经历", "type": "entries",
         "entries": [entries("长沙理工大学 | 交通运输", ["新要点 1", "新要点 2"])]},
        {"id": "x2", "title": "工作/实习经历", "type": "entries",
         "entries": [entries("某公司 | 实习生", ["新要点"])]},
    ]
    merged, kept = resume_routes._merge_sections(old_sections, new_sections)
    check("匹配到的章节沿用旧 ID", merged[0]["id"], "edu1")
    check("隐藏状态保留", merged[1].get("hidden"), True)
    check("用户章节保留数量", kept, 1)
    check("用户章节接在末尾", merged[-1]["title"], "我的补充")

    # 3. 差异：教育要点 1→2 是变化；工作条目数相同是「不变」；用户章节保留
    diff = resume_routes._section_diff(old_sections, new_sections)
    actions = sorted(row["action"] for row in diff)
    check("逐章节差异", actions, ["不变", "保留", "变化"])

    # 4. 同标题多出来的旧章节（旧解析器重复章节残留）判删除，不保留
    dup_old = old_sections + [
        {"id": "dup", "title": "教育经历", "type": "entries", "entries": [entries("旧", [])]},
    ]
    diff = resume_routes._section_diff(dup_old, new_sections)
    check("重复章节判删除", [r["action"] for r in diff if r["title"] == "教育经历"], ["变化", "删除"])

    # 5. 别名章节算同一章节：旧库「实习经历」不该和新解析「工作/实习经历」重复保留
    alias_old = [{"id": "old1", "title": "实习经历", "type": "entries",
                  "entries": [entries("某公司 | 实习生", ["旧要点"])]}]
    alias_new = [{"id": "new1", "title": "工作/实习经历", "type": "entries",
                  "entries": [entries("某公司 | 实习生", ["新要点"])]}]
    merged, kept = resume_routes._merge_sections(alias_old, alias_new)
    check("别名章节不重复保留", len(merged), 1)
    check("别名章节沿用旧 ID", merged[0]["id"], "old1")
    check("别名章节不算用户新增", kept, 0)

    # 6. 空壳章节不保留：旧解析对「奖惩情况」只留了 entries:[{header:'',bullets:['']}]。
    #    按标题保留用户章节时若不排除空壳，重解析会把垃圾章节复活，还算进 kept。
    blank_old = old_sections + [
        {"id": "blank1", "title": "奖惩情况", "type": "entries",
         "entries": [{"header": "", "meta": "", "bullets": [""]}]},
        {"id": "blank2", "title": "空白文本节", "type": "text", "text": "   "},
    ]
    merged, kept = resume_routes._merge_sections(blank_old, new_sections)
    check("空壳章节不算保留", kept, 1)
    check("空壳章节不进合并结果", [s["title"] for s in merged],
          ["教育经历", "工作/实习经历", "我的补充"])
    blank_rows = [r for r in resume_routes._section_diff(blank_old, new_sections) if r["title"] == "奖惩情况"]
    check("空壳章节判删除", blank_rows[0]["action"], "删除")
    check("空壳章节删除原因", blank_rows[0].get("reason"), "blank")

    if wrong:
        print("重解析回归失败：")
        for item in wrong:
            print("  -", item)
        return 1
    print("重解析回归通过：ID 稳定、合并保留 ID/隐藏、用户章节不丢、逐章节差异")
    return 0


if __name__ == "__main__":
    raise SystemExit(main_test())
