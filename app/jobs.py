r"""岗位库：导入宣讲会岗位 + 非校内招聘公告、按学校检索、对单份简历批量打分。

数据来源是爬虫项目产出的 jobs.json / jobs-platform.json / jobs-online.json：
- 宣讲会：旧版湖南目录（湖南）、<仓库根目录>\湖北\project（湖北）、<仓库根目录>\江西\project（江西，
  含 jobs-platform.json：江西理工 lectureDetail 接口岗位、省平台双选会单位表）；
- 非校内招聘公告：<仓库根目录>\非校内招聘信息，一行一条企业自主发布的岗位
  （江西另有 jobs-online.json：省平台三校 job/search 在线职位）。
两池都进同一个表，靠 kind 字段区分（宣讲会 / 非校内），学校筛选、统计都按 kind 拆开；
同一企业同一岗位名在两边都出现时各留各的，不跨类合并，避免一边的口径覆盖另一边。
导入是未结束岗位的全量替换；已结束的宣讲会保留在库里，不随场次过期消失。每次爬虫重跑后调一次 /api/jobs/sync 即可。
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
from datetime import datetime
from pathlib import Path

from . import db, llm
from .analysis import EDU_LEVELS, _contains, extract_terms, _verdict
from .parsing import plain_text
from .textnorm import clean_company

BASE_DIR = Path(__file__).resolve().parent.parent

KIND_XUAN = "宣讲会"
KIND_OFF = "非校内"

# jobs.json 的候选位置：先读 .env 里的 JOBS_SOURCE（可多个，英文逗号分隔），
# 否则把湖南、湖北、江西三地的文件都读进来合并成一个岗位池。
DEFAULT_SOURCES = (
    Path(r"旧版湖南目录\jobs.json"),                          # 湖南宣讲会
    Path(r"<仓库根目录>\湖北\project\jobs.json"),                    # 湖北宣讲会
    Path(r"<仓库根目录>\江西\project\jobs.json"),                    # 江西宣讲会（云就业详情页）
    Path(r"<仓库根目录>\江西\project\jobs-platform.json"),           # 江西宣讲会（江西理工接口 + 省平台双选会单位表）
    Path(r"<仓库根目录>\非校内招聘信息\湖北\jobs.json"),              # 湖北非校内招聘公告
    Path(r"<仓库根目录>\非校内招聘信息\湖南\jobs.json"),              # 湖南非校内招聘公告
    Path(r"<仓库根目录>\非校内招聘信息\江西\jobs.json"),              # 江西非校内招聘公告
    Path(r"<仓库根目录>\非校内招聘信息\江西\jobs-online.json"),        # 江西非校内在线职位（省平台三校 job/search）
    BASE_DIR.parent / "wang_jiuye" / "jobs.json",
    BASE_DIR / "data" / "jobs.json",
    Path(r"旧版湖南目录\jobs_history.json"),   # 已结束宣讲会（场次过期后留档）
    Path(r"<仓库根目录>\湖北\project\jobs_history.json"),
    Path(r"<仓库根目录>\江西\project\jobs_history.json"),
)


def source_paths() -> list[Path]:
    llm._load_env()  # 复用已有的 .env 读取，避免再写一份
    custom = os.environ.get("JOBS_SOURCE", "").strip()
    if custom:
        return [p for p in (Path(x.strip()) for x in custom.split(",")) if p.exists()]
    return [p for p in DEFAULT_SOURCES if p.exists()]


def _signature(paths: list[Path]) -> str:
    """文件集合 + 各自修改时间；任一变化都触发重新导入。"""
    return " | ".join(
        f"{p}@{datetime.fromtimestamp(p.stat().st_mtime):%Y-%m-%d %H:%M:%S}" for p in paths
    )


def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(db.DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with _conn() as conn:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS jobs(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kind TEXT DEFAULT '宣讲会',
                school TEXT NOT NULL, company TEXT DEFAULT '', date TEXT DEFAULT '',
                time TEXT DEFAULT '', loc TEXT DEFAULT '', event_url TEXT DEFAULT '',
                title TEXT NOT NULL, salary TEXT DEFAULT '', degree TEXT DEFAULT '',
                majors TEXT DEFAULT '', city TEXT DEFAULT '', headcount TEXT DEFAULT '',
                descript TEXT DEFAULT '', require TEXT DEFAULT '', keywords TEXT DEFAULT '',
                welfare TEXT DEFAULT '', publish_id TEXT DEFAULT '', job_url TEXT DEFAULT ''
            )"""
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_school ON jobs(school)")
        # 老库没有 kind 列，先补列再建索引（默认按宣讲会算；下次 sync 会全量重写）
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(jobs)").fetchall()}
        if "kind" not in cols:
            conn.execute("ALTER TABLE jobs ADD COLUMN kind TEXT DEFAULT '宣讲会'")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_kind ON jobs(kind, school)")
        # 已结束/未开始筛选按 kind + date + time 走，补一个组合索引；老库启动时自动建。
        conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_kind_date ON jobs(kind, date, time)")
        conn.execute(
            """CREATE TABLE IF NOT EXISTS jobs_meta(
                key TEXT PRIMARY KEY, value TEXT DEFAULT ''
            )"""
        )


