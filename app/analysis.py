"""JD 对齐分析与改写建议。规则模式不依赖大模型，配置 key 后自动升级为模型模式。"""
from __future__ import annotations

import re
import uuid
from functools import lru_cache

from . import llm
from .parsing import CITIES, WEAK_VERBS, plain_text
from .textnorm import strip_bullet


def _live_sections(data: dict) -> list[dict]:
    """只把用户勾选纳入的章节用于分析，排除在排版总览里隐藏的章节。"""
    return [sec for sec in (data.get("sections") or []) if not sec.get("hidden")]

# 词表用于“没有大模型时也能算出匹配度”。中文按包含匹配，英文按词边界匹配。
TERMS: dict[str, tuple[str, ...]] = {
    "编程语言": ("python", "java", "javascript", "typescript", "go", "c++", "c#", "php", "rust", "kotlin", "swift", "scala", "r语言"),
    "数据/存储": ("sql", "mysql", "postgresql", "oracle", "redis", "mongodb", "hive", "spark", "flink", "etl", "数据仓库"),
    "工程/运维": ("linux", "docker", "kubernetes", "git", "ci/cd", "nginx", "微服务", "spring", "spring boot", "django", "flask", "fastapi", "react", "vue", "node.js"),
    "AI/算法": ("机器学习", "深度学习", "神经网络", "大模型", "llm", "rag", "提示词", "prompt", "nlp", "计算机视觉", "推荐算法", "数据挖掘"),
    "分析工具": ("spss", "sas", "stata", "tableau", "power bi", "excel", "ppt", "matlab", "minitab"),
    "设计工具": ("photoshop", "illustrator", "figma", "sketch", "axure", "cad", "solidworks", "revit", "bim", "ansys", "transcad", "visum", "gis"),
    "土木/建筑": ("土木", "结构", "建筑", "施工", "土建", "造价", "预算", "给排水", "暖通", "市政", "岩土", "钢结构", "混凝土", "工程管理", "招投标", "监理", "测量", "地基", "桩基", "装配式", "广联达", "全站仪", "暖通空调"),
    "机械/材料": ("机械", "材料", "焊接", "模具", "数控", "热处理", "铸造", "注塑", "机加工", "夹具", "plc", "电气", "自动化", "工艺", "设备维护"),
    "内容/运营": ("新媒体", "公众号", "小红书", "抖音", "短视频", "直播", "文案", "选题", "社群", "私域", "用户增长", "用户运营", "活动策划", "投放", "电商", "带货", "剪辑", "剪映", "premiere"),
    "职能/管理": ("项目管理", "pmp", "供应链", "采购", "物流", "仓储", "质量", "精益", "财务", "会计", "cpa", "审计", "税务", "法务", "合规", "人力资源", "招聘", "培训", "销售", "商务拓展", "客户关系"),
    "语言/资质": ("英语", "cet-4", "cet-6", "雅思", "托福", "日语", "n1", "n2", "教师资格", "驾照", "党员"),
}

MUST_HINTS = ("必须", "要求", "需要", "熟悉", "掌握", "精通", "具备", "优先", "加分", "任职资格", "岗位职责")
REQ_HEAD_RE = re.compile(
    r"(任职要求|任职资格|岗位要求|职位要求|我们希望你|你需要具备|要求如下|任职条件|"
    r"招聘要求|招聘条件|招聘对象|应聘条件|应聘要求)"
)
# 只有真正的招聘岗（HR）才把“招聘”当能力；普通 JD 的“招聘岗位/招聘要求/招聘人数”
# 是版头或动作词，不是要求。旧正则把“招聘岗”也算进来，导致每条 JD 都多一个假要求。
RECRUIT_ROLE_RE = re.compile(r"招聘(?:专员|经理|主管|管理|渠道|策略|体系|顾问|官|HR|hr)")

# 只做“词形归一”，不改变原词表：同一能力的不同写法算同一个要求。
TERM_ALIASES: dict[str, str] = {
    "土建": "土木",
    "土木工程": "土木",
    "建筑施工": "建筑",
    "施工管理": "施工",
    "现场施工": "施工",
    "施工工艺": "施工",
    "质量管理": "质量",
    "质检": "质量",
    "品质": "质量",
}

