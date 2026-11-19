"""按目标 JD 生成简历定制方案。

只产出“逐条 diff”，不直接改库；应用由 /api/tailor/apply 在用户确认后完成，
并先落一份版本快照。模型只能改写简历里已有的文字，服务端会逐条核对原文，
对不上或越界的建议直接丢弃。
"""
from __future__ import annotations

import copy
import json
import re

from . import llm

TAILOR_SYSTEM = """你是中文简历定制编辑。目标是把给定简历改写得更贴合目标 JD，但绝不编造。
铁律：
1. 只能使用【简历】里已经存在的事实。禁止新增公司、学校、项目、时间、数字、技能、证书、奖项、职责。
2. 可以改写措辞、调整语序、合并同义表达、删去与目标岗位无关的枝节；不能改变事实。
3. 每条建议必须给出 evidence：从简历原文里摘一段连续文字作为依据，不能凭空写。
4. JD 要求但简历没有证据的，不要硬写进 proposed；写进 gaps，并把对应建议的 needs_proof 设为 true。
5. 不改姓名、电话、邮箱、教育时间等身份事实；只改 sections 里的 header / meta / bullet / text。
6. 不改章节标题，不新增章节，不删除条目；只输出能落到现有字段上的建议。
7. 每条 proposed 控制在 80 字以内，必须和 original 不同；原文没提到的工具、指标、规模不要加。
输出严格 JSON：
{
 "summary": "两句话说明这份简历针对该 JD 的主要调整方向",
 "keyword_coverage": [{"term": "JD 关键词", "hit": true, "where": "简历里的证据；没命中就留空"}],
 "gaps": ["JD 有要求但简历没有证据的点"],
 "edits": [{
   "id": "e1",
   "section_id": "章节 id，必须来自简历",
   "entry_index": 0,
   "field": "bullet|header|meta|text",
   "bullet_index": 0,
   "original": "简历里的原文",
   "proposed": "改写后的文字；needs_proof 为 true 时留空",
   "reason": "为什么这样改更贴合 JD",
   "evidence": "简历原文中的依据",
   "risk": "可能的风险或需要用户确认的地方",
   "needs_proof": false
 }]
}
只输出 JSON，不要解释。"""


class TailorError(Exception):
    """模型调用失败或返回不可用。"""


def _clip(value, length: int) -> str:
    text = str(value or "").strip()
    return text[:length]


def build_payload(data: dict, jd: str, max_edits: int) -> str:
    """把结构化简历压成模型能稳定引用的紧凑 JSON。"""
    basics = data.get("basics") or {}
    basic_fields = [
        "name", "headline", "phone", "email", "city", "degree", "graduation",
        "major", "intent_role", "intent_city", "intent_salary", "intent_available",
    ]
    basics_out = {k: _clip(basics.get(k), 120) for k in basic_fields if basics.get(k)}
    if basics.get("links"):
        basics_out["links"] = [_clip(x, 160) for x in basics.get("links", [])[:6]]
    sections_out = []
    for section in (data.get("sections") or [])[:24]:
        if section.get("hidden"):
            continue
        title = _clip(section.get("title"), 40)
        sid = _clip(section.get("id"), 80)
        if not sid:
            continue
        if section.get("type") == "text":
            sections_out.append({
                "section_id": sid,
                "title": title,
                "type": "text",
                "text": _clip(section.get("text"), 1200),
            })
            continue
        entries_out = []
        for index, entry in enumerate((section.get("entries") or [])[:16]):
            entries_out.append({
                "entry_index": index,
                "header": _clip(entry.get("header"), 160),
                "meta": _clip(entry.get("meta"), 120),
                "bullets": [_clip(x, 300) for x in (entry.get("bullets") or [])[:12]],
            })
        sections_out.append({
            "section_id": sid,
            "title": title,
            "type": "entries",
            "entries": entries_out,
        })
    payload = {
        "basics": basics_out,
        "sections": sections_out,
    }
    return (
        f"【简历】\n{json.dumps(payload, ensure_ascii=False)}\n\n"
        f"【目标 JD】\n{_clip(jd, 4000)}\n\n"
        f"最多输出 {max_edits} 条建议。"
    )


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", str(text or ""))


def _section(data: dict, section_id: str) -> dict | None:
    return next((s for s in (data.get("sections") or []) if s.get("id") == section_id), None)


def _target(data: dict, edit: dict) -> tuple[dict, dict, str, str]:
    """返回 (section, entry, field, 当前文本)；不合法抛 ValueError。"""
    section = _section(data, str(edit.get("section_id") or ""))
    if not section:
        raise ValueError("章节不存在")
    field = str(edit.get("field") or "bullet")
    if field not in {"bullet", "header", "meta", "text"}:
        raise ValueError("字段类型不支持")
    if field == "text":
        if section.get("type") != "text":
            raise ValueError("该章节不是整段文本")
        return section, {}, field, str(section.get("text") or "")
    if section.get("type") != "entries":
        raise ValueError("该章节不是条目型")
    try:
        index = int(edit.get("entry_index"))
    except (TypeError, ValueError):
        raise ValueError("条目序号不合法") from None
    entries = section.get("entries") or []
    if not (0 <= index < len(entries)):
        raise ValueError("条目不合法")
    entry = entries[index]
    if field == "header":
        return section, entry, field, str(entry.get("header") or "")
    if field == "meta":
        return section, entry, field, str(entry.get("meta") or "")
    try:
        bullet_index = int(edit.get("bullet_index"))
    except (TypeError, ValueError):
        raise ValueError("要点序号不合法") from None
    bullets = entry.get("bullets") or []
    if not (0 <= bullet_index < len(bullets)):
        raise ValueError("要点不合法")
    return section, entry, field, str(bullets[bullet_index] or "")


