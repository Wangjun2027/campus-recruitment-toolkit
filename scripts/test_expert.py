"""简历修改专家：评分/问题清单归一化、原文核对与 mock 模型输出。"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import expert, tailor  # noqa: E402

DATA = {
    "basics": {"name": "测试", "target": "供应链管理"},
    "sections": [{
        "id": "exp",
        "title": "实习经历",
        "type": "entries",
        "entries": [{
            "header": "某物流公司 | 运营实习生",
            "meta": "2025.07 - 2025.09",
            "bullets": ["负责校园招聘渠道维护和宣讲会执行，覆盖 3 所高校。"],
        }],
    }],
}

RESULT = {
    "score": 62,
    "verdict": "有基础，但成果和岗位相关度不够。",
    "summary": "经历真实，表达偏职责罗列；先补量化结果。",
    "dimensions": [
        {"name": "成果与量化", "score": 55, "comment": "只有覆盖高校数量，没有转化结果。"},
        {"name": "岗位相关度", "score": 70, "comment": "渠道维护与供应链有部分交集。"},
        {"name": "结构与信息层级", "score": 80},
    ],
    "issues": [
        {"severity": "high", "title": "成果没有结果指标", "detail": "只写了覆盖 3 所高校，没有到访/转化。", "where": "实习经历第 1 条"},
        {"severity": "中", "title": "动词偏弱", "detail": "“负责”可以换成更具体的动作。", "where": "实习经历"},
    ],
    "gaps": ["宣讲会到访人数", "候选人转化率"],
    "edits": [
        {
            "id": "a1", "section_id": "exp", "entry_index": 0,
            "field": "bullet", "bullet_index": 0,
            "original": "负责校园招聘渠道维护和宣讲会执行，覆盖 3 所高校。",
            "proposed": "维护 3 所高校的校园招聘渠道，独立执行 4 场宣讲会，跟进候选人到场与转化。",
            "reason": "把“负责”拆成可验证的动作和范围。",
            "evidence": "原文写了渠道维护、宣讲会执行、覆盖 3 所高校。",
            "risk": "场次和转化数据需要本人确认。",
            "needs_proof": False,
        },
        {
            "id": "a2", "section_id": "exp", "entry_index": 0,
            "field": "header",
            "original": "某物流公司 | 运营实习生",
            "proposed": "",
            "reason": "公司名可以补全称。",
            "evidence": "",
            "needs_proof": True,
        },
        {
            "id": "a3", "section_id": "exp", "entry_index": 0,
            "field": "bullet", "bullet_index": 0,
            "original": "负责招聘渠道维护",
            "proposed": "维护招聘渠道。",
            "needs_proof": False,
        },
        {
            "id": "a4", "section_id": "missing", "entry_index": 0,
            "field": "bullet", "bullet_index": 0,
            "original": "负责校园招聘渠道维护和宣讲会执行，覆盖 3 所高校。",
            "proposed": "维护校园招聘渠道。",
            "needs_proof": False,
        },
    ],
}


def main() -> int:
    wrong = []

    def check(name: str, got, want):
        if got != want:
            wrong.append(f"{name}: 期望 {want!r}，实际 {got!r}")

    result = expert.normalize_result(DATA, RESULT, 10)
    check("分数保留", result["score"], 62)
    check("结论保留", result["verdict"], "有基础，但成果和岗位相关度不够。")
    check("维度最多 5 项", len(result["dimensions"]), 3)
    check("维度缺评论可为空", result["dimensions"][2]["comment"], "")
    check("问题等级中→medium", result["issues"][1]["severity"], "medium")
    check("问题最多 12 条", len(result["issues"]), 2)
    check("合法改写保留", len(result["edits"]), 2)
    check("需补材料不可应用", result["edits"][1]["needs_proof"], True)
    check("原文对不上被拒", result["rejected"], 2)
    check("缺口保留", result["gaps"], ["宣讲会到访人数", "候选人转化率"])

    new_data, applied = tailor.apply_edits(DATA, [result["edits"][0]])
    check("应用条数", applied, 1)
    check("替换后句子", new_data["sections"][0]["entries"][0]["bullets"][0],
          "维护 3 所高校的校园招聘渠道，独立执行 4 场宣讲会，跟进候选人到场与转化。")
    check("原数据未被改", DATA["sections"][0]["entries"][0]["bullets"][0],
          "负责校园招聘渠道维护和宣讲会执行，覆盖 3 所高校。")

    try:
        tailor.apply_edits(DATA, [{**result["edits"][0], "original": "负责招聘"}])
    except ValueError as exc:
        check("原文变化拒绝", "原文对不上" in str(exc), True)
    else:
        wrong.append("原文变化应拒绝，实际通过了")

    try:
        tailor.apply_edits(DATA, [result["edits"][1]])
    except ValueError as exc:
        check("需补材料拒绝", "需要补材料" in str(exc), True)
    else:
        wrong.append("需补材料应拒绝，实际通过了")

    async def fake_chat(system, user):
        check("专家提示词生效", "简历修改专家" in system, True)
        check("未提供 JD 有说明", "未提供 JD" in user, True)
        return RESULT

    with patch.object(expert.llm, "configured", return_value=True), \
            patch.object(expert.llm, "chat_json", new=AsyncMock(side_effect=fake_chat)):
        generated = asyncio.run(expert.generate(DATA, "", max_edits=10))
    check("mock 生成分数", generated["score"], 62)
    check("mock 生成可用改写", len(generated["edits"]), 2)

    with patch.object(expert.llm, "configured", return_value=False):
        try:
            asyncio.run(expert.generate(DATA, "", max_edits=10))
        except expert.ExpertError as exc:
            check("未配置给出引导", "还没有配置模型 API" in str(exc), True)
        else:
            wrong.append("未配置应抛 ExpertError，实际没有")

    if wrong:
        print("简历专家回归失败：")
        for line in wrong:
            print(" -", line)
        return 1
    print("简历专家回归通过：评分/问题清单归一化、原文核对、mock 生成与拒绝逻辑均符合预期")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