# 专业门槛按大类判断。简历只认教育经历里的专业，不把项目里的“建筑”当前专业。
MAJOR_GROUPS: dict[str, tuple[str, ...]] = {
    "土木": ("土木工程", "土木", "土建", "道路桥梁", "交通工程", "市政工程", "岩土工程", "结构工程", "工程管理", "工程造价", "工程力学"),
    "交通": ("交通运输", "交通运输工程", "交通工程", "交通设备与控制工程", "轨道交通信号与控制", "智能交通"),
    "建筑": ("建筑学", "建筑设计", "城乡规划", "建筑环境与能源应用工程"),
    "机械": ("机械工程", "机械设计", "机械制造", "车辆工程", "材料成型", "工业设计"),
    "材料": ("材料科学与工程", "材料工程", "高分子材料", "金属材料"),
    "电气": ("电气工程", "自动化", "电子信息", "通信工程", "控制工程"),
    "计算机": ("计算机科学与技术", "软件工程", "网络工程", "信息安全", "人工智能", "数据科学"),
    "经管": ("工商管理", "工程管理", "市场营销", "人力资源管理", "经济学", "金融学", "会计学", "财务管理", "物流管理"),
    "语言": ("英语专业", "商务英语", "翻译专业", "日语专业", "外国语言文学"),
    "法律": ("法学", "法律"),
}

SALARY_RE = re.compile(r"(?<![a-z0-9])\d+(?:\.\d+)?\s*[kK](?:\s*[-~—－至]\s*\d+(?:\.\d+)?\s*[kK])?(?:\s*(?:以上|以下|\+))?", re.I)

STOP_EN = {"and", "or", "the", "with", "for", "you", "are", "will", "our", "team", "job", "work", "able", "good"}


_HAS_ALPHA = re.compile(r"[a-zA-Z]")


@lru_cache(maxsize=4096)
def _needs_boundary(term: str) -> bool:
    """术语是否含字母。同一批术语在整轮打分里会被查几十万次，逐次跑正则太贵。"""
    return bool(_HAS_ALPHA.search(term))


@lru_cache(maxsize=4096)
def _en_boundary(term: str) -> re.Pattern:
    """英文术语的边界匹配模式。不缓存的话每次都要 re.escape + 编译，
    实测占到全池排序一半以上的耗时。"""
    return re.compile(r"(?<![a-z0-9])" + re.escape(term) + r"(?![a-z0-9])")


def _contains(text_lower: str, term: str) -> bool:
    if _needs_boundary(term):
        return bool(_en_boundary(term).search(text_lower))
    return term in text_lower


def _term_variants(term: str) -> tuple[str, ...]:
    variants = [term]
    for alias, canonical in TERM_ALIASES.items():
        if canonical == term and alias not in variants:
            variants.append(alias)
    return tuple(variants)


def _term_matches(text_lower: str, term: str) -> bool:
    return any(_contains(text_lower, variant.lower()) for variant in _term_variants(term))


def _canonical_term(term: str) -> str:
    return TERM_ALIASES.get(term, term)


def _major_groups_in_text(text: str) -> set[str]:
    lower = text.lower()
    found: set[str] = set()
    for group, aliases in MAJOR_GROUPS.items():
        if any(_contains(lower, alias.lower()) for alias in aliases):
            found.add(group)
    return found


def _major_groups_near_profession(text: str) -> set[str]:
    """只把“专业”附近出现的词当专业要求，避免把“建筑施工/日语N1”误判成专业。"""
    lower = text.lower()
    found: set[str] = set()
    for group, aliases in MAJOR_GROUPS.items():
        for alias in aliases:
            for match in re.finditer(re.escape(alias.lower()), lower):
                window = lower[max(0, match.start() - 18):match.end() + 18]
                if "专业" in window:
                    found.add(group)
                    break
            if group in found:
                break
    return found


# 教育经历里的学校/学院是机构名，不能当专业。标题常见三种写法：
#   「长沙理工大学 | 交通运输（本科）」        竖线后是专业 + 学历
#   「长沙理工大学 / 本科」                    只有学校 + 学历，专业写在首条要点
#   「对外经济贸易大学（211） 应用数学 | 硕士」  学校与专业挤在同一段
_INSTITUTION_WORDS = ("大学", "学院", "学校", "中学", "小学", "研究院", "研究所", "分校", "校区")
_DEGREE_ONLY = {"本科", "硕士", "博士", "学士", "研究生", "专科", "大专", "学位", "在读", "全日制", "非全日制"}
_MAJOR_NOISE = ("课程", "GPA", "绩点", "排名", "学制", "学时", "奖学金", "实习", "工作")
_MAJOR_SPLIT_RE = re.compile(r"[|｜/／]")
_MAJOR_LABEL_RE = re.compile(r"^(?:所学专业|专业名称|主修专业|专业方向|专业)[：:]\s*")
_MAJOR_DEGREE_RE = re.compile(r"(?:硕士|博士|学士|本科|研究生|专科|大专|学位|在读)$")
_SCHOOL_TAIL_RE = re.compile(r"(?:研究院|研究所|大学|学院|学校|分校|校区)[\s\u3000]+(.+)$")


