# -*- coding: utf-8 -*-
"""工作台简历 → 塔塔网申简历数据。

字段目录来自塔塔的两个公开接口（不需要登录）：
  GET  /api/resume/template      51 个顶层字段：中文名、控件类型、层级、下拉候选
  POST /api/resume/formatter_v2  同上，复杂数组模块额外带 keys（子字段目录）

写库动作不在这里做：塔塔的保存接口 POST /api/resume/data 需要浏览器里的
`localStorage.token`，由 integration/tata-link 扩展在塔塔页面里执行。
"""
from __future__ import annotations

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import httpx

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
SCHEMA_DIR = DATA_DIR / "tata_schema"
BUNDLED_DIR = BASE_DIR / "integration"

TATA_API = "https://www.tatawangshen.com/api"
CACHE_DAYS = 7
NET_TIMEOUT = 4          # 秒。schema 拉不到就用内置的，没必要让用户等半分钟
MEMO_SECONDS = 60.0      # 进程内 schema 记忆时间，省掉每次请求读盘 + 解析两次 JSON
RETRY_AFTER_FAIL = 300.0  # 网络失败后的冷却时间，期间直接用内置 schema
_MEMO: dict = {"schema": None, "at": 0.0, "fail_at": -1e9}

# 复杂数组模块：工作台章节标题 → 塔塔 key
SECTION_RULES = [
    ("education_background", ("教育", "学历")),
    ("internship_experience", ("实习",)),
    ("work_experience", ("工作",)),
    ("project_experience", ("项目", "实践")),
    ("cadre_experience", ("干部", "任职", "在校职务", "学生会", "社团")),
    ("rewards_and_punishments", ("奖惩", "奖励", "荣誉", "奖项")),
    ("language_proficiency", ("外语", "语言")),
    ("computer_skills", ("计算机", "it技能", "it")),
    ("certificates", ("证书",)),
    ("family_situation", ("家庭",)),
    ("training_experience", ("培训",)),
    ("papers_and_works", ("论文", "著作")),
    ("patent", ("专利",)),
    ("self_evaluation", ("自我", "评价", "描述")),
    ("job_intention", ("求职意向",)),
]

BASIC_MAP = {
    "name": "name",
    "phone": "phone_number",
    "email": "email",
    "gender": "gender",
    "birth": "date_of_birth",
    "ethnicity": "ethnicity",
    "political": "political_affiliation",
    "native_place": "hometown",
    "household": "household_registration_location",
    "marital": "marital_status",
    "id_type": "type_of_ID_number",
    "id_no": "ID_number",
    "wechat": "wechat_id",
    "qq": "qq",
    "zip": "postal_code",
    "address": "current_residence",
    "height": "height",
    "weight": "weight",
    "blood": "blood_type",
    "health": "health_condition",
    "specialty": "special_skills",
    "hobbies": "hobbies",
    "emergency_name": "emergency_contact",
    "emergency_phone": "emergency_contact_number",
}

MODULE_NAMES = {
    "job_intention": "求职意向",
    "education_background": "教育经历",
    "internship_experience": "实习经历",
    "work_experience": "工作经历",
    "project_experience": "项目经历",
    "cadre_experience": "干部任职经历",
    "rewards_and_punishments": "奖惩情况",
    "language_proficiency": "外语能力",
    "computer_skills": "计算机技能",
    "certificates": "证书",
    "family_situation": "家庭情况",
    "training_experience": "培训经历",
    "papers_and_works": "论文和著作",
    "patent": "专利",
    "self_evaluation": "自我描述",
}

_DATE_RE = re.compile(r"(19|20)\d{2}\s*(?:[.\-/年]\s*(\d{1,2})(?!\d))?")
_ONGOING_RE = re.compile(r"至今|现在|今|present|now|–|—", re.I)
_DEGREE_RE = re.compile(r"(博士研究生|硕士研究生|博士|硕士|学士|本科|大专|专科|高中|中专)")
_SCHOOL_RE = re.compile(
    r"([^\s（(]+?(?:大学|学院|学校|中学|研究所|研究院)(?:（[^）]*）|\([^)]*\))?)"
)
_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")