def _meta(key: str, value: str | None = None) -> str:
    with _conn() as conn:
        if value is None:
            row = conn.execute("SELECT value FROM jobs_meta WHERE key=?", (key,)).fetchone()
            return row["value"] if row else ""
        conn.execute(
            "INSERT INTO jobs_meta(key,value) VALUES(?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )
        return value


def _kind_of(path: Path) -> str:
    return KIND_OFF if "非校内" in str(path) else KIND_XUAN


def is_past(date: str, time: str = "") -> bool:
    """场次是否已开场：日期早于今天，或就是今天且已到开场时间。"""
    d = (date or "").strip()
    if not d:
        return False
    try:
        day = datetime.strptime(d, "%Y-%m-%d")
    except ValueError:
        return False
    now = datetime.now()
    if day.date() != now.date():
        return day.date() < now.date()
    hm = (time or "").strip()
    if not hm:
        return False
    try:
        hh, mi = hm.split(":")[:2]
        return day.replace(hour=int(hh), minute=int(mi)) <= now
    except (ValueError, TypeError):
        return False


def _past_expr() -> tuple[str, list[str]]:
    """SQL 里判「已开场」的条件：日期早于今天，或今天且时间不晚于当前。"""
    now = datetime.now()
    today = now.strftime("%Y-%m-%d")
    return ("(date < ? OR (date = ? AND time <> '' AND time <= ?))",
            [today, today, now.strftime("%H:%M")])


def _job_key(row) -> tuple:
    """投递记录 ↔ 岗位的稳定匹配键：学校 + 企业 + 岗位 + 日期/时间/地点 + 分类。"""
    return (
        (row["kind"] or KIND_XUAN).strip(),
        (row["school"] or "").strip(),
        (row["title"] or "").strip(),
        (row["date"] or "").strip(),
        (row["time"] or "").strip(),
        (row["loc"] or "").strip(),
        clean_company(row["company"] or "", row["school"] or ""),
    )


def _rebind_applications(conn) -> int:
    """全量重导后岗位 id 会变；按稳定键把投递记录接回新 id，顺带统一企业名。"""
    index: dict[tuple, int] = {}
    for row in conn.execute("SELECT * FROM jobs").fetchall():
        index.setdefault(_job_key(row), row["id"])
    rebound = 0
    for app in conn.execute("SELECT * FROM applications").fetchall():
        key = _job_key(app)
        new_id = index.get(key)
        company = clean_company(app["company"] or "")
        if new_id and new_id != app["job_id"]:
            conn.execute(
                "UPDATE applications SET job_id=?, company=?, updated_at=? WHERE id=?",
                (new_id, company, datetime.now().strftime("%Y-%m-%d %H:%M:%S"), app["id"]),
            )
            rebound += 1
        elif company != (app["company"] or ""):
            conn.execute("UPDATE applications SET company=? WHERE id=?", (company, app["id"]))
    return rebound


def sync() -> dict:
    """把（湖南 / 湖北 / 江西 × 宣讲会 / 非校内 + 历史留档）多份 JSON 全量导入 SQLite。"""
    paths = source_paths()
    if not paths:
        return {"ok": False, "reason": "找不到 jobs.json，先跑对应的爬虫"}

    recs, events, updated_at = [], {KIND_XUAN: 0, KIND_OFF: 0}, ""
    for src in paths:
        kind = _kind_of(src)
        payload = json.loads(src.read_text(encoding="utf-8"))
        items = payload.get("data") or []
        events[kind] += len(items)
        if "jobs_history" not in src.name:
            updated_at = max(updated_at, payload.get("updated_at") or "")
        for ev in items:
            for job in ev.get("jobs") or []:
                recs.append({
                    "kind": kind,
                    "school": ev.get("school", ""), "company": clean_company(ev.get("company", ""), ev.get("school", "")),
                    "date": ev.get("date", ""), "time": ev.get("time", ""),
                    "loc": ev.get("loc", ""), "event_url": ev.get("url", ""),
                    "title": job.get("title", ""), "salary": job.get("salary", ""),
                    "degree": job.get("degree", ""), "majors": "、".join(job.get("majors") or []),
                    "city": job.get("city", ""), "headcount": job.get("headcount", ""),
                    "descript": job.get("descript", ""), "require": job.get("require", ""),
                    "keywords": job.get("keywords", ""), "welfare": job.get("welfare", ""),
                    "publish_id": job.get("publish_id", ""), "job_url": job.get("job_url", ""),
                })

    # 两类分开存、分开筛：宣讲会保持原有场次/时间/地点口径，
    # 非校内保留企业自主发布的岗位；不做跨类合并，避免一边的口径覆盖另一边。
    columns = ("kind", "school", "company", "date", "time", "loc", "event_url", "title",
               "salary", "degree", "majors", "city", "headcount", "descript", "require",
               "keywords", "welfare", "publish_id", "job_url")
    unique, seen = [], set()
    for rec in recs:
        key = _job_key(rec)
        if key in seen:
            continue
        seen.add(key)
        unique.append(rec)

    with _conn() as conn:
        # 已结束的宣讲会保留在库里：全量替换只换未开场和已抓到的部分，历史不随场次过期消失。
        for row in conn.execute("SELECT * FROM jobs WHERE kind = ?", (KIND_XUAN,)).fetchall():
            if not is_past(row["date"], row["time"]):
                continue
            key = _job_key(row)
            if key in seen:
                continue
            seen.add(key)
            unique.append({c: row[c] or "" for c in columns})
        recs = unique
        values = [tuple(rec.get(c, "") for c in columns) for rec in recs]
        conn.execute("DELETE FROM jobs")
        conn.executemany(
            f"INSERT INTO jobs({','.join(columns)}) VALUES({','.join('?' * len(columns))})",
            values,
        )
        rebound = _rebind_applications(conn)
    _meta("source", " | ".join(str(p) for p in paths))
    _meta("source_mtime", _signature(paths))
    _meta("updated_at", updated_at)
    _meta("kinds_events", json.dumps(events, ensure_ascii=False))

    per_kind = {}
    for rec in recs:
        per_kind[rec["kind"]] = per_kind.get(rec["kind"], 0) + 1
    return {
        "ok": True,
        "count": len(values),
        "kinds": {
            kind: {"jobs": per_kind.get(kind, 0), "events": events[kind]}
            for kind in (KIND_XUAN, KIND_OFF)
        },
        "source": " | ".join(str(p) for p in paths),
        "sources": [str(p) for p in paths],
        "rebound_applications": rebound,
        "data_updated_at": updated_at,
    }


def sync_if_stale() -> dict:
    """启动时用：jobs.json 变了才重新导入，省掉手工点「同步岗位数据」。"""
    paths = source_paths()
    if not paths:
        return {"ok": False, "reason": "找不到 jobs.json"}
    sig = _signature(paths)
    with _conn() as conn:
        total = conn.execute("SELECT COUNT(*) AS n FROM jobs").fetchone()["n"]
    if total and _meta("source_mtime") == sig:
        return {"ok": True, "skipped": True, "count": total}
    return sync()


def stats() -> dict:
    expr, ps = _past_expr()
    with _conn() as conn:
        total = conn.execute("SELECT COUNT(*) c FROM jobs").fetchone()["c"]
        kinds = {r["kind"] or KIND_XUAN: r["n"] for r in conn.execute(
            "SELECT kind, COUNT(*) n FROM jobs GROUP BY kind")}
        past_n = conn.execute(
            "SELECT COUNT(*) c FROM jobs WHERE kind=? AND " + expr, [KIND_XUAN] + ps
        ).fetchone()["c"]
        event_expr = "COUNT(DISTINCT school||'|'||company||'|'||date||'|'||time||'|'||loc)"
        xuan_events = conn.execute(
            "SELECT " + event_expr + " c FROM jobs WHERE kind=?", (KIND_XUAN,)
        ).fetchone()["c"]
        xuan_past_events = conn.execute(
            "SELECT " + event_expr + " c FROM jobs WHERE kind=? AND " + expr, [KIND_XUAN] + ps
        ).fetchone()["c"]
        off_events = conn.execute(
            "SELECT " + event_expr + " c FROM jobs WHERE kind=?", (KIND_OFF,)
        ).fetchone()["c"]
        schools = conn.execute(
            "SELECT school, COUNT(*) jobs, "
            "SUM(CASE WHEN kind=? THEN 1 ELSE 0 END) xuan, "
            "SUM(CASE WHEN kind=? THEN 1 ELSE 0 END) off, "
            "SUM(CASE WHEN kind=? AND " + expr + " THEN 1 ELSE 0 END) xuan_past, "
            "SUM(CASE WHEN kind=? AND NOT (" + expr + ") THEN 1 ELSE 0 END) xuan_now, "
            "COUNT(DISTINCT company) companies, MIN(date) next_date "
            "FROM jobs GROUP BY school ORDER BY jobs DESC",
            [KIND_XUAN, KIND_OFF, KIND_XUAN] + ps + [KIND_XUAN] + ps
        ).fetchall()
    xuan_jobs = kinds.get(KIND_XUAN, 0)
    off_jobs = kinds.get(KIND_OFF, 0)
    return {
        "total": total,
        "kinds": {
            KIND_XUAN: {
                "jobs": xuan_jobs, "events": xuan_events,
                "past": past_n, "upcoming": xuan_jobs - past_n,
                "events_past": xuan_past_events,
                "events_upcoming": xuan_events - xuan_past_events,
            },
            KIND_OFF: {
                "jobs": off_jobs, "events": off_events,
                "past": 0, "upcoming": off_jobs,
                "events_past": 0, "events_upcoming": off_events,
            },
        },
        "schools": [dict(s) for s in schools],
        "updated_at": _meta("updated_at"),
        "source": _meta("source"),
        "synced_mtime": _meta("source_mtime"),
    }


def rows(school: str = "", keyword: str = "", kind: str = "",
         limit: int = 120, offset: int = 0, status: str = "") -> tuple[list[dict], int]:
    sql = "SELECT * FROM jobs"
    where, params = [], []
    if school:
        where.append("school = ?")
        params.append(school)
    if kind:
        where.append("kind = ?")
        params.append(kind)
    if status in ("past", "upcoming"):
        expr, ps = _past_expr()
        where.append(expr if status == "past" else "NOT " + expr)
        params.extend(ps)
        if not kind:
            where.append("kind = ?")
            params.append(KIND_XUAN)
    if keyword:
        like = f"%{keyword}%"
        where.append("(title LIKE ? OR company LIKE ? OR majors LIKE ? OR city LIKE ?)")
        params.extend([like, like, like, like])
    if where:
        sql += " WHERE " + " AND ".join(where)
    with _conn() as conn:
        total = conn.execute(sql.replace("SELECT *", "SELECT COUNT(*) c"), params).fetchone()["c"]
        if status == "past":
            sql += " ORDER BY date DESC, time DESC, salary DESC LIMIT ? OFFSET ?"
            extra = []
        elif status == "upcoming":
            sql += " ORDER BY date, time, salary DESC LIMIT ? OFFSET ?"
            extra = []
        else:
            sql += (" ORDER BY CASE WHEN kind = ? AND date < ? THEN 1 ELSE 0 END, "
                    "date, time, salary DESC LIMIT ? OFFSET ?")
            extra = [KIND_XUAN, datetime.now().strftime("%Y-%m-%d")]
        rows = conn.execute(sql, params + extra + [limit, offset]).fetchall()
    out = []
    for r in rows:
        item = dict(r)
        item["past"] = 1 if is_past(item.get("date", ""), item.get("time", "")) else 0
        out.append(item)
    return out, total


def get(job_id: int) -> dict | None:
    with _conn() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    return dict(row) if row else None


def jd_text(job: dict) -> str:
    """把一条岗位拼成可分析、可粘贴的 JD 文本。"""
    kind = job.get("kind") or KIND_XUAN
    lines = [f"【岗位】{job['title']}"]
    meta = f"【企业】{job.get('company') or '未标注'}"
    if job.get("school"):
        if kind == KIND_XUAN:
            meta += f"（{job['school']} 宣讲会 {job.get('date', '')} {job.get('time', '')}"
            meta += "，已结束）" if is_past(job.get("date", ""), job.get("time", "")) else "）"
        else:
            meta += f"（{job['school']} 非校内招聘 {job.get('date', '')} 发布）"
    lines.append(meta)
    if kind == KIND_OFF:
        lines.append("【来源】企业直接发布在高校就业网，不开宣讲会")
    for label, key in (("工作地", "city"), ("薪资", "salary")):
        if job.get(key):
            lines.append(f"【{label}】{job[key]}")
    if job.get("degree"):
        lines.append(f"【学历要求】{job['degree']}")
    if job.get("majors"):
        lines.append(f"【需求专业】{job['majors']}")
    if job.get("headcount"):
        lines.append(f"【招聘人数】{job['headcount']} 人")
    if job.get("require"):
        lines.append(f"【任职要求】\n{job['require']}")
    if job.get("descript"):
        lines.append(f"【岗位职责】\n{job['descript']}")
    return "\n".join(lines)


# ---- 简历侧的三个信号：专业、学历、意向城市 ----

DEGREE_WORDS = ("博士", "硕士", "研究生", "本科", "学士", "大专", "专科")


def resume_major(data: dict) -> str:
    basics = data.get("basics") or {}
    if (basics.get("major") or "").strip():
        return basics["major"].strip()
    for sec in data.get("sections", []):
        if sec.get("hidden"):
            continue
        if "教育" not in (sec.get("title") or ""):
            continue
        for entry in sec.get("entries", []):
            header = entry.get("header") or ""
            tail = header.split("|")[-1]
            tail = re.sub(r"[（(][^）)]*[）)]", "", tail)
            for word in DEGREE_WORDS:
                tail = tail.replace(word, "")
            tail = tail.strip(" ·-/|")
            if tail:
                return tail
    return ""


def resume_degree(data: dict) -> tuple[int, str]:
    """返回 (等级, 原文)。等级取简历里出现的最高学历。"""
    basics = data.get("basics") or {}
    explicit = (basics.get("degree") or "").strip()
    if explicit:
        for key, level in EDU_LEVELS.items():
            if key in explicit:
                return level, explicit
    best, word = 0, ""
    for key, level in EDU_LEVELS.items():
        if key in plain_text(data) and level > best:
            best, word = level, key
    return best, word


def _norm_major(name: str) -> str:
    name = re.sub(r"[（(][^）)]*[）)]", "", name or "")
    name = re.sub(r"(大类|类|专业)$", "", name.strip())
    return name.strip()


def major_match(resume: str, job_majors: list[str]) -> bool:
    r = _norm_major(resume)
    if not r:
        return False
    for item in job_majors:
        j = _norm_major(item)
        if not j:
            continue
        if r in j or j in r:
            return True
    return False


def _degree_need(text: str) -> int:
    if not text or "不限" in text:
        return 0
    levels = [v for k, v in EDU_LEVELS.items() if k in text]
    if not levels:
        return 0
    # 「本科及以上」按最高档卡；「本科、硕士」这种并列按最低档放行
    if "及以上" in text or "以上" in text:
        return max(levels)
    return min(levels)


def match_one(data: dict, job: dict) -> dict:
    """岗位 → 简历打分。门槛先行，再算维度。"""
    text = plain_text(data).lower()
    major = resume_major(data)
    level, level_word = resume_degree(data)
    resume_city = (data.get("basics") or {}).get("intent_city") or (data.get("basics") or {}).get("city") or ""

    gates: list[dict] = []
    need = _degree_need(job.get("degree", ""))
    if job.get("degree"):
        if need == 0:
            gates.append({"name": "学历", "requirement": job["degree"], "status": "pass",
                          "note": "岗位不限学历"})
        elif level >= need:
            gates.append({"name": "学历", "requirement": job["degree"], "status": "pass",
                          "note": f"简历为{level_word or '未标明学历'}"})
        elif level == 0:
            gates.append({"name": "学历", "requirement": job["degree"], "status": "unknown",
                          "note": "简历没写学历，补上后才能判断"})
        else:
            gates.append({"name": "学历", "requirement": job["degree"], "status": "fail",
                          "note": f"简历为{level_word}，低于岗位要求"})

    job_majors = [m for m in (job.get("majors") or "").split("、") if m]
    major_status = "unknown"
    if not job_majors:
        gates.append({"name": "专业", "requirement": "不限", "status": "pass", "note": "岗位未限定专业"})
        major_status = "pass"
    elif not major:
        gates.append({"name": "专业", "requirement": "、".join(job_majors[:3]),
                      "status": "unknown", "note": "简历没识别到专业，在教育经历里补一句"})
    elif major_match(major, job_majors):
        gates.append({"name": "专业", "requirement": "、".join(job_majors[:3]), "status": "pass",
                      "note": f"简历专业：{major}"})
        major_status = "pass"
    else:
        gates.append({"name": "专业", "requirement": "、".join(job_majors[:3]), "status": "unknown",
                      "note": f"简历专业是{major}，不在需求专业里，跨专业能否投递需自行确认"})

    job_city = (job.get("city") or "").strip()
    city_score, city_state = 70, "none"
    if job_city:
        if not resume_city:
            city_state = "missing"
            gates.append({"name": "工作地", "requirement": job_city, "status": "unknown",
                          "note": "简历没填城市或意向城市"})
        elif resume_city in job_city or any(resume_city in c for c in job_city.split()):
            city_state = "pass"
            gates.append({"name": "工作地", "requirement": job_city, "status": "pass",
                          "note": f"与意向城市 {resume_city} 一致"})
        else:
            city_state = "mismatch"
            gates.append({"name": "工作地", "requirement": job_city, "status": "unknown",
                          "note": f"意向城市 {resume_city}，岗位在 {job_city}"})

    # 岗位全文的术语，和简历文本比对
    jd = " ".join(filter(None, [
        job.get("title", ""), job.get("require", ""), job.get("descript", ""),
        job.get("majors", ""), job.get("keywords", ""),
    ]))
    terms = extract_terms(jd)
    hit = [t for t in terms if _contains(text, t)]
    cover = round(len(hit) / len(terms) * 100) if terms else 0
    # 术语太少时命中率不可信（土木、材料这类岗位现有的词表本来就抽不出几个词），
    # 按证据量打折：6 个词以上才算满权重。
    keyword_score = round(cover * min(1, len(terms) / 6)) if terms else 0

    if not job_majors:
        major_score = 65          # 不限专业：中性偏正
    elif major_status == "pass":
        major_score = 100         # 专业明确命中
    elif not major:
        major_score = 50          # 简历没写专业
    else:
        major_score = 25          # 岗位限了专业但简历不在其中

    if not job.get("degree") or need == 0:
        degree_score = 100
    elif level >= need:
        degree_score = 100
    elif level == 0:
        degree_score = 50
    else:
        degree_score = 0

    city_score = {"pass": 100, "missing": 55, "mismatch": 40, "none": 70}[city_state]
    score = round(keyword_score * 0.20 + major_score * 0.45 + degree_score * 0.20 + city_score * 0.15)
    gate_failed = any(g["status"] == "fail" for g in gates)
    return {
        "score": 0 if gate_failed else score,
        "verdict": _verdict(score, gate_failed),
        "gates": gates,
        "hit": hit[:12],
        "missing": [t for t in terms if t not in hit][:12],
        "terms": len(terms),
        "keyword_score": keyword_score,
    }


def query(school: str = "", keyword: str = "", limit: int = 120, offset: int = 0,
          data: dict | None = None, kind: str = "", status: str = "") -> dict:
    if data:
        # 带简历时要先对全部命中岗位打分再排序，分页不能先切后排
        items, total = rows(school, keyword, kind, limit=1000, offset=0, status=status)
    else:
        items, total = rows(school, keyword, kind, limit, offset, status=status)
    out = []
    for job in items:
        item = {
            "id": job["id"], "kind": job.get("kind") or KIND_XUAN,
            "school": job["school"], "company": job["company"],
            "date": job["date"], "time": job["time"], "loc": job["loc"],
            "event_url": job["event_url"], "title": job["title"], "salary": job["salary"],
            "degree": job["degree"], "majors": job["majors"], "city": job["city"],
            "headcount": job["headcount"], "keywords": job["keywords"],
            "welfare": job["welfare"], "job_url": job["job_url"],
            "has_detail": bool(job["require"] or job["descript"]),
            "past": job.get("past", 0),
        }
        if data:
            item["match"] = match_one(data, job)
        out.append(item)
    if data:
        out.sort(key=lambda x: (-x["match"]["score"], x["date"]))
        out = out[offset:offset + limit]
    return {"items": out, "total": total, "kind": kind}