def looks_like_institution(text: str) -> bool:
    """学校 / 学院 / 研究院这类机构名，不能当成专业名。"""
    return any(word in (text or "") for word in _INSTITUTION_WORDS)


def _clean_major(text: str) -> str:
    """把标题/要点里的一段收敛成专业名；不像专业的一律返回空，宁可判 unknown。"""
    text = re.sub(r"[（(][^）)]*[）)]", "", text or "").strip()
    text = re.sub(r"\s*(?:19|20)\d{2}[.\-/年].*$", "", text).strip()   # 标题里若混进「2021.09 - …」
    text = _MAJOR_LABEL_RE.sub("", text).strip(" ·-/|｜:：,，;；")
    text = re.sub(r"^(?:硕士|博士|学士|本科|研究生|专科|大专)", "", text).strip()
    text = _MAJOR_DEGREE_RE.sub("", text).strip(" ·-/|｜:：,，;；")
    if not 2 <= len(text) <= 16:
        return ""
    if text in _DEGREE_ONLY or looks_like_institution(text):
        return ""
    if re.search(r"[，。；、,.;：]", text) or re.fullmatch(r"[0-9./／\-]+", text):
        return ""
    if any(word in text for word in _MAJOR_NOISE):
        return ""
    return text


def _major_from_header(header: str) -> str:
    for part in _MAJOR_SPLIT_RE.split(header or ""):
        text = part.strip()
        if not text:
            continue
        # 「对外经济贸易大学（211） 应用数学」：摘掉校级后缀，留下后半段的专业名
        match = _SCHOOL_TAIL_RE.search(re.sub(r"[（(][^）)]*[）)]", "", text))
        if match:
            text = match.group(1)
        major = _clean_major(text)
        if major:
            return major
    return ""


def _major_from_bullets(entry: dict) -> str:
    """标题只写「学校 / 学历」时，专业常落在教育经历首条要点（交通学院 / 交通运输）。

    只认提到学院 / 系 / 专业的行，避免把「班长 / 团支书」这类任职写成专业。
    """
    for bullet in (entry.get("bullets") or [])[:3]:
        text = strip_bullet(str(bullet))
        if not text or len(text) > 60 or not re.search(r"(学院|专业|学科|系\s*[/／|｜])", text):
            continue
        for part in _MAJOR_SPLIT_RE.split(text):
            major = _clean_major(part)
            if major:
                return major
    return ""


def _education_major_parts(data: dict) -> list[str]:
    parts: list[str] = []
    for sec in _live_sections(data):
        if "教育" not in (sec.get("title") or ""):
            continue
        for entry in sec.get("entries", []):
            major = _major_from_header(entry.get("header") or "") or _major_from_bullets(entry)
            if major:
                parts.append(major)
    return list(dict.fromkeys(parts))


def education_major_name(data: dict) -> str:
    """简历里的专业名（单值），给岗位池匹配用；识别不到时返回空串。"""
    parts = _education_major_parts(data)
    return parts[0] if parts else ""


def _education_major_text(data: dict) -> str:
    return "\n".join(_education_major_parts(data))


def extract_terms(jd: str) -> list[str]:
    """岗位文本 → 术语列表。结果缓存：同一段 JD 在翻页、切视图时会被反复用到。

    返回新列表而不是缓存里的元组，避免调用方就地修改污染缓存。
    """
    return list(_extract_terms_cached(jd))


@lru_cache(maxsize=8192)
def _extract_terms_cached(jd: str) -> tuple[str, ...]:
    jd_clean = SALARY_RE.sub(" ", jd)
    # 先做复合词归一，避免“施工工艺”同时产出“施工”和“工艺”两个要求。
    for alias, canonical in TERM_ALIASES.items():
        if alias in jd_clean:
            jd_clean = jd_clean.replace(alias, canonical)
    jd_lower = jd_clean.lower()
    found: list[str] = []
    for group in TERMS.values():
        for term in group:
            if _contains(jd_lower, term):
                canonical = _canonical_term(term)
                if canonical not in found:
                    found.append(canonical)
    for token in re.findall(r"[A-Za-z][A-Za-z0-9+#.\-]{1,18}", jd_clean):
        low = token.lower()
        if low in STOP_EN or SALARY_RE.fullmatch(low):
            continue
        low = _canonical_term(low)
        if low in found or any(low in f for f in found):
            continue
        found.append(low)
    # “招聘”只在招聘岗里算能力；普通岗位 JD 的“招聘岗位/招聘要求”是版头，不应进关键词。
    if "招聘" in found and not RECRUIT_ROLE_RE.search(jd_clean):
        found.remove("招聘")
    return tuple(found[:32])