# ---------------------------------------------------------------- schema

def _now() -> str:
    return datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")


def _read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def _bundled() -> dict:
    template = _read_json(BUNDLED_DIR / "tata_template.json")
    formatter = _read_json(BUNDLED_DIR / "formatter_v2.json")
    return {
        "template": template.get("data") or template,
        "formatter": formatter.get("data") or formatter,
        "source": "bundled",
        "fetched_at": "",
    }


def _fetch_remote() -> dict:
    """两个目录接口并发拉，冷启动省一次握手；失败最多等 NET_TIMEOUT 秒。"""
    with httpx.Client(timeout=NET_TIMEOUT) as client:
        with ThreadPoolExecutor(max_workers=2) as pool:
            tpl_future = pool.submit(client.get, f"{TATA_API}/resume/template")
            fmt_future = pool.submit(client.post, f"{TATA_API}/resume/formatter_v2", json={})
            tpl, fmt = tpl_future.result(), fmt_future.result()
    tpl.raise_for_status()
    fmt.raise_for_status()
    template = tpl.json().get("data") or {}
    formatter = fmt.json().get("data") or {}
    if not template or not formatter:
        raise ValueError("塔塔字段目录返回为空")
    return {"template": template, "formatter": formatter, "source": "network", "fetched_at": _now()}


def _write_cache(schema: dict) -> None:
    try:
        SCHEMA_DIR.mkdir(parents=True, exist_ok=True)
        (SCHEMA_DIR / "template.json").write_text(
            json.dumps(schema["template"], ensure_ascii=False), encoding="utf-8"
        )
        (SCHEMA_DIR / "formatter.json").write_text(
            json.dumps(schema["formatter"], ensure_ascii=False), encoding="utf-8"
        )
        (SCHEMA_DIR / "meta.json").write_text(
            json.dumps({"fetched_at": schema["fetched_at"], "source": schema["source"]},
                       ensure_ascii=False),
            encoding="utf-8",
        )
    except OSError:
        pass


def _cache_age_days() -> float | None:
    meta = _read_json(SCHEMA_DIR / "meta.json")
    stamp = meta.get("fetched_at") or ""
    if not stamp:
        return None
    try:
        dt = datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S").astimezone()
        return (datetime.now().astimezone() - dt).total_seconds() / 86400
    except ValueError:
        return None


def _remember(schema: dict) -> dict:
    _MEMO["schema"] = schema
    _MEMO["at"] = time.monotonic()
    return schema


def get_schema(force: bool = False) -> dict:
    """优先用 7 天内的缓存；过期就重新拉，失败退回仓库里内置的公开 schema。

    结果在进程内记忆 MEMO_SECONDS 秒：一次「写入塔塔」会连着走 preview、form、
    sync 三次 schema，不必每次都读盘解析。网络失败后 RETRY_AFTER_FAIL 秒内
    直接给内置 schema，避免断网时每次点击都卡在超时上。
    """
    now = time.monotonic()
    cached = _MEMO["schema"]
    if not force and cached is not None and now - _MEMO["at"] < MEMO_SECONDS:
        return cached
    if not force and now - _MEMO["fail_at"] < RETRY_AFTER_FAIL:
        return _remember(_bundled())

    age = _cache_age_days()
    if not force and age is not None and age < CACHE_DAYS:
        template = _read_json(SCHEMA_DIR / "template.json")
        formatter = _read_json(SCHEMA_DIR / "formatter.json")
        if template and formatter:
            return _remember({
                "template": template,
                "formatter": formatter,
                "source": "cache",
                "fetched_at": _read_json(SCHEMA_DIR / "meta.json").get("fetched_at", ""),
            })
    try:
        schema = _fetch_remote()
        _write_cache(schema)
        return _remember(schema)
    except Exception:  # noqa: BLE001
        _MEMO["fail_at"] = time.monotonic()
        return _remember(_bundled())


