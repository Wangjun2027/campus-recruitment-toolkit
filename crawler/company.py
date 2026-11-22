# -*- coding: utf-8 -*-
"""企业名清洗与主体推断（非校内招聘公告标题）。

从 ``crawl.py`` 原样抽出：纯函数、无 IO、无网络，可独立单测。
规则与 ``简历工作台/app/textnorm.py`` 同源，改动时两侧都要过同一批样例
（见 ``tests/test_company.py::TestTextnormContract``）。
"""
from __future__ import annotations

import re

# ---------------------------------------------------------------- 企业名清洗
# 招聘公告标题常把口号带进"企业名"： “青春有诺，磷动未来”昆明川金诺化工股份有限公司、
# 梦想引擎 驱动未来—东风康明斯发动机有限公司2027届校园招聘……
# 规则与简历工作台 app/textnorm.py 一致：只剥成对引号/【标签】、分隔符两侧明显不是企业名的一侧、
# 结尾的招聘话术；靠法定后缀判断，拿不准就保留原文。
_COMPANY_SUFFIX = (
    "股份有限公司", "有限责任公司", "有限公司", "集团公司", "公司", "集团",
    "银行", "分行", "支行", "医院", "大学", "学院", "学校", "中学", "小学",
    "研究院", "研究所", "设计院", "事务所", "中心", "事业部", "委员会",
    "办公室", "管理局", "局", "厂", "店", "馆", "社", "基地", "农场", "林场",
    "牧场", "矿", "台", "站", "股份", "控股",
)
_QUOTE_RE = re.compile(r'^[\u201c"「『][^」』\u201d"]{1,60}[\u201d"」』]\s*(?:[—–\-·|｜:：]\s*)?')
_TAG_RE = re.compile(r"^【[^】]{1,20}】\s*")
_LABEL_RE = re.compile(
    r"^[（(](?:国企|央企|上市|世界500强|中国500强|500强|线下|线上|宣讲会|双选会|"
    r"校招|秋招|春招|社招|内推|直招|急招|诚聘)[）)]\s*(?:[—–\-·|｜:：]\s*)?"
)
_LEAD_WORD_RE = re.compile(
    r"^(?:宣讲会|双选会|校招|秋招|春招|社招|内推|急招|诚聘|直招|专场招聘)\s*[·:：\-—|｜]\s*"
)
_LEAD_YEAR_RE = re.compile(r"^(?:20\d{2}|2\d)\s*届\s*(?:校园招聘|校招|秋招|春招)?\s*")
_SEP_RE = re.compile(r"[|｜—–\-·:：]")
_TAIL_RE = re.compile(
    r"\s*(?:[（(][^）)]{1,20}[）)])?\s*(?:20\d{2}|2\d)\s*届?\s*年?\s*"
    r"(?:春季|秋季|春|秋)?\s*"
    r"(?:校园招聘|招聘宣讲|宣讲会|专场招聘|招聘公告|招聘简章|招聘信息|双选会|空中宣讲会|校招|秋招|春招|社招)"
    r"(?:\s*[\u4e00-\u9fa5]{0,8}专场)?"
    r"(?:\s*[（(][^）)]{1,20}[）)])?"
    r"(?:\s*[-—–·:：|｜]\s*[^|｜]{0,20})?\s*[!！。.]*$"
)
_TAIL_WORD_RE = re.compile(
    r"\s*(?:校园招聘|招聘宣讲|宣讲会|专场招聘|招聘公告|招聘简章|招聘信息|双选会|空中宣讲会|"
    r"校招|秋招|春招|社招|招聘|诚聘|急聘|急招|直招|内推)\s*[!！。.]*$"
)
_TAIL_PAREN_RE = re.compile(
    r"\s*[（(](?:[^）)]{0,30}?(?:招聘|校招|秋招|春招|宣讲|双选|届|应届|不限专业|专业不限|"
    r"人数|薪资|待遇|福利|五险一金|包吃|包住|急招|直招|内推)[^）)]{0,30}|(?:各|共)?\d+\s*人)[）)]"
    r"\s*[!！。.]*$"
)
_NOISE_WORDS = ("同行", "梦想", "未来", "青春", "启航", "远航", "筑梦", "追梦",
                "共赢", "携手", "遇见", "选择", "加入", "招聘", "宣讲", "校招",
                "秋招", "春招", "专场", "国企", "央企", "上市", "500强")


def _looks_like_slogan(text: str) -> bool:
    return any(word in text for word in _NOISE_WORDS) or text.endswith(("！", "!"))