def _sections_for(text: str, term: str, sections: list[dict]) -> list[str]:
    hits: list[str] = []
    for sec in sections:
        if sec.get("hidden"):
            continue
        blob = (sec.get("title", "") + "\n" + (sec.get("text") or "") + "\n" + "\n".join(
            entry.get("header", "") + " " + " ".join(entry.get("bullets", []))
            for entry in sec.get("entries", [])
        )).lower()
        if _term_matches(blob, term):
            hits.append(sec.get("title", "未命名"))
    return hits[:3]


def _bullet_stats(data: dict) -> tuple[int, int, int, int]:
    bullets, quant, weak, long_bullets = 0, 0, 0, 0
    for sec in _live_sections(data):
        for entry in sec.get("entries", []):
            for bullet in entry.get("bullets", []):
                if not bullet.strip():
                    continue
                bullets += 1
                if re.search(r"\d", bullet):
                    quant += 1
                if any(bullet.strip().startswith(v) for v in WEAK_VERBS):
                    weak += 1
                if len(bullet.strip()) > 80:
                    long_bullets += 1
    return bullets, quant, weak, long_bullets


# ---- 门槛判定：先过硬条件，再谈分数。结构取自 ai-job-search 的
# .claude/skills/job-application-assistant/04-job-evaluation.md（Eligibility / Language Gate 在评分之前）。

EDU_LEVELS = {"大专": 1, "专科": 1, "本科": 2, "学士": 2, "硕士": 3, "研究生": 3, "博士": 4}
LANG_LEVELS = {
    "四级": 1, "cet-4": 1, "cet4": 1, "英语四级": 1,
    "六级": 2, "cet-6": 2, "cet6": 2, "英语六级": 2,
    "雅思": 3, "托福": 3, "专八": 4,
}
LANG_LABEL = {1: "英语四级", 2: "英语六级", 3: "雅思/托福", 4: "英语专八"}
YM_RE = re.compile(r"(20\d{2}|19\d{2})\s*[.\-/年]?\s*(\d{1,2})?")
DEGREE_TERM_RE = re.compile(r"(博士|硕士|研究生|本科|学士|大专|专科)")
DEGREE_ABOVE_RE = re.compile(r"(博士|硕士|研究生|本科|学士|大专|专科)(?:及以上|以上)")
DEGREE_LINE_RE = re.compile(
    r"(?:学历要求|最低学历|文化程度|学历)\s*[】\]]?\s*[：:]?\s*([^\n]{0,80})"
)


def _degree_from_text(text: str) -> int:
    """从一段学历描述里取最低门槛。

    “本科及以上”取本科；“本科/硕士”取本科；“硕士及以上”取硕士；
    “硕士优先”“博士优先”只是加分，不抬高门槛。
    """
    text = text or ""
    if re.search(r"不限学历|学历不限|不限", text[:20]):
        return 0
    # 去掉括号里的“优先/加分”说明和独立的“硕士优先”短语
    text = re.sub(r"[（(][^）)]{0,60}(?:优先|加分)[^）)]*[）)]", "", text)
    text = re.sub(r"(?:博士|硕士|研究生|本科|学士|大专|专科)(?:学历)?(?:者)?(?:优先|加分)", "", text)
    above = DEGREE_ABOVE_RE.findall(text)
    if above:
        return min(EDU_LEVELS.get(x, 0) for x in above)
    terms = DEGREE_TERM_RE.findall(text)
    if terms:
        return min(EDU_LEVELS.get(x, 0) for x in terms if x in EDU_LEVELS)
    return 0


def _degree_requirement(jd: str) -> int:
    """优先读 JD 的【学历要求】行；没有才退到任职要求段，绝不扫岗位职责里的“硕士”。"""
    lines = [line for line in (jd or "").splitlines() if "学历" in line]
    for line in lines:
        m = DEGREE_LINE_RE.search(line)
        if m:
            level = _degree_from_text(m.group(1))
            if level:
                return level
    head = REQ_HEAD_RE.search(jd or "")
    if head:
        block = jd[head.start():]
        # 任职要求段到“岗位职责/工作内容/职位描述”为止，避免把职责里的学历词算成门槛
        cut = re.search(r"(?:岗位职责|工作内容|职位描述|主要职责)", block)
        block = block[:cut.start()] if cut else block
    else:
        block = jd or ""
    return _degree_from_text(block)