def _field_meta(key: str, meta: dict) -> dict:
    """单个字段的展示信息。options 只给下拉字段，导出 Excel 时用作候选值校验。"""
    mapping = meta.get("mapping")
    options = list(mapping.keys()) if meta.get("strategy") == "drop_down_box" and isinstance(mapping, dict) else []
    return {
        "key": key,
        "chinese": meta.get("chinese", key),
        "strategy": meta.get("strategy", ""),
        "options": options,
    }


def schema_summary(schema: dict | None = None) -> dict:
    schema = schema or get_schema()
    formatter = schema["formatter"]
    basic = [_field_meta(k, v) for k, v in formatter.items() if v.get("level") == 0]
    basic += [_field_meta(k, v) for k, v in formatter.items() if v.get("level") == 1]
    modules = []
    for key, name in MODULE_NAMES.items():
        sec = formatter.get(key) or {}
        modules.append({
            "key": key,
            "chinese": sec.get("chinese", name),
            "fields": [_field_meta(fk, fv) for fk, fv in (sec.get("keys") or {}).items()],
        })
    return {
        "source": schema.get("source", ""),
        "fetched_at": schema.get("fetched_at", ""),
        "fields": len(formatter),
        "basic": basic,
        "modules": modules,
    }


# ---------------------------------------------------------------- helpers

def clean(value) -> str:
    if value is None:
        return ""
    text = str(value).replace("\u00a0", " ").strip()
    return re.sub(r"[ \t]+", " ", text)


def join_bullets(bullets) -> str:
    lines = []
    for item in bullets or []:
        line = clean(item).lstrip("●•·-— ").strip()
        if line:
            lines.append(line)
    return "\n".join(lines)


def norm_title(title: str) -> str:
    text = clean(title).lower()
    text = text.replace("（", "(").replace("）", ")").replace("／", "/")
    return re.sub(r"\s+", "", text)


def parse_date_range(text: str) -> tuple[str, str, bool]:
    """从 `2024.09 - 2027.06`、`2025 –至今` 这类写法里取起止日期。"""
    text = clean(text)
    dates = []
    for match in _DATE_RE.finditer(text):
        year = re.match(r"(19|20)\d{2}", match.group(0)).group(0)
        month = match.group(2)
        mm = f"-{int(month):02d}" if month else "-01"
        dates.append(f"{year}{mm}-01")
    ongoing = bool(re.search(r"至今|现在|今|present|now", text, re.I))
    if len(dates) >= 2:
        return dates[0], dates[-1], ongoing
    if dates:
        return dates[0], "", ongoing
    return "", "", ongoing


def norm_date(value: str) -> str:
    start, end, _ = parse_date_range(value)
    if start:
        return start
    return clean(value)


def canonical(formatter: dict, section: str, field: str, value) -> str:
    """把工作台里的写法对齐到塔塔下拉框的候选值。"""
    text = clean(value)
    if not text:
        return ""
    meta = ((formatter.get(section) or {}).get("keys") or {}).get(field) or formatter.get(field) or {}
    mapping = meta.get("mapping") or {}
    if not mapping:
        return text
    if text in mapping:
        return text
    best = None
    for canon, aliases in mapping.items():
        for alias in list(aliases or []) + [canon]:
            alias = clean(alias)
            if not alias:
                continue
            if text == alias:
                return canon
            if alias in text and (best is None or len(alias) > best[0]):
                best = (len(alias), canon)
    return best[1] if best else text


def put(entry: dict, formatter: dict, section: str, field: str, value) -> None:
    text = clean(value)
    if not text:
        return
    if field in ("start_time", "end_time", "date_of_birth", "award_time", "time_received",
                 "publication_date", "certification_date", "party_date", "expected_start_date",
                 "ncee_date"):
        text = norm_date(text)
    else:
        text = canonical(formatter, section, field, text)
    entry[field] = text


def split_header(header: str) -> tuple[str, str]:
    text = clean(header).replace("｜", "|")
    if "|" in text:
        left, right = text.split("|", 1)
        return clean(left), clean(right)
    return text, ""