def _where(data: dict, edit: dict) -> tuple[str, str]:
    section = _section(data, str(edit.get("section_id") or "")) or {}
    title = _clip(section.get("title"), 60)
    try:
        entry = (section.get("entries") or [])[int(edit.get("entry_index"))]
        header = _clip(entry.get("header"), 80)
    except (TypeError, ValueError, IndexError):
        header = ""
    return title, header


def normalize_result(data: dict, result: dict, max_edits: int) -> dict:
    """只保留能落到真实字段、原文对得上的建议；其余计入 rejected。"""
    if not isinstance(result, dict):
        raise TailorError("模型返回的不是 JSON 对象")
    raw_edits = result.get("edits")
    if not isinstance(raw_edits, list):
        raw_edits = []
    edits = []
    rejected = 0
    for raw in raw_edits[: max(1, min(20, max_edits))]:
        if not isinstance(raw, dict):
            rejected += 1
            continue
        try:
            section, entry, field, current = _target(data, raw)
        except ValueError:
            rejected += 1
            continue
        original = _clip(raw.get("original"), 1200)
        proposed = _clip(raw.get("proposed"), 1200)
        needs_proof = bool(raw.get("needs_proof"))
        if not original or _norm(original) != _norm(current):
            rejected += 1
            continue
        if needs_proof:
            proposed = ""
        elif not proposed:
            rejected += 1
            continue
        elif len(proposed) > 160:
            rejected += 1
            continue
        elif _norm(proposed) == _norm(current):
            rejected += 1
            continue
        title, header = _where(data, raw)
        edits.append({
            "id": f"e{len(edits) + 1}",
            "section_id": section.get("id"),
            "section_title": title,
            "entry_index": None if field == "text" else int(raw.get("entry_index")),
            "entry_header": header,
            "field": field,
            "bullet_index": int(raw.get("bullet_index")) if field == "bullet" else None,
            "original": original,
            "proposed": proposed,
            "reason": _clip(raw.get("reason"), 300),
            "evidence": _clip(raw.get("evidence"), 300),
            "risk": _clip(raw.get("risk"), 200),
            "needs_proof": needs_proof,
        })
    coverage = result.get("keyword_coverage")
    if not isinstance(coverage, list):
        coverage = []
    coverage = [
        {"term": _clip(x.get("term"), 60), "hit": bool(x.get("hit")), "where": _clip(x.get("where"), 160)}
        for x in coverage[:20] if isinstance(x, dict) and _clip(x.get("term"), 60)
    ]
    gaps = result.get("gaps")
    if not isinstance(gaps, list):
        gaps = []
    gaps = [_clip(x, 180) for x in gaps[:12] if _clip(x, 180)]
    summary = _clip(result.get("summary"), 500) or "模型没有给出整体说明，请逐条核对下面的建议。"
    return {
        "mode": "llm",
        "model": llm.MODEL,
        "summary": summary,
        "keyword_coverage": coverage,
        "gaps": gaps,
        "edits": edits,
        "rejected": rejected,
    }


async def generate(data: dict, jd: str, max_edits: int = 12) -> dict:
    if not llm.configured():
        raise TailorError("还没有配置模型 API。请先在“API 设置”里填写接口地址、Key 和模型。")
    prompt = build_payload(data, jd, max_edits)
    result = await llm.chat_json(TAILOR_SYSTEM, prompt)
    if not result:
        raise TailorError(f"模型调用失败：{llm.last_error or '没有返回可用结果'}")
    return normalize_result(data, result, max_edits)


def apply_edits(data: dict, edits: list[dict]) -> tuple[dict, int]:
    """在副本上应用用户勾选的替换；任何一条对不上就整体拒绝。"""
    if not isinstance(edits, list) or not edits:
        raise ValueError("没有可应用的修改")
    if len(edits) > 30:
        raise ValueError("一次最多应用 30 条修改")
    new_data = copy.deepcopy(data)
    applied = 0
    for raw in edits:
        if not isinstance(raw, dict) or raw.get("needs_proof"):
            raise ValueError("包含需要补材料、不能直接应用的条目")
        section, entry, field, current = _target(new_data, raw)
        original = str(raw.get("original") or "")
        proposed = str(raw.get("proposed") or "").strip()
        if not original or _norm(original) != _norm(current):
            raise ValueError("简历内容已变化，这条建议的原文对不上；请重新生成方案")
        if not proposed:
            raise ValueError("改写内容为空")
        if len(proposed) > 160:
            raise ValueError("改写内容超过 160 字")
        if field == "text":
            section["text"] = proposed
        elif field == "header":
            entry["header"] = proposed
        elif field == "meta":
            entry["meta"] = proposed
        else:
            entry["bullets"][int(raw.get("bullet_index"))] = proposed
        applied += 1
    return new_data, applied