def _to_month(year: int, month: int | None) -> int:
    return year * 12 + ((month or 1) - 1)


def _period_months(meta: str) -> tuple[int, int] | None:
    years = YM_RE.findall(meta or "")
    if not years:
        return None
    start_y, start_m = int(years[0][0]), int(years[0][1] or 1)
    if re.search(r"至今|今|现在|在职", meta):
        from datetime import date
        today = date.today()
        return _to_month(start_y, start_m), _to_month(today.year, today.month)
    if len(years) < 2:
        return None
    end_y, end_m = int(years[1][0]), int(years[1][1] or 12)
    return _to_month(start_y, start_m), _to_month(end_y, end_m)


def _experience_months(data: dict) -> int | None:
    spans: list[tuple[int, int]] = []
    for sec in _live_sections(data):
        title = sec.get("title", "")
        if not any(k in title for k in ("工作", "实习", "实践", "职业")):
            continue
        for entry in sec.get("entries", []):
            span = _period_months(entry.get("meta", ""))
            if span and span[1] >= span[0]:
                spans.append(span)
    if not spans:
        return None
    spans.sort()
    merged: list[tuple[int, int]] = []
    for start, end in spans:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return sum(end - start for start, end in merged)


def _major_gate(data: dict, jd: str) -> dict | None:
    if re.search(r"专业不限|不限专业", jd):
        return {"name": "专业", "requirement": "专业不限", "status": "pass", "note": "JD 明确不限专业"}

    head = REQ_HEAD_RE.search(jd)
    block = jd[head.start():] if head else jd
    jd_groups = _major_groups_near_profession(block)
    if not jd_groups:
        return None

    resume_major = _education_major_text(data)
    resume_groups = _major_groups_in_text(resume_major)
    req = re.search(r"(?:专业要求|所学专业|专业方向|专业)[：:]\s*([^\n。；;]{1,60})", block)
    if not req:
        # 「交通运输、交通工程、统计学等相关专业」没有「专业：」前缀，取「相关专业」前面那串
        req = re.search(r"([\u4e00-\u9fa5A-Za-z0-9（）()、 ]{2,60})[等]?相关专业", block)
    requirement = (req.group(1).strip(" 、，。；") if req
                   else "、".join(sorted(jd_groups)) + "相关专业")[:80]

    if not resume_groups:
        return {"name": "专业", "requirement": requirement, "status": "unknown",
                "note": "简历教育经历未识别到专业名称"}
    status = "pass" if jd_groups & resume_groups else "fail"
    note = f"简历专业：{resume_major.strip()[:60]}" if resume_major.strip() else "未识别到专业"
    if status == "fail":
        note += f"；JD 要求：{requirement}"
    return {"name": "专业", "requirement": requirement, "status": status, "note": note}


def _gates(data: dict, jd: str) -> list[dict]:
    out: list[dict] = []
    resume_text = plain_text(data)
    jd_lower = jd.lower()

    jd_edu = _degree_requirement(jd)
    res_edu = [v for k, v in EDU_LEVELS.items() if k in resume_text]
    if jd_edu:
        need = jd_edu
        have = max(res_edu) if res_edu else 0
        status = "pass" if have >= need else ("fail" if have else "unknown")
        name = {1: "大专", 2: "本科", 3: "硕士", 4: "博士"}[need]
        note = f"简历写的是 {max((k for k in EDU_LEVELS if EDU_LEVELS[k] == have), key=len, default='未标明')}"
        out.append({"name": "学历", "requirement": f"{name}及以上", "status": status, "note": note})

    major_gate = _major_gate(data, jd)
    if major_gate:
        out.append(major_gate)

    req_lang = [v for k, v in LANG_LEVELS.items() if k in jd.lower()]
    if req_lang:
        need = max(req_lang)
        have = max((v for k, v in LANG_LEVELS.items() if k in resume_text.lower()), default=0)
        status = "pass" if have >= need else ("fail" if have else "unknown")
        label = LANG_LABEL[need]
        if status == "pass":
            note = f"简历已写 {label}"
        elif have:
            note = f"只写到 {LANG_LABEL.get(have, '更低一档')}"
        else:
            note = "简历未写语言成绩"
        out.append({"name": "语言", "requirement": label, "status": status, "note": note})

    # 门槛顺序：学历 → 专业 → 英语四六级 → 其他（经验年限、工作地）
    m = re.search(r"(\d+)\s*年(?:以上|及以上)?(?:的)?(?:相关)?(?:工作|从业|项目)?(?:经验)", jd)
    if m:
        need_years = int(m.group(1))
        months = _experience_months(data)
        if months is None:
            status, note = "unknown", "简历里的工作/实习时间段不足，无法判断累计年限"
        elif months >= need_years * 12:
            status, note = "pass", f"按时间区间估算约 {round(months / 12, 1)} 年"
        else:
            status, note = "fail", f"按时间区间估算约 {round(months / 12, 1)} 年，低于要求"
        out.append({"name": "经验年限", "requirement": f"{need_years} 年",
                    "status": status, "note": note})

    jd_cities = [c for c in CITIES if c in jd]
    resume_city = (data.get("basics") or {}).get("city", "")
    if jd_cities and resume_city and resume_city not in jd_cities:
        out.append({"name": "工作地", "requirement": "、".join(jd_cities[:2]), "status": "unknown",
                    "note": f"简历现居 {resume_city}，确认是否接受异地或搬迁"})
    return out