def strip_dates(text: str) -> str:
    text = _DATE_RE.sub(" ", clean(text))
    text = _ONGOING_RE.sub(" ", text)
    return clean(text).strip(" -—·,，~～|")


def first_segment(text: str) -> str:
    return clean(str(text or "").split("|")[0])


def score_of(text: str) -> str:
    """从 `CET-6 480`、`AutoCAD 90分` 里取成绩，跳过日期和年份。"""
    body = strip_dates(text)
    values = _NUMBER_RE.findall(body)
    values = [v for v in values if not re.fullmatch(r"(19|20)\d{2}", v)]
    return max(values, key=float) if values else ""


def parse_school(left: str) -> tuple[str, str]:
    match = _SCHOOL_RE.search(left)
    if not match:
        return strip_dates(left), ""
    school = clean(match.group(1))
    base = clean(re.sub(r"（[^）]*）|\([^)]*\)", " ", school))
    institute = clean(left.replace(school, " ")).strip(" -—·,，")
    return base or school, institute


def parse_major_degree(right: str) -> tuple[str, str, str]:
    """`土木工程硕士` → (土木工程, 硕士, 硕士研究生)。"""
    text = strip_dates(right)
    degree = ""
    match = _DEGREE_RE.search(text)
    if match:
        degree = match.group(1)
        text = clean(text.replace(degree, " "))
    major = text.strip(" -—·,，")
    if degree in ("硕士", "硕士研究生"):
        return major, "硕士", "硕士研究生"
    if degree in ("博士", "博士研究生"):
        return major, "博士", "博士研究生"
    if degree in ("学士", "本科"):
        return major, "学士", "本科"
    if degree in ("大专", "专科"):
        return major, "其他", "大专"
    if degree in ("高中", "中专"):
        return major, "其他", "高中"
    return major, "", ""


def schooling(start: str, end: str) -> str:
    if not start or not end:
        return ""
    try:
        s = datetime.strptime(start, "%Y-%m-%d")
        e = datetime.strptime(end, "%Y-%m-%d")
    except ValueError:
        return ""
    years = round((e - s).days / 365.25)
    if years <= 0:
        return ""
    return f"{years}年"


def tier_of(text: str) -> str:
    if "985" in text:
        return "985"
    if "211" in text:
        return "211"
    return ""


def resolve_targets(title: str) -> list[str]:
    norm = norm_title(title)
    if "技能证书" in norm or norm in ("技能", "专业技能"):
        return ["__skill_text"]
    if "工作" in norm and "实习" in norm:
        return ["__work_or_internship"]
    for key, words in SECTION_RULES:
        if any(norm_title(w) in norm for w in words):
            return [key]
    return []


def looks_like_campus(header: str) -> bool:
    return bool(re.search(r"大学|学院|学校|学生会|团委|社团|协会|委员会|中心|班级|党支部", header))


# ---------------------------------------------------------------- mapping

def map_job_intention(basics: dict, formatter: dict) -> dict:
    entry = {}
    put(entry, formatter, "job_intention", "intended_position", basics.get("intent_role"))
    put(entry, formatter, "job_intention", "expected_city", basics.get("intent_city"))
    put(entry, formatter, "job_intention", "expected_salary", basics.get("intent_salary"))
    put(entry, formatter, "job_intention", "expected_start_date", basics.get("intent_available"))
    return {k: v for k, v in entry.items() if v}


def map_education(entry: dict, formatter: dict) -> dict:
    left, right = split_header(entry.get("header", ""))
    start, end, ongoing = parse_date_range(entry.get("meta") or entry.get("header") or "")
    school, institute = parse_school(left)
    major, degree, level = parse_major_degree(right)
    out = {}
    put(out, formatter, "education_background", "school", school)
    put(out, formatter, "education_background", "institute", institute)
    put(out, formatter, "education_background", "major", major)
    put(out, formatter, "education_background", "degree", degree)
    put(out, formatter, "education_background", "education_level", level)
    put(out, formatter, "education_background", "start_time", start)
    put(out, formatter, "education_background", "end_time", end)
    put(out, formatter, "education_background", "length_of_schooling", schooling(start, end))
    put(out, formatter, "education_background", "tier", tier_of(left))
    put(out, formatter, "education_background", "form_of_study", "全日制")
    put(out, formatter, "education_background", "major_description", join_bullets(entry.get("bullets")))
    return {k: v for k, v in out.items() if v}