def _strip_recruit_tail(text: str) -> str:
    out = text
    while True:
        new = _TAIL_RE.sub("", out).strip()
        if new == out:
            candidate = _TAIL_WORD_RE.sub("", out).strip()
            if candidate != out and _looks_like_company(candidate):
                new = candidate
        if new == out:
            candidate = _TAIL_PAREN_RE.sub("", out).strip()
            if candidate != out and _looks_like_company(candidate):
                new = candidate
        if new == out or not new:
            return out.strip()
        out = new


def _looks_like_company(text: str) -> bool:
    return any(text.endswith(suffix) for suffix in _COMPANY_SUFFIX)


def clean_company(name: str, school: str = "") -> str:
    """去掉企业名前的口号/标签和结尾的“20XX届校园招聘”等话术；不确定时原文返回。"""
    original = str(name or "").strip()
    text = _QUOTE_RE.sub("", original)
    text = _TAG_RE.sub("", text)
    text = _LABEL_RE.sub("", text)
    text = _LEAD_WORD_RE.sub("", text)
    text = _LEAD_YEAR_RE.sub("", text)
    text = text.lstrip(" -—–·|｜:：")
    school = str(school or "").strip()
    if school and ("&" in text or "＆" in text):
        parts = [p.strip() for p in re.split(r"[&＆]", text) if p.strip()]
        kept = [p for p in parts if p != school]
        if kept and len(kept) < len(parts):
            text = kept[0] if len(kept) == 1 else "、".join(kept)
    match = _SEP_RE.search(text)
    if match and match.start() <= 20:
        left = text[: match.start()].strip()
        right = text[match.end():].strip()
        if left and right:
            right_clean = _strip_recruit_tail(right)
            if _looks_like_company(left):
                text = left
            elif _looks_like_company(right_clean):
                text = right
            elif _looks_like_slogan(left) and len(right_clean) >= 3:
                text = right
    text = _strip_recruit_tail(text).strip(" -—–·|｜:：,，;；!！。.")
    return text or original


# 非校内公告里混进来的双选会/招聘活动/对接会/邀请函，不是企业岗位公告。
# 这些标题没有单一企业主体，也不能从正文稳定解析出岗位；在抓取和合并时直接剔除。
FAIR_TITLE_RE = re.compile(
    r"双选会|千企百校|专场活动|活动公告|学生邀请函|邀请函|"
    r"巡回招聘会|大型招聘会|专场招聘会|人才供需.*招聘会|"
    r"招聘会.*(?:站|专场)|洽谈会|对接会|组团引才|精准对接会|"
    r"招聘会--|云端招聘会|联合举办.*招聘会|招聘会"
)


def is_fair_notice(ev) -> bool:
    """判断公告是不是双选会/招聘活动，而不是单一企业的招聘公告。

    除了公告标题，也检查岗位标题：有些站点会把活动标题截断成公告标题，
    真正的“云端招聘会/招聘会”只出现在 jobs[].title 里。
    """
    ev = ev or {}
    titles = [str(ev.get("title") or "")]
    titles.extend(str(j.get("title") or "") for j in (ev.get("jobs") or []))
    return any(FAIR_TITLE_RE.search(t) for t in titles)


# 部分学校（尤其华科）的岗位表没有“招聘单位”列，公告标题里有单一企业名。
# 只在能确定是单一主体时回填；招聘会、汇总公告、多企业列表一律保留空值。
_INFER_SUFFIX = (
    "股份有限公司", "有限责任公司", "有限公司", "集团公司", "集团", "公司",
    "银行", "分行", "支行", "医院", "大学", "学院", "学校", "分校",
    "研究院", "研究所", "设计院", "事务所", "科学院", "联合社",
)
_INFER_NOISE = (
    "招聘", "宣讲", "双选", "名企", "名校", "高校", "人才", "活动", "汇总",
    "专场", "公告", "启事", "简章", "岗位", "工程师", "技术岗", "产品岗",
    "管理培训", "求职", "就业", "实习", "校招", "秋招", "春招", "公开",
    "专项", "系列", "预告", "补录", "教师", "计划",
)
_INFER_LEAD = (
    "国防军工", "央企", "国企", "上市", "世界500强", "中国500强", "500强",
    "名企", "名校", "事业单位", "国有企业",
)
_INFER_GENERIC = ("秋季", "春季", "秋", "春", "届", "校园", "全球", "中国", "单位", "公司", "集团", "招聘", "公告", "活动", "计划")
_INFER_QUOTE = re.compile(r'^[\u201c\"「『][^」』\u201d\"]{1,100}[\u201d\"」』]\s*(?:[—–\-·|｜:：]\s*)?')
_INFER_TAG = re.compile(r"^【[^】]{1,40}】\s*")
_INFER_APPLICANTS = re.compile(r"^\d+\s*人\s*[！!，,：:\s]*")
_INFER_YEAR4 = re.compile(r"20\d{2}")
_INFER_YEAR2 = re.compile(r"(?<!\d)(2[0-9])\s*届")
_INFER_RECRUIT = re.compile(
    r"(?:校园招聘|校招|招聘宣讲|宣讲会|专场招聘|招聘公告|招聘简章|招聘信息|"
    r"双选会|空中宣讲会|秋招|春招|社招|招聘|招贤|诚聘|急聘)"
)
_INFER_TAIL = re.compile(r"\s*(?:20\d{2}|2\d)\s*届?\s*年?\s*(?:春季|秋季|春|秋)?\s*$")
_INFER_MONTH = re.compile(r"\d{1,2}\s*月")