def _is_gate_term(term: str) -> bool:
    t = term.lower()
    if t in EDU_LEVELS or t in LANG_LEVELS or t in {"英语", "学历", "专业"}:
        return True
    return any(t == a.lower() for aliases in MAJOR_GROUPS.values() for a in aliases)


def _dimensions(data: dict, terms: list[str], must: list[str], hit: list[str], gates: list[dict]) -> tuple[list[dict], int]:
    gate_by_name = {g["name"]: g for g in gates}
    dims: list[dict] = []

    # 学历、专业、语言是主门槛；没有对应要求时不生成该维度。
    for name, label, key, weight in (("学历", "学历", "education", 25),
                                     ("专业", "专业", "major", 25),
                                     ("语言", "英语", "language", 20)):
        gate = gate_by_name.get(name)
        if not gate:
            continue
        score = {"pass": 100, "fail": 0, "unknown": 50}.get(gate["status"], 50)
        dims.append({
            "key": key, "label": label, "score": score, "weight": weight,
            "note": gate.get("note", ""),
        })

    other_terms = [t for t in terms if not _is_gate_term(t)]
    other_must = [t for t in must if not _is_gate_term(t)]
    other_hit = [t for t in hit if not _is_gate_term(t)]
    if other_must:
        skill = round(len([t for t in other_must if t in other_hit]) / len(other_must) * 100)
        skill_note = f"其他关键词命中 {len([t for t in other_must if t in other_hit])}/{len(other_must)}"
    elif other_terms:
        skill = round(len([t for t in other_terms if t in other_hit]) / len(other_terms) * 100)
        skill_note = f"其他关键词命中 {len([t for t in other_terms if t in other_hit])}/{len(other_terms)}"
    else:
        skill, skill_note = 100, "JD 没有其他关键词要求"

    bullets, quant, weak, long_bullets = _bullet_stats(data)
    evidence = round(quant / bullets * 100) if bullets else 0
    quality = max(0, 100 - (round(weak / bullets * 100) if bullets else 0) - (round(long_bullets / bullets * 30) if bullets else 0))
    basics = data.get("basics") or {}
    filled = sum(1 for k in ("name", "headline", "phone", "email", "city") if basics.get(k)) + (1 if basics.get("links") else 0)
    sections = len(_live_sections(data))
    complete = min(100, round(filled / 6 * 70) + (30 if sections >= 3 else 15 if sections else 0))

    dims.extend([
        {"key": "skill", "label": "其他技能", "score": skill, "weight": 15, "note": skill_note},
        {"key": "evidence", "label": "量化证据", "score": evidence, "weight": 8,
         "note": f"{bullets} 条要点里 {quant} 条带数字" if bullets else "还没有经历要点"},
        {"key": "quality", "label": "表达质量", "score": quality, "weight": 4,
         "note": f"弱动词 {weak} 条，超长句 {long_bullets} 条" if bullets else "还没有经历要点"},
        {"key": "complete", "label": "信息完整", "score": complete, "weight": 3,
         "note": f"基本信息 {filled}/6 项，{sections} 个章节"},
    ])
    total_weight = sum(d["weight"] for d in dims)
    total = round(sum(d["score"] * d["weight"] for d in dims) / total_weight) if total_weight else 0
    return dims, total


def _verdict(score: int, gate_failed: bool) -> dict:
    if gate_failed:
        return {"key": "blocked", "label": "门槛不通过"}
    if score >= 75:
        return {"key": "strong", "label": "强匹配"}
    if score >= 60:
        return {"key": "good", "label": "可投"}
    if score >= 45:
        return {"key": "moderate", "label": "谨慎"}
    if score >= 30:
        return {"key": "weak", "label": "不建议"}
    return {"key": "poor", "label": "明显不匹配"}