def map_work(entry: dict, formatter: dict, section: str) -> dict:
    left, right = split_header(entry.get("header", ""))
    start, end, _ = parse_date_range(entry.get("meta") or entry.get("header") or "")
    out = {}
    put(out, formatter, section, "company", strip_dates(left))
    put(out, formatter, section, "position", strip_dates(right))
    put(out, formatter, section, "start_time", start)
    put(out, formatter, section, "end_time", end)
    put(out, formatter, section, "job_description", join_bullets(entry.get("bullets")))
    return {k: v for k, v in out.items() if v}


def map_project(entry: dict, formatter: dict) -> dict:
    left, right = split_header(entry.get("header", ""))
    start, end, _ = parse_date_range(entry.get("meta") or entry.get("header") or "")
    out = {}
    put(out, formatter, "project_experience", "project_name", strip_dates(left))
    put(out, formatter, "project_experience", "position", strip_dates(right))
    put(out, formatter, "project_experience", "start_time", start)
    put(out, formatter, "project_experience", "end_time", end)
    put(out, formatter, "project_experience", "project_description",
        join_bullets(entry.get("bullets")))
    return {k: v for k, v in out.items() if v}


def map_cadre(entry: dict, formatter: dict) -> dict:
    left, right = split_header(entry.get("header", ""))
    start, end, _ = parse_date_range(entry.get("meta") or entry.get("header") or "")
    out = {}
    put(out, formatter, "cadre_experience", "organization_name", strip_dates(left))
    put(out, formatter, "cadre_experience", "position", strip_dates(right))
    put(out, formatter, "cadre_experience", "start_time", start)
    put(out, formatter, "cadre_experience", "end_time", end)
    put(out, formatter, "cadre_experience", "job_description",
        join_bullets(entry.get("bullets")))
    return {k: v for k, v in out.items() if v}


def map_award(entry: dict, formatter: dict) -> dict:
    left, right = split_header(entry.get("header", ""))
    start, _, _ = parse_date_range(entry.get("meta") or entry.get("header") or "")
    out = {}
    put(out, formatter, "rewards_and_punishments", "award_name", strip_dates(left))
    put(out, formatter, "rewards_and_punishments", "award_org", first_segment(strip_dates(right)))
    put(out, formatter, "rewards_and_punishments", "award_time", start)
    put(out, formatter, "rewards_and_punishments", "award_level", left + " " + right)
    put(out, formatter, "rewards_and_punishments", "award_description",
        join_bullets(entry.get("bullets")))
    return {k: v for k, v in out.items() if v}


def map_language(entry: dict, formatter: dict, text: str = "") -> dict:
    raw = text or entry.get("header", "")
    left, right = split_header(raw)
    start, _, _ = parse_date_range(entry.get("meta") or raw)
    out = {}
    put(out, formatter, "language_proficiency", "certification_name", strip_dates(left) or clean(raw))
    put(out, formatter, "language_proficiency", "time_received", start)
    put(out, formatter, "language_proficiency", "score", score_of(raw))
    for word in ("英语", "日语", "法语", "德语", "韩语", "俄语", "西班牙语"):
        if word in raw:
            put(out, formatter, "language_proficiency", "language_type", word)
            break
    for word in ("精通", "熟练", "良好", "一般", "优秀"):
        if word in raw:
            put(out, formatter, "language_proficiency", "level_of_mastery", word)
            break
    return {k: v for k, v in out.items() if v}


def map_computer(entry: dict, formatter: dict, text: str = "") -> dict:
    raw = text or entry.get("header", "")
    left, _ = split_header(raw)
    start, _, _ = parse_date_range(entry.get("meta") or raw)
    out = {}
    put(out, formatter, "computer_skills", "certification_name", strip_dates(left) or clean(raw))
    put(out, formatter, "computer_skills", "time_received", start)
    put(out, formatter, "computer_skills", "score", score_of(raw))
    for word in ("精通", "熟练", "良好", "一般", "优秀"):
        if word in raw:
            put(out, formatter, "computer_skills", "level_of_mastery", word)
            break
    return {k: v for k, v in out.items() if v}


