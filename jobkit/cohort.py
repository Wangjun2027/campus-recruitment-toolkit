# -*- coding: utf-8 -*-
"""届别与时间窗口：三省校内、非校内爬虫共用的唯一实现。

规则（2026-11-18 用户确定，不要自行改切点）：

    cohort_year  = d.year + (1 if d.month >= 6 else 0)
    window_start = date(cohort_year - 1, 6, 1)
    window_end   = date(cohort_year, 6, 1)
    cohort       = f"{cohort_year}届"

注意：任务清单正文的代码块写的是 `window_start = date(cohort_year, 6, 1)`、
`window_end = date(cohort_year + 1, 6, 1)`，但同一节的验算要求
`2026-05-31 → 2026 届，窗口 2025-06-01 ~ 2026-06-01`；字面公式会让 5 月 31 日的
cutoff 落在未来（当天抓不到任何数据），也与验算冲突。这里以验算为准：
窗口必须包含当天，即“毕业年份往前推 12 个月”。

验算：
    2026-11-18 → 2027 届，窗口 2026-06-01 ~ 2027-06-01
    2027-07-01 → 2028 届，窗口 2027-06-01 ~ 2028-06-01
    2026-05-31 → 2026 届，窗口 2025-06-01 ~ 2026-06-01

边界（写进 README，不静默处理）：
- 6 月 1 日切届：6 月整月的上一届补录会归入下一届，按规则执行，不额外挪切点；
- 日期缺失的记录无法判断届别，调用方应显式处理并计数，不要当成“非本届”静默丢弃。
"""
from __future__ import annotations

import re
from datetime import date, datetime

# 每年 6 月 1 日切届。改这里等于改规则，必须同步 README 与测试。
COHORT_MONTH = 6

_DATE_RE = re.compile(r"(\d{4})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})")


def parse_date(value) -> date | None:
    """把 date / datetime / 常见日期字符串转成 date；无法识别返回 None。

    只接受 `YYYY-MM-DD`、`YYYY/M/D`、`YYYY.M.D`、`YYYY年M月D日`（可带时间），
    以及 Python 原生 date / datetime。非法日期（如 2026-02-30）返回 None，不抛异常。
    """
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value or "").strip()
    if not text:
        return None
    match = _DATE_RE.search(text)
    if not match:
        return None
    try:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None


def cohort_year_of(value) -> int | None:
    """日期所属届别的年份（2026-11-18 → 2027）；无法识别返回 None。"""
    day = parse_date(value)
    if day is None:
        return None
    return day.year + (1 if day.month >= COHORT_MONTH else 0)


def cohort_of(value) -> str:
    """日期所属届别（如 `2027届`）；无法识别返回空字符串。"""
    year = cohort_year_of(value)
    return f"{year}届" if year else ""


def cohort_window(today=None) -> tuple[date, date, str]:
    """返回 (window_start, window_end, cohort)，左闭右开。

    `today` 可传 date / datetime / 日期字符串；默认取本机当天。
    """
    day = parse_date(today) or date.today()
    year = day.year + (1 if day.month >= COHORT_MONTH else 0)
    return date(year - 1, COHORT_MONTH, 1), date(year, COHORT_MONTH, 1), f"{year}届"


def cutoff_of(today=None) -> str:
    """窗口起点（ISO 字符串），爬虫的发布时间下限。"""
    return cohort_window(today)[0].isoformat()


def window_days(today=None) -> int:
    """窗口天数（含闰年时可能为 366）。"""
    start, end, _ = cohort_window(today)
    return (end - start).days


def in_cohort(value, today=None) -> bool:
    """日期是否落在当前届别窗口内（左闭右开）。"""
    day = parse_date(value)
    if day is None:
        return False
    start, end, _ = cohort_window(today)
    return start <= day < end


# ------------------------------------------------------------------ 招聘届别（与发布日期届别分开）
#
# `cohort_of()` 只回答“这条信息是哪天发布的”，不能回答“它招哪一届”。
# 招聘页面混着 2026 届补录、2027 届校招、社招和完全没写届别的岗位；
# 下面这组函数优先从标题/正文/岗位字段找**明确写法**，找不到就按发布日期所属届别兜底，
# 不把“未标注”丢掉，也不拿当前届别硬套。

_YEAR_DEGREE_RE = re.compile(r"(?<!\d)(20\d\d)\s*届")
_YEAR_CAMPUS_RE = re.compile(
    r"(?<!\d)(20\d\d)\s*年\s*(?:应届|校园招聘|校园|校招|毕业生|秋招|春招)")
_SHORT_DEGREE_RE = re.compile(r"(?<!\d)(2[3-9])\s*届")
_SOCIAL_RE = re.compile(
    r"社会招聘|社招|往届生|往届|应往届不限|不限届|不限应届|有相关工作经验")


def _scan_recruit_text(text: str) -> tuple[set[int], bool]:
    """从一段文字里找招聘年份和社招标记；只认明确写法。"""
    text = str(text or "")
    years = {int(m.group(1)) for m in _YEAR_DEGREE_RE.finditer(text)}
    years |= {int(m.group(1)) for m in _YEAR_CAMPUS_RE.finditer(text)}
    years |= {2000 + int(m.group(1)) for m in _SHORT_DEGREE_RE.finditer(text)}
    return years, bool(_SOCIAL_RE.search(text))


def recruit_cohort_of(title: str = "", body: str = "", extra: str = "",
                      current: str = "", published: str = "") -> dict:
    """判断一条招聘信息招哪一届，返回 `recruit_cohort/cohort_basis/cohort_conflict`。

    优先级：标题 > 正文 > 岗位字段；只认 `2027届`、`2027年校园招聘`、
    `面向2027届`、`27届` 这类明确写法。
    标题/正文/岗位都没有明确届别时，按**发布日期**所属届别兜底（`basis=发布日期`），
    而不是留空或拿当前届别硬套。同一段里同时出现当前届和其它届时记
    `cohort_conflict=True`，但仍按当前届返回，供排查数据质量。
    """
    current = current or cohort_window(date.today())[2]
    current_year = int(current.rstrip("届")) if current.endswith("届") else 0

    scanned = []
    for basis, text in (("标题", title), ("正文", body), ("岗位", extra)):
        years, social = _scan_recruit_text(text)
        scanned.append((basis, years, social))
    all_years = set().union(*(years for _, years, _ in scanned))

    for basis, years, social in scanned:
        if years:
            if current_year and current_year in years:
                return {"recruit_cohort": current, "cohort_basis": basis,
                        "cohort_conflict": bool(all_years - {current_year})}
            return {"recruit_cohort": f"{max(years)}届", "cohort_basis": basis,
                    "cohort_conflict": len(all_years) > 1}
        if social:
            return {"recruit_cohort": "社招/不限", "cohort_basis": basis,
                    "cohort_conflict": False}

    fallback = cohort_of(published) or current
    return {"recruit_cohort": fallback,
            "cohort_basis": "发布日期" if cohort_of(published) else "当前届别",
            "cohort_conflict": False}


def recruit_cohort_of_record(record: dict, current: str = "") -> dict:
    """对 crawler 的一条公告记录做招聘届别判断，岗位字段也参与扫描。"""
    jobs = record.get("jobs") or []
    extra = " ".join(
        str(part or "")
        for job in jobs
        for part in (job.get("title"), job.get("descript"), job.get("require"))
    )
    return recruit_cohort_of(
        record.get("title") or "", record.get("body") or "", extra,
        current=current, published=record.get("date") or record.get("publish_date") or "")