def _strip_inferred_lead(text: str) -> str:
    text = str(text or "").strip()
    text = _INFER_QUOTE.sub("", text).lstrip("\"“”「」『』 ")
    text = _INFER_TAG.sub("", text)
    text = _INFER_APPLICANTS.sub("", text)
    for word in _INFER_LEAD:
        if text.startswith(word):
            text = text[len(word):].lstrip(" -—–·|｜:：")
    return text.strip()


def _strip_inferred_prefix(text: str) -> str:
    text = re.split(r"[—–]", text)[-1]
    text = _INFER_QUOTE.sub("", text.strip()).lstrip("\"“”「」『』 ")
    text = re.sub(r"^[\s【\[\]】]+", "", text)
    # 口号和主体用空格隔开时取最后一段；企业名内部一般没有空格
    if " " in text:
        text = text.split()[-1]
    text = _INFER_TAIL.sub("", text)
    text = _INFER_MONTH.sub("", text)
    return text.strip(" ，,、;；。.!！·-—–|｜:：\"“”「」『』【】")


def _valid_inferred_company(text: str) -> bool:
    text = (text or "").strip(" ，,、;；。.!！·-—–|｜:：\"“”「」『』【】")
    if not 2 <= len(text) <= 45:
        return False
    if text in _INFER_GENERIC or text.isdigit():
        return False
    if any(word in text for word in _INFER_NOISE):
        return False
    if any(ch in text for ch in ("、", "，", ",", "；", ";", "/")):
        return False
    if text.endswith(("市", "州", "区", "县", "届", "月", "季")):
        return False
    return True


def infer_company_from_title(title: str) -> str:
    """从公告标题中提取单一企业名；不确定或像招聘会/汇总时返回空字符串。"""
    text = _strip_inferred_lead(title)
    if is_fair_notice({"title": text}):
        return ""

    # 先找法定后缀；标题里出现“XX有限公司”“XX医院”等主体时，取到后缀为止
    end = 0
    for suffix in _INFER_SUFFIX:
        pos = text.rfind(suffix)
        if pos >= 0 and pos + len(suffix) > end:
            end = pos + len(suffix)
    if end:
        while end < len(text) and text[end] in "）)】」』":
            end += 1
        company = _strip_inferred_prefix(text[:end])
        if _valid_inferred_company(company):
            return company

    # 没有法定后缀时，只在“品牌 + 年份/招聘话术”边界清楚时回填
    base = _strip_inferred_lead(re.split(r"[—–]", text)[-1])
    for year_re in (_INFER_YEAR4, _INFER_YEAR2):
        match = year_re.search(base)
        if not match:
            continue
        before = _strip_inferred_prefix(base[: match.start()])
        if _valid_inferred_company(before):
            return before
        # “XX招聘简章（2027届校招）”这类年份在招聘话术后面的标题
        recruit_before = _INFER_RECRUIT.search(base[: match.start()])
        if recruit_before:
            company = _strip_inferred_prefix(base[: recruit_before.start()])
            if _valid_inferred_company(company):
                return company
        rest = re.sub(
            r"\s*届?\s*年?\s*(?:春季|秋季|春|秋)?\s*", "",
            base[match.end():], count=1,
        )
        recruit_after = _INFER_RECRUIT.search(rest)
        if recruit_after:
            company = _strip_inferred_prefix(rest[: recruit_after.start()])
            if _valid_inferred_company(company):
                return company
        return ""

    recruit = _INFER_RECRUIT.search(base)
    if recruit:
        if _INFER_MONTH.search(base[: recruit.start()]):
            return ""
        company = _strip_inferred_prefix(base[: recruit.start()])
        if _valid_inferred_company(company):
            return company
    return ""