def map_certificate(entry: dict, formatter: dict, text: str = "") -> dict:
    raw = text or entry.get("header", "")
    left, right = split_header(raw)
    start, _, _ = parse_date_range(entry.get("meta") or raw)
    out = {}
    put(out, formatter, "certificates", "certification_name", strip_dates(left) or clean(raw))
    put(out, formatter, "certificates", "certification_date", start)
    put(out, formatter, "certificates", "certification_auth_department", first_segment(strip_dates(right)))
    number = re.search(r"[A-Za-z]?\d{6,}", raw)
    if number:
        put(out, formatter, "certificates", "certification_number", number.group(0))
    put(out, formatter, "certificates", "certification_description", join_bullets(entry.get("bullets")))
    return {k: v for k, v in out.items() if v}


def map_family(entry: dict, formatter: dict) -> dict:
    left, right = split_header(entry.get("header", ""))
    relation = ""
    for word in ("父亲", "母亲", "哥哥", "姐姐", "弟弟", "妹妹", "配偶", "丈夫", "妻子", "子女", "儿子", "女儿"):
        if word in left:
            relation = word
            left = clean(left.replace(word, " "))
            break
    out = {}
    put(out, formatter, "family_situation", "name", strip_dates(left))
    put(out, formatter, "family_situation", "relationship", relation)
    phone = re.search(r"1[3-9]\d{9}", entry.get("meta", "") + " " + left + " " + right)
    if phone:
        put(out, formatter, "family_situation", "phone_number", phone.group(0))
    put(out, formatter, "family_situation", "company", first_segment(strip_dates(right)))
    put(out, formatter, "family_situation", "position", "")
    return {k: v for k, v in out.items() if v}


def map_training(entry: dict, formatter: dict) -> dict:
    left, right = split_header(entry.get("header", ""))
    start, end, _ = parse_date_range(entry.get("meta") or entry.get("header") or "")
    out = {}
    put(out, formatter, "training_experience", "training_name", strip_dates(left))
    put(out, formatter, "training_experience", "training_org", first_segment(strip_dates(right)))
    put(out, formatter, "training_experience", "start_time", start)
    put(out, formatter, "training_experience", "end_time", end)
    put(out, formatter, "training_experience", "training_description",
        join_bullets(entry.get("bullets")))
    return {k: v for k, v in out.items() if v}


def map_paper(entry: dict, formatter: dict) -> dict:
    left, right = split_header(entry.get("header", ""))
    start, _, _ = parse_date_range(entry.get("meta") or entry.get("header") or "")
    out = {}
    put(out, formatter, "papers_and_works", "paper_name", strip_dates(left))
    put(out, formatter, "papers_and_works", "publication_date", start)
    put(out, formatter, "papers_and_works", "journal_name", first_segment(strip_dates(right)))
    for word in ("SCI", "EI", "CSSCI", "北大核心", "核心", "CSCD"):
        if word.lower() in (left + right).lower():
            put(out, formatter, "papers_and_works", "journal_level", word)
            break
    put(out, formatter, "papers_and_works", "paper_description",
        join_bullets(entry.get("bullets")))
    return {k: v for k, v in out.items() if v}


def map_patent(entry: dict, formatter: dict) -> dict:
    left, right = split_header(entry.get("header", ""))
    start, _, _ = parse_date_range(entry.get("meta") or entry.get("header") or "")
    out = {}
    put(out, formatter, "patent", "patent_name", strip_dates(left))
    put(out, formatter, "patent", "publication_date", start)
    number = re.search(r"[A-Za-z]?\d{8,}", left + " " + right + " " + entry.get("meta", ""))
    if number:
        put(out, formatter, "patent", "patent_number", number.group(0))
    for word in ("发明专利", "实用新型", "外观设计"):
        if word in left + right:
            put(out, formatter, "patent", "patent_type", word)
            break
    put(out, formatter, "patent", "patent_description", join_bullets(entry.get("bullets")))
    return {k: v for k, v in out.items() if v}