def _must_terms(jd: str, terms: list[str]) -> list[str]:
    """JD 的“任职要求”段才算硬性，岗位职责里的词算加分项。"""
    head = REQ_HEAD_RE.search(jd)
    block = jd[head.start():] if head else jd
    must = [t for t in terms if _term_matches(block.lower(), t)]
    # “招聘土木工程师”里的“招聘”是在说动作，不是要求；只有招聘专员/招聘管理这类岗位才保留。
    if "招聘" in must and not RECRUIT_ROLE_RE.search(jd):
        must.remove("招聘")
    allowed = [t for t in terms if t != "招聘" or RECRUIT_ROLE_RE.search(jd)]
    return must or allowed


def analyze_rule(data: dict, jd: str) -> dict:
    terms = extract_terms(jd)
    text = plain_text(data).lower()
    must = _must_terms(jd, terms)
    hit = [t for t in terms if _term_matches(text, t)]
    missing = [t for t in must if t not in hit]
    gates = _gates(data, jd)
    gate_failed = any(g["status"] == "fail" for g in gates)
    dims, score = _dimensions(data, terms, must, hit, gates)

    strengths = [{"term": t, "where": _sections_for(text, t, data.get("sections", []))} for t in hit[:8]]
    bullets, quant, weak, long_bullets = _bullet_stats(data)
    risks: list[str] = []
    if bullets and quant / bullets < 0.5:
        risks.append(f"{bullets} 条经历描述里只有 {quant} 条带数字结果，招聘方很难判断体量")
    if weak:
        risks.append(f"{weak} 条以“负责/参与/协助”开头，动作主体和贡献不清楚")
    if long_bullets:
        risks.append(f"{long_bullets} 条要点超过 80 字，一屏读不完，建议拆成两条")
    if not data.get("basics", {}).get("name"):
        risks.append("简历没识别到姓名，导出前请补上")
    if len(missing) > len(hit):
        risks.append("JD 里超过一半的关键词在简历中找不到证据，投递前先确认是否真的具备")

    hit_must = [t for t in must if t in hit]
    return {
        "mode": "rule",
        "score": score,
        "verdict": _verdict(score, gate_failed),
        "dimensions": dims,
        "gates": gates,
        "terms": terms,
        "must_have": [{"term": t, "hit": t in hit, "where": _sections_for(text, t, data.get("sections", []))} for t in must],
        "missing": missing,
        "strengths": strengths,
        "risks": risks,
        "summary": (
            f"JD 识别出 {len(terms)} 个关键要求，简历命中 {len(hit)} 个（其中硬性要求命中 {len(hit_must)}/{len(must)}）。"
            if terms else "这段 JD 没有识别出可用关键词，建议贴完整的岗位职责与任职要求。"
        ),
    }


ANALYZE_SYSTEM = """你是中文求职简历分析助手。只依据给定简历文本和 JD 判断，不臆测简历里没有的内容。
先判定硬门槛（学历/年限/语言/证书），门槛不通过就直接标 fail，不要给它打高分。
输出严格 JSON：
{
 "score": 0-100 的整数,
 "gates": [{"name":"学历|经验年限|语言|证书","requirement":"JD 原话","status":"pass|fail|unknown","note":"简历对应的证据"}],
 "must_have": [{"term":"JD 硬性要求","hit":true/false,"where":["命中的简历章节"]}],
 "missing": ["简历中没有证据的 JD 要求"],
 "strengths": [{"term":"优势关键词","where":["章节"]}],
 "risks": ["投递风险，逐条具体，不要空话"],
 "summary": "两句话总结匹配情况"
}
要求：gates 只放 JD 明确写出的硬条件；must_have 最多 12 条；不要输出 JSON 之外的解释。"""


async def analyze(data: dict, jd: str) -> dict:
    rule = analyze_rule(data, jd)
    if not llm.configured():
        return rule
    prompt = f"【简历】\n{plain_text(data)[:6000]}\n\n【JD】\n{jd[:3000]}"
    result = await llm.chat_json(ANALYZE_SYSTEM, prompt)
    if not result or "score" not in result:
        rule["fallback_reason"] = llm.last_error
        return rule
    score = int(result.get("score", rule["score"]))
    gates = result.get("gates", rule["gates"])
    gate_failed = any(g.get("status") == "fail" for g in gates)
    merged = {
        "mode": "llm",
        "score": score,
        "verdict": _verdict(score, gate_failed),
        "dimensions": rule["dimensions"],
        "gates": gates,
        "terms": rule["terms"],
        "must_have": result.get("must_have", rule["must_have"]),
        "missing": result.get("missing", rule["missing"]),
        "strengths": result.get("strengths", rule["strengths"]),
        "risks": result.get("risks", rule["risks"]),
        "summary": result.get("summary", rule["summary"]),
    }
    return merged


