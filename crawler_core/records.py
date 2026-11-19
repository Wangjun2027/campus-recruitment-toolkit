# -*- coding: utf-8 -*-
"""纯记录处理层：时间窗口、标题清洗、原始条目标准化。

这一层不依赖 Playwright，也不依赖 crawler 的浏览器状态，便于离线测试。
"""

import html
import re
from datetime import datetime, timedelta
from urllib.parse import urljoin

from config import MAX_DAYS_FUTURE

TODAY = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
CUTOFF = TODAY
MAX_DATE = TODAY + timedelta(days=MAX_DAYS_FUTURE)

# 只剥离“事件类型”尾词，不再剥「校园招聘 / 招聘 / 秋招 / 春招」这类内容词。
# 原因：剥离“校园招聘”会得到半截标题（剧星传媒2026年校园招聘 → 剧星传媒2026年）。
SUFFIX_WORDS = [
    "空中双选会", "线下双选会", "线上双选会", "校园双选会", "供需见面会",
    "专场宣讲会", "空中宣讲会", "校园宣讲会", "线上宣讲会", "云宣讲会",
    "专场招聘会", "校园招聘会", "双选会", "宣讲会", "招聘会",
]
BRACKET_TAGS = ("线上", "专场", "研究生", "硕士", "博士", "校外", "空中")
# 页面表单的占位文字，不该当成地点写进数据（例：华科列表里的“请选择”）
PLACEHOLDER_LOC = {"请选择", "暂无", "无", "-", "—"}
# 卡片上的通用 UI 词，不是企业名
JUNK_NAMES = {"招聘", "宣讲", "双选", "详情", "更多", "查看", "报名", "职位", "首页", "登录",
              "周一", "周二", "周三", "周四", "周五", "周六", "周日",
              "星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"}


def _norm_time(raw):
    """把 9:5 / 09:30 / 14:00-16:00 归一成 HH:MM；24:00、25:70 这类非法值返回空。"""
    m = re.match(r"^\s*(\d{1,2}):(\d{2})", raw or "")
    if not m:
        return ""
    hh, mi = int(m.group(1)), int(m.group(2))
    if not (0 <= hh <= 23 and 0 <= mi <= 59):
        return ""
    return f"{hh:02d}:{mi:02d}"


def clean_name(raw):
    """清理企业名：提取【】标签、去日期前缀和尾部冗余词，循环剥离直到稳定。"""
    tags = []
    name = raw
    for m in re.finditer(r"【([^】]+)】", name):
        t = m.group(1).strip()
        if t in BRACKET_TAGS and t not in tags:
            tags.append(t)
    name = re.sub(r"【[^】]*】", "", name).strip()
    name = re.sub(r"^\d{1,2}[月/\-]\d{1,2}[日]?\s*", "", name).strip()
    name = re.sub(r"\d{4}[-年]\d{1,2}[-月]\d{1,2}[日]?\s*", "", name).strip()

    prev = None
    while prev != name:
        prev = name
        for w in SUFFIX_WORDS:
            if name.endswith(w):
                name = name[: -len(w)].strip()
                break
        # 尾部年份 / 届次残留（含“2026年”“2027届”“第3届”），(?<!\d) 防止把 2027 截成 20
        name = re.sub(r"[\s\-_·|（(]*(?<!\d)(?:(?:19|20)\d{2}\s*(?:年|届)?|第?\d{1,2}\s*届)[)）]?\s*$",
                      "", name).strip()
        # 尾部悬空的季节/场次修饰词
        for w in ("年秋季", "年春季", "秋季", "春季", "秋招", "春招", "空宣",
                  "空中", "线上", "线下", "专场", "校园"):
            if name.endswith(w) and len(name) - len(w) >= 3:
                name = name[: -len(w)].strip()
                break
        name = re.sub(r"[\s丨丨|·—\-：:，,、]+$", "", name).strip()
    name = re.sub(r"\s+", " ", name).strip()
    return name, tags


def guess_year(mm, dd):
    """根据月日猜测年份（跨年处理，45 天回看窗口）。"""
    lo = CUTOFF - timedelta(days=45)
    try:
        d = datetime(TODAY.year, mm, dd)
        if d >= lo:
            return TODAY.year
    except ValueError:
        pass
    return TODAY.year + 1