def map_self_evaluation(text: str) -> dict:
    return {"self_evaluation": clean(text)} if clean(text) else {}


ENTRY_MAPPERS = {
    "education_background": lambda e, f: map_education(e, f),
    "internship_experience": lambda e, f: map_work(e, f, "internship_experience"),
    "work_experience": lambda e, f: map_work(e, f, "work_experience"),
    "project_experience": lambda e, f: map_project(e, f),
    "cadre_experience": lambda e, f: map_cadre(e, f),
    "rewards_and_punishments": lambda e, f: map_award(e, f),
    "language_proficiency": lambda e, f: map_language(e, f),
    "computer_skills": lambda e, f: map_computer(e, f),
    "certificates": lambda e, f: map_certificate(e, f),
    "family_situation": lambda e, f: map_family(e, f),
    "training_experience": lambda e, f: map_training(e, f),
    "papers_and_works": lambda e, f: map_paper(e, f),
    "patent": lambda e, f: map_patent(e, f),
}


def build_payload(data: dict, target_name: str = "") -> dict:
    schema = get_schema()
    formatter = schema["formatter"]
    basics = (data or {}).get("basics") or {}
    payload: dict = {}
    warnings: list[str] = []
    counts: dict[str, int] = {}

    for src, target in BASIC_MAP.items():
        value = basics.get(src)
        if value:
            put(payload, formatter, "basic", target, value)
    if basics.get("city") and not payload.get("current_residence"):
        put(payload, formatter, "basic", "current_residence", basics["city"])
    elif basics.get("city"):
        warnings.append(f"「城市」{clean(basics['city'])} 没有单独字段，塔塔里已用通信地址占位")
    if basics.get("links"):
        warnings.append("主页 / 作品链接在塔塔基础信息里没有对应字段，未同步")
    if basics.get("photo"):
        warnings.append("证件照不随简历数据同步，需要在网申页面单独上传")

    intention = map_job_intention(basics, formatter)
    if intention:
        payload["job_intention"] = [intention]
        counts["job_intention"] = 1

    for section in (data or {}).get("sections") or []:
        if section.get("hidden"):
            continue
        title = clean(section.get("title"))
        targets = resolve_targets(title)
        text = clean(section.get("text"))
        is_text = section.get("type") == "text" or not section.get("entries")

        if is_text and text:
            if re.search(r"概要|简介", title):
                warnings.append(f"「{title}」是简历摘要，塔塔没有对应字段，未同步；姓名、电话、政治面貌这些基本信息会单独写进塔塔")
                continue
            if (targets and targets[0] in ("self_evaluation", "__skill_text")) \
                    or re.search(r"自我|评价|描述|技能", title):
                items = map_self_evaluation(text)
                if items:
                    payload.setdefault("self_evaluation", []).append(items)
                    counts["self_evaluation"] = counts.get("self_evaluation", 0) + 1
                warnings.append(
                    f"「{title}」是长文本，塔塔没有对应的自由文本模块，已整段放进「自我描述」；"
                    "要填到具体技能/证书字段，得在塔塔简历里再拆一次"
                )
                continue
            warnings.append(f"「{title}」是长文本，塔塔没有对应的自由文本模块，未同步")
            continue

        if not targets:
            if section.get("text") or section.get("entries"):
                warnings.append(f"「{title or '未命名章节'}」没有对应的塔塔模块，未同步")
            continue

        for entry in section.get("entries") or []:
            header = clean(entry.get("header"))
            meta = clean(entry.get("meta"))
            bullets = entry.get("bullets") or []
            if not (header or meta or bullets):
                continue
            target = targets[0]
            if target == "__work_or_internship":
                target = "cadre_experience" if looks_like_campus(header) else "internship_experience"
            left, right = split_header(header)
            if target in ("internship_experience", "work_experience", "cadre_experience") \
                    and not meta and not bullets and not right:
                warnings.append(f"「{title}」里有一行没有职位和日期，像是上一条的续行，已跳过：{header[:24]}")
                continue
            mapper = ENTRY_MAPPERS.get(target)
            if not mapper:
                if text := join_bullets(bullets):
                    payload.setdefault("self_evaluation", []).append({"self_evaluation": text})
                    counts["self_evaluation"] = counts.get("self_evaluation", 0) + 1
                continue
            item = mapper(entry, formatter)
            if item:
                payload.setdefault(target, []).append(item)
                counts[target] = counts.get(target, 0) + 1

    # 独立网申表单的填写值：只覆盖用户明确填过的字段，
    # 不把空值覆盖回简历映射出来的内容。
    online = (data or {}).get("online")
    if not isinstance(online, dict):
        online = {}
    online_basic = online.get("basic")
    if not isinstance(online_basic, dict):
        online_basic = {}
    for key, value in online_basic.items():
        if key == "resume_name" or not isinstance(value, (str, int, float)):
            continue
        if key in formatter and clean(value):
            field = {}
            put(field, formatter, "basic", key, value)
            if field.get(key):
                payload[key] = field[key]
    online_modules = online.get("modules")
    if not isinstance(online_modules, dict):
        online_modules = {}
    for key, entries in online_modules.items():
        if key not in formatter or not isinstance(entries, list):
            continue
        kept = []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            item = {}
            for field, value in entry.items():
                put(item, formatter, key, field, value)
            if item:
                kept.append(item)
        if kept:
            payload[key] = kept

    # 丢掉空模块；每个条目至少有一个非空字段
    for key in list(payload.keys()):
        value = payload[key]
        if isinstance(value, list):
            kept = [v for v in value if isinstance(v, dict) and any(clean(x) for x in v.values())]
            if key != "job_intention":
                payload[key] = kept
            if not kept:
                payload.pop(key, None)
                counts.pop(key, None)

    online_name = clean(online_basic.get("name"))
    name = clean(target_name) or f"工作台-{online_name or clean(basics.get('name')) or '简历'}"
    payload["resume_name"] = name[:10]
    return {
        "payload": payload,
        "warnings": warnings,
        "counts": counts,
        "resume_name": payload["resume_name"],
        "schema_source": schema.get("source", ""),
        "schema_fetched_at": schema.get("fetched_at", ""),
    }