REWRITE_SYSTEM = """你是简历改写助手，遵守两条铁律：
1. 只能使用简历原文已有的事实，禁止编造数字、职责、技术栈、荣誉。
2. 缺证据时不要硬写，把 needs_proof 设为 true，并在 reason 里说明需要用户补什么材料。
输出严格 JSON：
{"suggestions":[{"kind":"rewrite|add_evidence|keyword","original":"原句","proposed":"改写后句子（needs_proof 为 true 时留空）","reason":"为什么改","risk":"可能的风险","needs_proof":true/false}]}
一次最多 3 条，proposed 控制在 60 字以内，不要输出 JSON 之外的内容。"""


async def rewrite(data: dict, jd: str, section_id: str, entry_index: int, bullet_index: int | None) -> dict:
    section = next((s for s in data.get("sections", []) if s.get("id") == section_id), None)
    if not section:
        return {"mode": "rule", "suggestions": [], "error": "找不到该章节"}
    entry = {}
    if section.get("type") == "entries":
        entries = section.get("entries", [])
        if not (0 <= entry_index < len(entries)):
            return {"mode": "rule", "suggestions": [], "error": "找不到该条目"}
        entry = entries[entry_index]
    original = ""
    if bullet_index is not None and entry.get("bullets"):
        if 0 <= bullet_index < len(entry["bullets"]):
            original = entry["bullets"][bullet_index]
    elif entry.get("bullets"):
        original = entry["bullets"][0]

    if llm.configured():
        prompt = (
            f"【简历相关段落】\n{entry.get('header','')} {entry.get('meta','')}\n"
            f"待改句：{original or '（该条目暂无要点）'}\n\n【目标 JD】\n{jd[:2500]}"
        )
        result = await llm.chat_json(REWRITE_SYSTEM, prompt)
        if result and result.get("suggestions"):
            for item in result["suggestions"]:
                item.setdefault("id", uuid.uuid4().hex[:8])
            return {"mode": "llm", "suggestions": result["suggestions"][:3]}

    suggestions = _rule_suggestions(original, entry, jd, data)
    return {"mode": "rule", "suggestions": suggestions, "fallback_reason": llm.last_error}


def _rule_suggestions(original: str, entry: dict, jd: str, data: dict) -> list[dict]:
    out: list[dict] = []
    text = original.strip()
    if not text:
        return [{
            "id": uuid.uuid4().hex[:8],
            "kind": "add_evidence",
            "original": entry.get("header", ""),
            "proposed": "",
            "reason": "这一条目还没有任何要点。先写清你负责的环节、动作和结果，再谈措辞。",
            "risk": "空条目在筛选时基本等于没有这段经历",
            "needs_proof": True,
        }]

    if not re.search(r"\d", text):
        out.append({
            "id": uuid.uuid4().hex[:8],
            "kind": "add_evidence",
            "original": text,
            "proposed": "",
            "reason": "这条没有数字。补上规模（多少人/多少条/多少预算）、周期或结果幅度，招聘方才有判断依据。",
            "risk": "不确定的数字不要写，宁可用“约”“超过”",
            "needs_proof": True,
        })

    weak = next((v for v in WEAK_VERBS if text.startswith(v)), None)
    if weak:
        out.append({
            "id": uuid.uuid4().hex[:8],
            "kind": "rewrite",
            "original": text,
            "proposed": text.replace(weak, "主导", 1) if weak in text else text,
            "reason": f"“{weak}”把主体藏起来了，换成能说明你实际动作的动词， recruiter 才看得出贡献。",
            "risk": "只在你确实主导时才改，否则面试追问会露馅",
            "needs_proof": False,
        })

    terms = extract_terms(jd)
    missing = [t for t in terms if not _contains(plain_text(data).lower(), t)][:3]
    if missing:
        out.append({
            "id": uuid.uuid4().hex[:8],
            "kind": "keyword",
            "original": text,
            "proposed": "",
            "reason": "JD 里的 " + "、".join(missing) + " 在整份简历里都没有出现。若你确实做过，在这条里补一句具体场景。",
            "risk": "没做过就不要加，这类词面试必问",
            "needs_proof": True,
        })
    return out[:3]
