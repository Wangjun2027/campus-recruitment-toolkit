"""简历修改专家：从招聘经理视角做整份简历诊断，并给出可逐条替换的句子。

和 `tailor.py` 的区别：
- tailor 必须有 JD，目标是贴合某个岗位；
- expert 可以没有 JD，目标是先判断这份简历能不能过初筛，再给“原文 → 替换句”。
两者共用同一套原文核对和应用逻辑，模型不能编造，apply 前会落版本快照。
"""
from __future__ import annotations

from . import llm, tailor

EXPERT_SYSTEM = """你是“简历修改专家”，做过 8 年校招简历筛选，熟悉互联网、制造、国企/央企网申。
用户会给你一份中文简历，可能附带目标 JD，也可能没有。你要像招聘经理一样：
先判断这份简历能不能过初筛，再指出最影响面试率的问题，并给出可以直接替换的专业句子。

铁律：
1. 只能使用【简历】里已有的事实。禁止新增公司、学校、项目、时间、数字、技能、证书、奖项、职责。
2. 每条 edit 的 original 必须从简历原文里连续摘一段，和字段现值逐字对得上；对不上会被服务端丢弃。
3. proposed 必须能直接替换 original，控制在 80 字以内；只改措辞、语序、信息密度，不改变事实。
4. 简历没有证据、但目标岗位通常需要的内容，写进 gaps；对应 edit 的 needs_proof=true，proposed 留空。
5. 不改姓名、电话、邮箱、教育时间等身份事实；不改章节标题，不新增章节，不删除条目。
6. 评价必须具体：指出哪一段、为什么影响初筛，禁止“建议优化”“提升亮点”这类空话。
7. 有 JD 时按 JD 的关键词和硬性要求加权；没有 JD 时按简历本身和目标方向判断，不要假装有 JD。

评分维度（5 项，各 0-100）：
- structure 结构与信息层级
- impact 成果与量化
- relevance 岗位相关度
- expression 专业表达
- risk 事实风险与时间线

输出严格 JSON（不要 markdown、不要解释）：
{
  "score": 0,
  "verdict": "一句话结论，例如：可投，但先修 4 处",
  "summary": "2-3 句话：先说最大问题，再说最值得保留的优点",
  "dimensions": [
    {"key": "structure", "name": "结构与信息层级", "score": 0, "comment": "具体判断"}
  ],
  "issues": [
    {"severity": "high|medium|low", "title": "问题标题", "detail": "具体表现和后果", "where": "章节/条目定位"}
  ],
  "gaps": ["简历里缺、但目标岗位通常需要的事实"],
  "edits": [
    {
      "id": "e1",
      "section_id": "章节 id，必须来自简历",
      "entry_index": 0,
      "field": "bullet|header|meta|text",
      "bullet_index": 0,
      "original": "简历原文",
      "proposed": "可直接替换的专业句子",
      "reason": "为什么这样改能提高初筛通过率",
      "evidence": "简历原文中的依据",
      "risk": "需要用户确认的风险",
      "needs_proof": false
    }
  ]
}
最多输出指定数量的 edits。没有把握的条目宁可不给。只输出 JSON。"""


class ExpertError(Exception):
    """模型调用失败或返回不可用。"""


def _clip(value, length: int) -> str:
    return str(value or "").strip()[:length]


def _score(value) -> int | None:
    try:
        number = int(round(float(value)))
    except (TypeError, ValueError):
        return None
    return max(0, min(100, number))


def _dimensions(raw) -> list[dict]:
    if not isinstance(raw, list):
        return []
    out = []
    for item in raw[:8]:
        if not isinstance(item, dict):
            continue
        name = _clip(item.get("name") or item.get("key"), 40)
        if not name:
            continue
        out.append({
            "key": _clip(item.get("key"), 20),
            "name": name,
            "score": _score(item.get("score")) or 0,
            "comment": _clip(item.get("comment"), 240),
        })
    return out[:5]


def _issues(raw) -> list[dict]:
    if not isinstance(raw, list):
        return []
    severity_map = {"high": "high", "medium": "medium", "low": "low",
                    "高": "high", "中": "medium", "低": "low"}
    out = []
    for item in raw[:12]:
        if not isinstance(item, dict):
            continue
        title = _clip(item.get("title"), 80)
        if not title:
            continue
        out.append({
            "severity": severity_map.get(str(item.get("severity") or "").lower(), "medium"),
            "title": title,
            "detail": _clip(item.get("detail"), 400),
            "where": _clip(item.get("where"), 120),
        })
    return out


def _fallback_verdict(score: int | None) -> str:
    if score is None:
        return "已完成诊断，请逐条核对下面的建议。"
    if score >= 85:
        return "整体可投，建议只做局部润色。"
    if score >= 70:
        return "有竞争力，先修关键 3-5 处再投。"
    if score >= 55:
        return "需要一次结构性修改，重点补成果和匹配度。"
    return "目前过初筛风险较高，建议先重写核心经历。"


def normalize_result(data: dict, result: dict, max_edits: int) -> dict:
    """在 tailor 的原文核对基础上，补专家评分/维度/问题清单。"""
    base = tailor.normalize_result(data, result, max_edits)
    dimensions = _dimensions(result.get("dimensions"))
    score = _score(result.get("score"))
    if score is None and dimensions:
        score = round(sum(x["score"] for x in dimensions) / len(dimensions))
    verdict = _clip(result.get("verdict"), 120) or _fallback_verdict(score)
    base.update({
        "score": score,
        "verdict": verdict,
        "dimensions": dimensions,
        "issues": _issues(result.get("issues")),
    })
    return base


async def generate(data: dict, jd: str = "", max_edits: int = 10) -> dict:
    if not llm.configured():
        raise ExpertError("还没有配置模型 API。请先在“API 设置”里填写接口地址、Key 和模型。")
    prompt = tailor.build_payload(
        data,
        jd or "（未提供 JD；请按简历本身和目标方向判断，不要假设具体岗位）",
        max_edits,
    )
    result = await llm.chat_json(EXPERT_SYSTEM, prompt)
    if not result:
        raise ExpertError(f"模型调用失败：{llm.last_error or '没有返回可用结果'}")
    try:
        return normalize_result(data, result, max_edits)
    except tailor.TailorError as exc:
        raise ExpertError(f"模型返回的结果无法解析：{exc}") from exc