def summarize(built: dict) -> dict:
    payload = built["payload"]
    summary = []
    for key, name in MODULE_NAMES.items():
        if payload.get(key):
            summary.append({"key": key, "name": name, "count": len(payload[key])})
    basic_count = sum(1 for k, v in payload.items()
                      if k != "resume_name" and not isinstance(v, list) and clean(v))
    return {
        "resume_name": built["resume_name"],
        "basic_count": basic_count,
        "modules": summary,
        "warnings": built["warnings"],
        "total_fields": basic_count + sum(m["count"] for m in summary),
        "schema_source": built["schema_source"],
        "schema_fetched_at": built["schema_fetched_at"],
    }


def form_values(data: dict) -> dict:
    """给独立网申表单预填：只取当前简历映射结果，不读取 online 覆盖值。"""
    schema = schema_summary()
    base = dict(data or {})
    base.pop("online", None)
    payload = build_payload(base)["payload"]
    basic = {}
    for field in schema.get("basic") or []:
        key = field["key"]
        value = payload.get(key)
        basic[key] = clean(value) if isinstance(value, (str, int, float)) else ""
    modules = {}
    for module in schema.get("modules") or []:
        key = module["key"]
        raw = payload.get(key) or []
        items = []
        if isinstance(raw, list):
            for entry in raw:
                if isinstance(entry, dict):
                    items.append({
                        field["key"]: clean(entry.get(field["key"]))
                        for field in module.get("fields") or []
                    })
        modules[key] = items
    return {"schema": schema, "basic": basic, "modules": modules}


def preview(data: dict, target_name: str = "") -> dict:
    return summarize(build_payload(data, target_name))