def parse_records(raw_items, school):
    """把原始提取项转成标准记录，做归属、日期、地点过滤。"""
    results = []
    short = school["name"].replace("(双选会)", "").strip()

    for item in raw_items:
        raw_name = html.unescape(item.get("name", "") or "").strip()
        # 原来要求 >=4 字，会把“华为 / 京东 / 小米”这类两字企业整条丢掉。
        if not raw_name or len(raw_name) < 2:
            continue

        name, tags = clean_name(raw_name)
        if len(name) < 2:
            fallback = re.sub(r"【[^】]*】", "", raw_name).strip()
            name, tags = clean_name(fallback)
        if not name or name in JUNK_NAMES or not re.search(r"[\u4e00-\u9fa5A-Za-z]", name):
            continue

        md = (item.get("md", "") or "").strip()
        tm = (item.get("tm", "") or "").strip()
        box = item.get("box", "") or ""
        loc = html.unescape(item.get("loc", "") or "").strip()
        if loc in PLACEHOLDER_LOC:
            loc = ""
        host = html.unescape(item.get("host", "") or "").strip()

        # 引擎直接给出活动类型时（才立方、华科等“宣讲会+双选会”同页的来源），以引擎为准；
        # 没有显式类型时才按来源名判断，避免同一来源里的双选会被误标成宣讲会。
        explicit_kind = (item.get("kind") or "").strip()

        # 双选会归属过滤：
        # 1) 有主办方：本校名出现在主办方，或“云校招”巡回场且标题/地点带本校名；
        # 2) 无主办方（teachin 独立站等）：标题或地点必须含本校名，否则视为外校场次剔除。
        if "双选会" in school["name"] and not explicit_kind:
            if host:
                own = short in host
                if not own and host.strip() == "云校招":
                    own = short in raw_name or short in loc
            else:
                own = short in raw_name or short in loc
            if not own:
                continue

        dt = None
        date_str = ""
        time_str = ""

        # 引擎给出完整 YYYY-MM-DD 时直接使用，不按 MM/DD 猜年份（跨年更稳）
        ymd = (item.get("ymd") or "").strip()
        if ymd:
            m = re.match(r"(\d{4})-(\d{1,2})-(\d{1,2})", ymd)
            if m:
                try:
                    dt = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
                    date_str = f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
                except ValueError:
                    dt = None

        if not dt and md:
            parts = md.split("/")
            if len(parts) == 2:
                try:
                    mm, dd = int(parts[0]), int(parts[1])
                    year = guess_year(mm, dd)
                    dt = datetime(year, mm, dd)
                    date_str = f"{year}-{mm:02d}-{dd:02d}"
                except ValueError:
                    pass

        if not dt:
            m = re.search(r"(\d{4})[-年/](\d{1,2})[-月/](\d{1,2})", box)
            if m:
                try:
                    dt = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
                    date_str = f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
                except ValueError:
                    pass

        if not dt or dt < CUTOFF or dt > MAX_DATE:
            continue

        if tm and re.match(r"^\d{1,2}:\d{2}", tm):
            time_str = _norm_time(tm)
        if not time_str:
            tm_m = re.search(r"(\d{1,2}:\d{2})", box)
            if tm_m:
                time_str = _norm_time(tm_m.group(1))

        if not loc:
            for line in box.split("\n"):
                line = line.strip()
                if not line or name in line:
                    continue
                if any(k in line for k in ("校区", "厅", "楼", "馆", "教室", "报告厅", "礼堂",
                                            "活动中心", "腾讯会议", "ZOOM", "zoom")):
                    loc = line[:60]
                    break

        # 当天已结束场次剔除：只按日期截断会把“今天上午已开完”的场次继续挂在列表上
        if time_str and dt.date() == datetime.now().date():
            try:
                hh, mi = time_str.split(":")
                start = dt.replace(hour=int(hh), minute=int(mi))
                if start < datetime.now() - timedelta(minutes=30):
                    continue
            except ValueError:
                pass

        # 线上识别：地点或卡片文本含线上/空中宣讲/云宣讲，补线上标签
        online_text = f"{loc} {box}"
        if re.search(r"线上|空中宣讲|云宣讲|空中宣讲会", online_text) and "线上" not in tags:
            tags.append("线上")
        if "专场" in raw_name and "专场" not in tags:
            tags.append("专场")

        href = html.unescape((item.get("href", "") or "").strip())
        if href:
            # 相对链接正确拼到站点根；javascript: / mailto: 这类非网页链接直接丢弃
            href = urljoin(school["base"].rstrip("/") + "/", href)
            if not href.startswith(("http://", "https://")):
                href = ""

        kind = explicit_kind or ("双选会" if "双选会" in school["name"] else "宣讲会")

        results.append({
            "name": name,
            "date": date_str,
            "time": time_str,
            "loc": loc,
            "tags": tags,
            "kind": kind,
            "source": school["name"],
            "url": href,
        })

    return results
