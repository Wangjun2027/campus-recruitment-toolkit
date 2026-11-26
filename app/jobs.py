r"""岗位库：导入宣讲会岗位 + 校内岗位 + 非校内招聘公告，按学校检索、对单份简历批量打分。

数据来源是爬虫项目产出的 jobs.json / jobs-platform.json / jobs-online.json：
- 校内岗位：<仓库根目录>\{湖南,湖北,江西}\校内岗位\jobs.json，独立爬虫产出的扁平岗位记录，
  与宣讲会/双选会 data.json 完全解耦；
- 宣讲会：<仓库根目录>\宣讲会岗位归档\{湖南,湖北,江西}\jobs.json 及江西 jobs-platform.json，
  是原宣讲会爬虫岗位数据的冻结快照；事件爬虫目录只抓时间地点，不再产出岗位；
- 非校内招聘公告：<仓库根目录>\非校内招聘信息，一行一条企业自主发布的岗位
  （江西另有 jobs-online.json：省平台三校 job/search 在线职位）。
三类都进同一个表，靠 kind 字段区分（校内 / 宣讲会 / 非校内），学校筛选、统计都按 kind 拆开；
同一企业同一岗位名在两边都出现时各留各的，不跨类合并，避免一边的口径覆盖另一边。
导入是未结束岗位的全量替换；已结束的宣讲会保留在库里，不随场次过期消失。每次爬虫重跑后调一次 /api/jobs/sync 即可。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path

from . import companies as company_index, db, llm
from .analysis import (EDU_LEVELS, _contains, education_major_name, extract_terms,
                       looks_like_institution, _verdict, _degree_from_text)
from .parsing import plain_text
from .textnorm import clean_company

BASE_DIR = Path(__file__).resolve().parent.parent
ROOT_DIR = BASE_DIR.parent  # <仓库根目录>：数据都挂在它下面，换盘符/换机器不用改代码

KIND_XUAN = "宣讲会"
KIND_OFF = "非校内"
KIND_CAMPUS = "校内"

# 数据源清单一处维护：jobkit/sources.json 是爬虫索引和工作台共用的那份。
# 读不到时退回内置的相对路径，保证单独拷走工作台也能起。
SOURCE_MANIFEST = ROOT_DIR / "jobkit" / "sources.json"

_FALLBACK_SOURCES = (
    r"湖南\校内岗位\jobs.json",                  # 湖南校内岗位（独立爬虫）
    r"湖北\校内岗位\jobs.json",                  # 湖北校内岗位（独立爬虫）
    r"江西\校内岗位\jobs.json",                  # 江西校内岗位（独立爬虫）
    r"宣讲会岗位归档\湖南\jobs.json",              # 湖南宣讲会岗位（冻结快照）
    r"宣讲会岗位归档\湖北\jobs.json",              # 湖北宣讲会岗位（冻结快照）
    r"宣讲会岗位归档\江西\jobs.json",              # 江西宣讲会岗位（冻结快照）
    r"宣讲会岗位归档\江西\jobs-platform.json",     # 江西宣讲会补充岗位（冻结快照）
    r"非校内招聘信息\湖北\jobs.json",
    r"非校内招聘信息\湖南\jobs.json",
    r"非校内招聘信息\江西\jobs.json",
    r"非校内招聘信息\江西\jobs-online.json",
    r"宣讲会岗位归档\湖南\jobs_history.json",      # 已结束宣讲会（场次过期后留档）
    r"宣讲会岗位归档\湖北\jobs_history.json",
    r"宣讲会岗位归档\江西\jobs_history.json",
)


def default_sources() -> tuple[Path, ...]:
    """岗位数据源清单：优先读 jobkit 的 sources.json，保持与索引构建同源。"""
    try:
        rows = json.loads(SOURCE_MANIFEST.read_text(encoding="utf-8"))
        paths = [ROOT_DIR / str(row["path"]) for row in rows if isinstance(row, dict) and row.get("path")]
        if paths:
            return tuple(paths)
    except (OSError, ValueError, TypeError):
        pass
    return tuple(ROOT_DIR / rel for rel in _FALLBACK_SOURCES)


DEFAULT_SOURCES = default_sources()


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


def _input_signature(paths: list[Path]) -> str:
    """源文件 + 岗位库索引的签名。索引重算过也要重新导入，否则公司键对不上。"""
    parts = [_signature(paths)]
    index_sig = company_index.index_signature()
    if index_sig:
        parts.append(index_sig)
    return " || ".join(parts)


def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(db.DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


@contextmanager
def _db():
    """连接作用域：提交/回滚后关闭，不把句柄交给 GC。"""
    conn = _conn()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    with _db() as conn:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS jobs(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kind TEXT DEFAULT '宣讲会',
                school TEXT NOT NULL, company TEXT DEFAULT '', date TEXT DEFAULT '',
                time TEXT DEFAULT '', loc TEXT DEFAULT '', event_url TEXT DEFAULT '',
                title TEXT NOT NULL, salary TEXT DEFAULT '', degree TEXT DEFAULT '',
                majors TEXT DEFAULT '', city TEXT DEFAULT '', headcount TEXT DEFAULT '',
                descript TEXT DEFAULT '', require TEXT DEFAULT '', keywords TEXT DEFAULT '',
                welfare TEXT DEFAULT '', publish_id TEXT DEFAULT '', job_url TEXT DEFAULT '',
                company_key TEXT DEFAULT '', company_id TEXT DEFAULT '',
                company_property TEXT DEFAULT '', company_industry TEXT DEFAULT '',
                company_scale TEXT DEFAULT '', company_logo TEXT DEFAULT '',
                schools TEXT DEFAULT '', kinds TEXT DEFAULT ''
            )"""
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_school ON jobs(school)")
        # 老库没有 kind 列，先补列再建索引（默认按宣讲会算；下次 sync 会全量重写）
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(jobs)").fetchall()}
        if "kind" not in cols:
            conn.execute("ALTER TABLE jobs ADD COLUMN kind TEXT DEFAULT '宣讲会'")
        # 公司维度是后加的：老库逐列补，避免要求用户删库重建
        for column in ("company_key", "company_id", "company_property", "company_industry",
                       "company_scale", "company_logo", "schools", "kinds", "terms"):
            if column not in cols:
                conn.execute(f"ALTER TABLE jobs ADD COLUMN {column} TEXT DEFAULT ''")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_kind ON jobs(kind, school)")
        # 已结束/未开始筛选按 kind + date + time 走，补一个组合索引；老库启动时自动建。
        conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_kind_date ON jobs(kind, date, time)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_company ON jobs(company_key)")
        conn.execute(
            """CREATE TABLE IF NOT EXISTS jobs_meta(
                key TEXT PRIMARY KEY, value TEXT DEFAULT ''
            )"""
        )


def _meta(key: str, value: str | None = None, conn=None) -> str:
    """读写 jobs_meta。传入 conn 时复用它，避免在一个读事务里另开连接写同一张库。"""
    if conn is None:
        with _db() as own:
            return _meta(key, value, own)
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
    text = str(path)
    if "校内岗位" in text:
        return KIND_CAMPUS
    return KIND_OFF if "非校内" in text else KIND_XUAN


def _majors_text(value) -> str:
    """统一需求专业字段：兼容 list / 字符串，去掉「【本】【硕】」标签并去重。

    云就业的岗位接口给的是 list；江西理工 jobs-platform.json 给的是
    以「、」分隔的字符串，且每段带「【本】/【硕】」前缀。直接 join 字符串
    会把每个字拆开，显示成「【、本、】、金、属…」，必须在这里收口。
    """
    if isinstance(value, str):
        raw = value
    elif isinstance(value, (list, tuple, set)):
        parts = []
        for item in value:
            if item is None:
                continue
            if isinstance(item, (list, tuple)):
                parts.append(" ".join(str(x).strip() for x in item if x is not None))
            else:
                parts.append(str(item))
        raw = "、".join(parts)
    else:
        return ""
    seen = set()
    out = []
    for part in re.split(r"、", raw):
        part = part.strip()
        part = re.sub(r"^【[本硕博研究生]+】", "", part).strip()
        part = part.strip("、 ")
        if not part or part in seen:
            continue
        seen.add(part)
        out.append(part)
    return "、".join(out)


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


def _school_match(name: str) -> str:
    """按「投放范围」精确匹配学校：schools 用、连接，补上首尾分隔符后做整词比对。

    直接 LIKE '%湖南大学%' 会把「湖南大学」匹配到含同名前缀的其他学校名上，
    因此统一用「、名、」这种带分隔符的整词形式。
    """
    return f"、{name}、"


def _kind_sql(column: str = "kinds") -> str:
    """岗位可能同时来自校内和非校内两条链路，按 kinds 整词匹配，而不是只看 kind。"""
    return f"instr('、' || COALESCE(NULLIF({column}, ''), kind) || '、', ?) > 0"


def _past_expr() -> tuple[str, list[str]]:
    """SQL 里判「已开场」的条件：日期早于今天，或今天且时间不晚于当前。"""
    now = datetime.now()
    today = now.strftime("%Y-%m-%d")
    return ("(date < ? OR (date = ? AND time <> '' AND time <= ?))",
            [today, today, now.strftime("%H:%M")])


def _field(row, key: str) -> str:
    """兼容 sqlite3.Row 与 dict 的取字段：缺列返回空串，不让 KeyError/IndexError 冒出来。"""
    try:
        value = row[key]
    except (KeyError, IndexError):
        return ""
    return "" if value is None else str(value)


def _job_key(row) -> tuple:
    """投递记录 ↔ 岗位的稳定匹配键。

    两类身份口径不同，不能一刀切：
    - 宣讲会按「场次」认身份：同一企业在两所学校各开一场是两条记录，合并会把
      时间地点搞错；
    - 校内 / 非校内按「岗位」认身份：同一条岗位记录既会出现在学校岗位接口里，
      也会出现在「非校内公告」的 jobs[] 里（同一 publish_id），必须并成一条，
      否则同一个岗位会以两条记录的形态重复出现。合并后 kind 记第一个来源，
      kinds 记全部来源。
    有 publish_id 时用它，没有才退回岗位指纹。
    """
    kind = (_field(row, "kind") or KIND_XUAN).strip()
    if kind != KIND_XUAN:
        # 同一岗位会在多所学校重复投放（例如湘潭大学、湖南师范大学各有一条），
        # 只按 publish_id 合并会把这些投放记录压成一条。按「类别+学校+企业+岗位+
        # 城市+发布日期」认身份，既去掉同校重复，又保留各校的投放记录。
        return (
            "岗位",
            kind,
            _field(row, "school").strip(),
            _field(row, "company_key"),
            _field(row, "title").strip().lower(),
            _field(row, "city").strip(),
            _field(row, "date").strip(),
        )
    return (
        kind,
        _field(row, "school").strip(),
        _field(row, "title").strip(),
        _field(row, "date").strip(),
        _field(row, "time").strip(),
        _field(row, "loc").strip(),
        clean_company(_field(row, "company"), _field(row, "school")),
    )


def job_key_str(row) -> str:
    """稳定键的字符串形态：存进 applications.job_key，跨 sync 的 id 重排不变。"""
    return "\x1f".join(str(part) for part in _job_key(row))


def _terms_text(row) -> str:
    """岗位术语的原文来源；打分和缓存都以它为准。"""
    return " ".join(filter(None, [
        _field(row, "title"), _field(row, "require"), _field(row, "descript"),
        _field(row, "majors"), _field(row, "keywords"),
    ]))


def _rebind_applications(conn) -> int:
    """全量重导后岗位 id 会变；按稳定键把投递记录接回新 id，顺带统一企业名。

    - 稳定键存在 → 精确接回；库里已经没有这条岗位时把 job_id 置 NULL（前端标已下线），
      记录本身保留，不会因为岗位下线就丢掉投递历史；
    - 老记录没有稳定键（旧版 applications 没有这一列）：宣讲会按场次字段重算，
      岗位按「类别+学校+岗位+日期」反查，唯一命中才认，多条命中不猜。
    """
    index: dict[str, int] = {}
    loose: dict[tuple, set[str]] = {}
    for row in conn.execute("SELECT * FROM jobs").fetchall():
        key = job_key_str(row)
        index.setdefault(key, row["id"])
        kind = (_field(row, "kind") or KIND_XUAN).strip()
        if kind != KIND_XUAN:
            loose.setdefault((kind, _field(row, "school").strip(),
                              _field(row, "title").strip().lower(),
                              _field(row, "date").strip()), set()).add(key)
    rebound = 0
    apps = conn.execute("SELECT * FROM applications ORDER BY id").fetchall()
    # 已经有稳定键的记录先占位：老记录算出同一个键时不能再写一遍，
    # 否则 UPDATE 会撞 applications(job_key) 的部分唯一索引，整个同步事务回滚。
    claimed = {a["job_key"]: a["id"] for a in apps if a["job_key"]}
    conflicts: list[tuple[int, int]] = []
    for app in apps:
        key = _field(app, "job_key")
        if not key:
            kind = (_field(app, "kind") or KIND_XUAN).strip()
            if kind == KIND_XUAN:
                key = job_key_str(app)
            else:
                cands = loose.get((kind, _field(app, "school").strip(),
                                   _field(app, "title").strip().lower(),
                                   _field(app, "date").strip())) or set()
                if len(cands) == 1:
                    key = next(iter(cands))
            if key:
                owner = claimed.get(key)
                if owner is not None:
                    # 同一岗位已有投递记录：保留先有的那条，本条按「已下线」显示，
                    # 记录本身不删，用户可在投递库里自行清理
                    conflicts.append((app["id"], owner))
                    key = ""
                else:
                    claimed[key] = app["id"]
        new_id = index.get(key) if key else None
        company = clean_company(_field(app, "company"), _field(app, "school"))
        if (key != (_field(app, "job_key") or "") or new_id != app["job_id"]
                or company != (app["company"] or "")):
            conn.execute(
                "UPDATE applications SET job_id=?, job_key=?, company=?, updated_at=? WHERE id=?",
                (new_id, key or "", company,
                 datetime.now().strftime("%Y-%m-%d %H:%M:%S"), app["id"]),
            )
            if new_id and new_id != app["job_id"]:
                rebound += 1
    if conflicts:
        detail = "、".join(f"#{a}→#{b}" for a, b in conflicts[:5])
        print(f"[jobs] {len(conflicts)} 条投递记录与已有记录属同一岗位，已保留前者：{detail}")
    return rebound


def sync() -> dict:
    """把（湖南 / 湖北 / 江西 × 宣讲会 / 非校内 + 历史留档）多份 JSON 全量导入 SQLite。"""
    paths = source_paths()
    if not paths:
        return {"ok": False, "reason": "找不到 jobs.json，先跑对应的爬虫"}

    recs, events, updated_at = [], {KIND_XUAN: 0, KIND_OFF: 0, KIND_CAMPUS: 0}, ""
    index = company_index.load_index()

    def rec(kind: str, school: str, company: str, *, title: str, salary: str = "",
            degree: str = "", majors="", city: str = "", headcount: str = "",
            descript: str = "", require: str = "", keywords: str = "",
            welfare: str = "", publish_id: str = "", job_url: str = "",
            event_url: str = "", date: str = "", time: str = "", loc: str = "",
            company_id: str = "", property_: str = "", industry: str = "",
            scale: str = "", logo: str = "") -> dict:
        """拼一条岗位记录；公司键与公司画像由岗位库索引统一给出。"""
        company = clean_company(company, school)
        key = index.lookup(publish_id, company, company_id)
        profile = index.profile(key)
        # 公告正文里的换行/制表符会被带进岗位名，落库前统一压成单空格
        title = re.sub(r"\s+", " ", title or "").strip()
        return {
            "kind": kind, "school": school, "company": company,
            "date": date, "time": time, "loc": loc, "event_url": event_url,
            "title": title, "salary": salary, "degree": degree, "majors": majors,
            "city": city, "headcount": headcount, "descript": descript,
            "require": require, "keywords": keywords, "welfare": welfare,
            "publish_id": publish_id, "job_url": job_url,
            "company_key": key,
            "company_id": company_id or profile.get("company_id", ""),
            "company_property": property_ or profile.get("property", ""),
            "company_industry": industry or profile.get("industry", ""),
            "company_scale": scale or profile.get("scale", ""),
            "company_logo": logo or profile.get("logo", ""),
            "schools": school,
            "_schools": [school] if school else [],
            "kinds": kind,
            "_kinds": [kind],
        }

    for src in paths:
        kind = _kind_of(src)
        payload = json.loads(src.read_text(encoding="utf-8"))
        items = payload.get("data") or []
        events[kind] += len(items)
        if "jobs_history" not in src.name:
            updated_at = max(updated_at, payload.get("updated_at") or "")

        # 校内岗位是扁平岗位记录：顶层 data[] 里一条就是一个岗位，
        # 没有宣讲会的场次/时间/地点字段，不能按 ev["jobs"] 再套一层。
        if kind == KIND_CAMPUS:
            for job in items:
                if not isinstance(job, dict) or not job.get("title"):
                    continue
                recs.append(rec(
                    kind, job.get("school", ""), job.get("company", ""),
                    title=job.get("title", ""), salary=job.get("salary", ""),
                    degree=job.get("degree", ""), majors=_majors_text(job.get("majors")),
                    city=job.get("city", ""), headcount=job.get("headcount", ""),
                    descript=job.get("descript", ""), require=job.get("require", ""),
                    keywords=job.get("keywords", ""), welfare=job.get("welfare", ""),
                    publish_id=job.get("publish_id", ""), job_url=job.get("job_url", ""),
                    date=job.get("publish_date", ""), loc=job.get("city", ""),
                    event_url=job.get("job_url", ""),
                    company_id=job.get("company_id", ""),
                    property_=job.get("company_property", ""),
                    industry=job.get("company_industry", ""),
                    scale=job.get("company_scale", ""), logo=job.get("company_logo", ""),
                ))
            continue

        for ev in items:
            for job in ev.get("jobs") or []:
                recs.append(rec(
                    kind, ev.get("school", ""), ev.get("company", ""),
                    title=job.get("title", ""), salary=job.get("salary", ""),
                    degree=job.get("degree", ""), majors=_majors_text(job.get("majors")),
                    city=job.get("city", ""), headcount=job.get("headcount", ""),
                    descript=job.get("descript", ""), require=job.get("require", ""),
                    keywords=job.get("keywords", ""), welfare=job.get("welfare", ""),
                    publish_id=job.get("publish_id", ""), job_url=job.get("job_url", ""),
                    date=ev.get("date", ""), time=ev.get("time", ""), loc=ev.get("loc", ""),
                    event_url=ev.get("url", ""),
                    company_id=ev.get("company_id", ""),
                    property_=ev.get("company_property", ""),
                    industry=ev.get("company_industry", ""),
                    scale=ev.get("company_scale", ""), logo=ev.get("company_logo", ""),
                ))

    # 两类分开存、分开筛：宣讲会保持原有场次/时间/地点口径，
    # 非校内保留企业自主发布的岗位；不做跨类合并，避免一边的口径覆盖另一边。
    columns = ("kind", "school", "company", "date", "time", "loc", "event_url", "title",
               "salary", "degree", "majors", "city", "headcount", "descript", "require",
               "keywords", "welfare", "publish_id", "job_url", "company_key", "company_id",
               "company_property", "company_industry", "company_scale", "company_logo",
               "schools", "kinds", "terms")
    merged: dict[tuple, dict] = {}
    for item in recs:
        key = _job_key(item)
        base = merged.get(key)
        if base is None:
            merged[key] = item
            continue
        # 同一岗位重复投放到多所学校 / 同时出现在两条链路：不是新岗位，合并范围并补齐字段
        for school in item.get("_schools") or []:
            if school and school not in base["_schools"]:
                base["_schools"].append(school)
        for kind in item.get("_kinds") or []:
            if kind and kind not in base["_kinds"]:
                base["_kinds"].append(kind)
        for field in columns:
            if not base.get(field) and item.get(field):
                base[field] = item[field]
    unique = list(merged.values())

    with _db() as conn:
        # 术语只取决于岗位原文：同步前先记住上一版，原文没变的直接复用，
        # 避免每次同步都对着 3 万多条全文重跑一遍正则（实测单次约 12 秒）。
        prev_terms: dict[str, tuple[str, str]] = {}
        for row in conn.execute("SELECT * FROM jobs").fetchall():
            prev_terms[job_key_str(row)] = (_terms_text(row), _field(row, "terms"))
        # 已结束的宣讲会保留在库里：全量替换只换未开场和已抓到的部分，历史不随场次过期消失。
        for row in conn.execute("SELECT * FROM jobs WHERE kind = ?", (KIND_XUAN,)).fetchall():
            if not is_past(row["date"], row["time"]):
                continue
            key = _job_key(row)
            if key in merged:
                continue
            merged[key] = {c: row[c] or "" for c in columns}
        unique = list(merged.values())
        for item in unique:
            joined = "、".join(item.get("_schools") or [])
            item["schools"] = joined or item.get("schools") or item.get("school", "")
            kinds = "、".join(item.get("_kinds") or [])
            item["kinds"] = kinds or item.get("kinds") or item.get("kind", "")
            if not item.get("terms"):
                text = _terms_text(item)
                cached = prev_terms.get(job_key_str(item))
                item["terms"] = (cached[1] if cached and cached[0] == text and cached[1]
                                 else json.dumps(extract_terms(text), ensure_ascii=False))
        recs = unique
        values = [tuple(rec.get(c, "") for c in columns) for rec in recs]
        conn.execute("DELETE FROM jobs")
        conn.executemany(
            f"INSERT INTO jobs({','.join(columns)}) VALUES({','.join('?' * len(columns))})",
            values,
        )
        rebound = _rebind_applications(conn)
    _meta("source", " | ".join(str(p) for p in paths))
    _meta("source_mtime", _input_signature(paths))
    _meta("updated_at", updated_at)
    _meta("kinds_events", json.dumps(events, ensure_ascii=False))

    # 分类计数直接复用 stats()，把 past / events_past 一起返回。
    # 否则前端拿到没有 past 字段的 kinds，会把「已结束」显示成 0。
    summary = stats()
    return {
        "ok": True,
        "count": len(values),
        "kinds": summary["kinds"],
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
    sig = _input_signature(paths)
    with _db() as conn:
        total = conn.execute("SELECT COUNT(*) AS n FROM jobs").fetchone()["n"]
    if total and _meta("source_mtime") == sig:
        return {"ok": True, "skipped": True, "count": total}
    return sync()


def _stats_base(conn, pool: str) -> dict:
    """stats() 里不随时间变化的部分，按岗位池指纹缓存在 jobs_meta。

    3.6 万条岗位时，逐行扫表把 kinds、学校、投放范围各算一遍要 300ms 左右；
    这些只随 sync 变化，放进每次请求都重算没有意义。缓存里只留「基础数字」，
    「已开场 / 未开场」这种跟当前时刻有关的仍在 stats() 里现算（只涉及 700 多条宣讲会）。
    """
    cached = _meta("stats_base", conn=conn)
    if cached:
        try:
            payload = json.loads(cached)
        except ValueError:
            payload = None
        if isinstance(payload, dict) and payload.get("pool") == pool:
            return payload

    kinds = {KIND_XUAN: 0, KIND_CAMPUS: 0, KIND_OFF: 0}
    for row in conn.execute(
        "SELECT COALESCE(NULLIF(kinds, ''), kind) AS k, COUNT(*) c FROM jobs GROUP BY 1"
    ):
        for name in (row["k"] or "").split("、"):
            if name in kinds:
                kinds[name] += row["c"]

    event_expr = "COUNT(DISTINCT school||'|'||company||'|'||date||'|'||time||'|'||loc)"
    xuan_events = conn.execute(
        "SELECT " + event_expr + " c FROM jobs WHERE kind=?", (KIND_XUAN,)
    ).fetchone()["c"]
    off_events = conn.execute(
        "SELECT " + event_expr + " c FROM jobs WHERE " + _kind_sql(), (_school_match(KIND_OFF),)
    ).fetchone()["c"]
    company_total = conn.execute(
        "SELECT COUNT(DISTINCT company_key) c FROM jobs WHERE company_key <> ''"
    ).fetchone()["c"]
    schools = [dict(row) for row in conn.execute(
        "SELECT school, COUNT(*) jobs, "
        "SUM(CASE WHEN kind=? THEN 1 ELSE 0 END) xuan, "
        "SUM(CASE WHEN kind=? THEN 1 ELSE 0 END) off, "
        "SUM(CASE WHEN kind=? THEN 1 ELSE 0 END) campus, "
        "COUNT(DISTINCT company) companies, MIN(date) next_date "
        "FROM jobs GROUP BY school ORDER BY jobs DESC",
        (KIND_XUAN, KIND_OFF, KIND_CAMPUS),
    ).fetchall()]

    # 校内/非校内的岗位会跨校合并，按「主归属学校」统计会漏掉其余投放学校；
    # 这两类改成按投放范围逐校计数，下拉框里的数字才对得上筛选结果。
    spread: dict[str, dict] = {}
    for row in conn.execute(
        "SELECT school, schools, COALESCE(NULLIF(kinds, ''), kind) AS k, company_key FROM jobs"
    ):
        row_kinds = [k for k in (row["k"] or "").split("、") if k]
        campus = KIND_CAMPUS in row_kinds
        off = KIND_OFF in row_kinds
        if not campus and not off:
            continue
        names = (row["schools"] or row["school"] or "").split("、")
        for name in {n for n in names if n}:
            bucket = spread.setdefault(name, {"campus": 0, "off": 0, "companies": set()})
            if campus:
                bucket["campus"] += 1
            if off:
                bucket["off"] += 1
            if row["company_key"]:
                bucket["companies"].add(row["company_key"])
    spread_out = {name: {"campus": b["campus"], "off": b["off"], "companies": len(b["companies"])}
                  for name, b in spread.items()}

    base = {"pool": pool, "kinds": kinds, "xuan_events": xuan_events,
            "off_events": off_events, "companies": company_total,
            "schools": schools, "spread": spread_out}
    _meta("stats_base", json.dumps(base, ensure_ascii=False))
    return base


def stats() -> dict:
    expr, ps = _past_expr()
    with _db() as conn:
        pool = _pool_key(conn)
        base = _stats_base(conn, pool)
        total = conn.execute("SELECT COUNT(*) c FROM jobs").fetchone()["c"]
        past_n = conn.execute(
            "SELECT COUNT(*) c FROM jobs WHERE kind=? AND " + expr, [KIND_XUAN] + ps
        ).fetchone()["c"]
        xuan_past_events = conn.execute(
            "SELECT COUNT(DISTINCT school||'|'||company||'|'||date||'|'||time||'|'||loc) c "
            "FROM jobs WHERE kind=? AND " + expr, [KIND_XUAN] + ps
        ).fetchone()["c"]
        # 每校的已开场/未开场只可能出现在宣讲会上（校内/非校内没有场次时间），
        # 单查这 700 多条，不必为了两个数字把 3.6 万条重新 GROUP BY。
        past_schools = {
            row["school"]: (row["past"], row["now"])
            for row in conn.execute(
                "SELECT school, SUM(CASE WHEN " + expr + " THEN 1 ELSE 0 END) past, "
                "SUM(CASE WHEN NOT (" + expr + ") THEN 1 ELSE 0 END) now "
                "FROM jobs WHERE kind=? GROUP BY school", ps + ps + [KIND_XUAN])
        }

    merged_schools: dict[str, dict] = {}
    for row in base["schools"]:
        item = dict(row)
        item["companies"] = item.get("companies") or 0
        item["xuan_past"], item["xuan_now"] = past_schools.get(item["school"], (0, 0))
        merged_schools[item["school"]] = item
    for name, bucket in base["spread"].items():
        item = merged_schools.setdefault(name, {
            "school": name, "jobs": 0, "xuan": 0, "off": 0, "campus": 0,
            "xuan_past": 0, "xuan_now": 0, "companies": 0, "next_date": "",
        })
        item["off"] = bucket["off"]
        item["campus"] = bucket["campus"]
        item["companies"] = max(item.get("companies") or 0, bucket["companies"])
        item["xuan_past"], item["xuan_now"] = past_schools.get(name, (0, 0))
    for item in merged_schools.values():
        item["jobs"] = (item.get("xuan") or 0) + (item.get("off") or 0) + (item.get("campus") or 0)
    school_list = sorted(merged_schools.values(), key=lambda x: -x["jobs"])
    xuan_jobs = base["kinds"].get(KIND_XUAN, 0)
    off_jobs = base["kinds"].get(KIND_OFF, 0)
    campus_jobs = base["kinds"].get(KIND_CAMPUS, 0)
    return {
        "total": total,
        "companies": base["companies"],
        "company_index": company_index.index_signature(),
        "company_index_ok": company_index.index_ok(),
        "kinds": {
            KIND_XUAN: {
                "jobs": xuan_jobs, "events": base["xuan_events"],
                "past": past_n, "upcoming": xuan_jobs - past_n,
                "events_past": xuan_past_events,
                "events_upcoming": base["xuan_events"] - xuan_past_events,
            },
            KIND_CAMPUS: {
                "jobs": campus_jobs, "events": campus_jobs,
                "past": 0, "upcoming": campus_jobs,
                "events_past": 0, "events_upcoming": campus_jobs,
            },
            KIND_OFF: {
                "jobs": off_jobs, "events": base["off_events"],
                "past": 0, "upcoming": off_jobs,
                "events_past": 0, "events_upcoming": base["off_events"],
            },
        },
        "schools": school_list,
        "updated_at": _meta("updated_at"),
        "source": _meta("source"),
        "synced_mtime": _meta("source_mtime"),
    }


def rows(school: str = "", keyword: str = "", kind: str = "",
         limit: int = 120, offset: int = 0, status: str = "",
         columns: str = "*", with_past: bool = True) -> tuple[list[dict], int]:
    """按条件取岗位。columns 可收窄投影：带简历排序时不读职责正文，省一半内存。

    with_past=False 供排序/预热这种全池路径用：它们只拿分数，不看「是否已开场」，
    而 is_past 要对每条岗位跑一次 strptime（实测 3.7 万条约 0.36s）。
    """
    if kind == "校内岗位":
        kind = KIND_CAMPUS
    sql = f"SELECT {columns} FROM jobs"
    where, params = [], []
    if school:
        # 按投放范围匹配：同一岗位在多个学校重复投放时只存一条，只用 school 会漏掉其余学校
        where.append("instr('、' || COALESCE(NULLIF(schools, ''), school) || '、', ?) > 0")
        params.append(_school_match(school))
    if kind:
        where.append(_kind_sql())
        params.append(_school_match(kind))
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
    count_sql = "SELECT COUNT(*) c FROM jobs" + (" WHERE " + " AND ".join(where) if where else "")
    with _db() as conn:
        total = conn.execute(count_sql, params).fetchone()["c"]
        if status == "past":
            sql += " ORDER BY date DESC, time DESC, salary DESC LIMIT ? OFFSET ?"
            extra = []
        elif status == "upcoming":
            sql += " ORDER BY date, time, salary DESC LIMIT ? OFFSET ?"
            extra = []
        elif kind == KIND_CAMPUS:
            sql += " ORDER BY date DESC, company, title LIMIT ? OFFSET ?"
            extra = []
        else:
            # 新发布优先：按「日期离今天的天数」升序。旧版直接 date 升序，两个月前的公告
            # 会排在昨天发布的前面；用距离还能让临近的宣讲会场次靠前，而不会把 12 月的
            # 远期场次顶到 11 月岗位前面。日期缺失/坏值兜底到最后；已开场（含今天已过点）
            # 的宣讲会沉底，和带简历的排序保持同一口径。
            past_sql, past_params = _past_expr()
            sql += (f" ORDER BY CASE WHEN kind = ? AND {past_sql} THEN 1 ELSE 0 END, "
                    "COALESCE(ABS(julianday(date) - julianday(?)), 1e9), salary DESC "
                    "LIMIT ? OFFSET ?")
            extra = [KIND_XUAN, *past_params, past_params[0]]
        rows = conn.execute(sql, params + extra + [limit, offset]).fetchall()
    out = []
    for r in rows:
        item = dict(r)
        if with_past:
            item["past"] = 1 if is_past(item.get("date", ""), item.get("time", "")) else 0
        out.append(item)
    return out, total


def get(job_id: int) -> dict | None:
    with _db() as conn:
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
        elif kind == KIND_CAMPUS:
            meta += f"（{job['school']} 校内岗位 {job.get('date', '')} 发布）"
        else:
            meta += f"（{job['school']} 非校内招聘 {job.get('date', '')} 发布）"
    lines.append(meta)
    if kind == KIND_OFF:
        lines.append("【来源】企业直接发布在高校就业网，不开宣讲会")
    elif kind == KIND_CAMPUS:
        lines.append("【来源】学校就业网岗位库（校内岗位独立爬虫）")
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


def resume_major(data: dict) -> str:
    """basics.major 优先，其次从教育经历标题 / 首条要点抽（口径与 analysis 一致）。

    以前这里直接把标题竖线后的那段当专业，「长沙理工大学 / 本科」这类写法会把
    学校名当成专业，进而和田里的「理工」二字撞上，把跨专业岗位算成命中。
    """
    basics = data.get("basics") or {}
    explicit = (basics.get("major") or "").strip()
    if explicit:
        return explicit
    return education_major_name(data)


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


# 「理工类 / 经济类」是专业大类，不是具体专业：字符串判断不了它是否覆盖交通运输，
# 只能标成待确认，不能直接算命中。
_BROAD_MAJOR_WORDS = {"理工", "工科", "理科", "文科", "经管", "管理", "经济", "金融",
                      "财会", "法学", "语言", "医学", "艺术", "农林"}
_UNLIMITED_MAJORS = {"不限", "不限专业", "专业不限"}


_MAJOR_PAREN_RE = re.compile(r"[（(][^）)]*[）)]")
_MAJOR_SUFFIX_RE = re.compile(r"(大类|类|专业)$")
_MAJOR_SPLIT_RE = re.compile("、")
_BROAD_TAIL_RE = re.compile(r"(?:类|门类)$")


@lru_cache(maxsize=8192)
def _norm_major(name: str) -> str:
    """专业名归一。全池打分时调用 43 万次，去掉括号/后缀的结果高度重复，
    缓存后省掉约 1.4s 的 re.sub 开销（实测 profile：436944 次、1.46s）。"""
    name = _MAJOR_PAREN_RE.sub("", name or "")
    name = _MAJOR_SUFFIX_RE.sub("", name.strip())
    return name.strip()


def job_major_items(raw: str) -> list[str]:
    """岗位需求专业 → 列表。「不限专业」归一成空列表，交给「专业不限」分支。"""
    items = [m.strip() for m in _MAJOR_SPLIT_RE.split(raw or "") if m.strip()]
    return [m for m in items if _norm_major(m) and _norm_major(m) not in _UNLIMITED_MAJORS]


def _is_broad_major(item: str) -> bool:
    text = (item or "").strip()
    return bool(_BROAD_TAIL_RE.search(text)) or _norm_major(text) in _BROAD_MAJOR_WORDS


def major_match_items(resume: str, job_majors: list[str]) -> tuple[list[str], list[str]]:
    """返回 (命中的具体专业, 只能算大类待确认的条目)。

    互相包含即命中（口径见 README）；学校名不参与命中——「理工」这种两字词落在
    「长沙理工大学」里就是假阳性，跨专业岗位会被抬成强匹配。
    """
    r = _norm_major(resume)
    if not r or looks_like_institution(r):
        return [], []
    hits: list[str] = []
    broad: list[str] = []
    for item in job_majors:
        j = _norm_major(item)
        if not j:
            continue
        if _is_broad_major(item):
            broad.append(item)
        elif r in j or j in r:
            hits.append(item)
    return hits, broad


def major_match(resume: str, job_majors: list[str]) -> bool:
    return bool(major_match_items(resume, job_majors)[0])


def _degree_need(text: str) -> int:
    """与 analysis._degree_requirement 同口径：本科及以上取本科，硕士优先不抬门槛。"""
    if not text:
        return 0
    return _degree_from_text(text)


# 岗位侧字段的三种状态：有数据（required / specified）、明确写「不限」、数据缺失。
# 以前把「缺失」和「不限」混在一起，24.5% 没填专业的岗位会被无条件加 65 分，
# 跨专业岗位因此排到前面；这里把两者拆开，缺失按中性处理，不给正分。
_UNLIMITED_RE = re.compile(r"(?:不限|无要求|无此要求|均可)")
_MASTER_RE = re.compile(r"硕士|研究生")


@lru_cache(maxsize=8192)
def _degree_state(raw: str) -> tuple[str, int]:
    """岗位学历要求 → (状态, 门槛等级)。状态：missing / unlimited / required / unparsed。"""
    text = (raw or "").strip()
    if not text:
        return "missing", 0
    need = _degree_from_text(text)
    if need:
        return "required", need
    if _UNLIMITED_RE.search(text):
        return "unlimited", 0
    return "unparsed", 0


# 硕士及以上岗位优先：学历门槛与简历一致时给排序加分，避免硕士投本科岗和
# 投硕士岗拿到完全相同的学历分，被大量「本科及以上」岗位挤到后面。
# 只对硕士/博士简历生效，本科简历维持原口径；门槛判定（能不能投）不受加分影响。
_DEGREE_FIT_BONUS = {"exact": 10, "preferred": 4}


@lru_cache(maxsize=8192)
def _degree_fit(raw: str, state: str, need: int, level: int) -> tuple[str, int]:
    """岗位学历与简历的层次关系 → (fit, 排序加分)。

    exact：岗位门槛正好是简历学历（硕士岗对硕士），+10；
    preferred：岗位明确接受硕士但门槛低于硕士（本科,硕士 / 硕士优先），+4；
    over：岗位门槛低于简历且没提硕士（本科及以上），0；
    ineligible：简历低于岗位门槛，0（同时 gate_failed）。
    本科简历不参与这套加分，避免把「专业大类待确认」的岗位抬成强匹配。
    """
    bonus = _DEGREE_FIT_BONUS if level >= 3 else {}
    if level <= 0:
        return "unknown", 0
    if state == "required":
        if need > level:
            return "ineligible", 0
        if need == level:
            return "exact", bonus.get("exact", 0)
        if _MASTER_RE.search(raw or ""):
            return "preferred", bonus.get("preferred", 0)
        return "over", 0
    if state == "unlimited":
        return "unlimited", 0
    if state == "unparsed" and _MASTER_RE.search(raw or ""):
        return "preferred", bonus.get("preferred", 0)
    return "unknown", 0


def _degree_fit_label(fit: str, bonus: int) -> str:
    if bonus <= 0:
        return ""
    if fit == "exact":
        return f"学历门槛匹配 +{bonus}"
    return f"接受硕士 +{bonus}"


@lru_cache(maxsize=8192)
def job_major_state(raw: str) -> tuple[list[str], str]:
    """岗位专业要求 → (专业列表, 状态 specified / unlimited / missing / unparsed)。

    岗位侧字段在库里高度重复（同一个专业要求挂几十条岗位），按原文缓存；
    返回值只读，调用方不要原地修改列表。
    """
    text = (raw or "").strip()
    if not text:
        return [], "missing"
    items = job_major_items(text)
    if items:
        return items, "specified"
    if _UNLIMITED_RE.search(text):
        return [], "unlimited"
    return [], "unparsed"


# 库内同一城市有「长沙」与「长沙市」两种写法（1671 条 / 2 条），另有 1665 条写「全国」。
# 不做归一化时，简历写「长沙市」、岗位写「长沙」互为子串不成立，工作地会被判 unknown。
_CITY_SPLIT_RE = re.compile(r"[、,，/／|｜;；]+")
_CITY_TAIL_RE = re.compile(r"(?:特别行政区|自治区|自治州|地区|省|市|区|县)$")
_CITY_DASH_SPLIT_RE = re.compile(r"[-—–·]")
_CITY_WS_RE = re.compile(r"\s+")
_NATIONWIDE_WORDS = {"全国", "全国各地", "全国范围", "多地", "不限", "不限城市", "不限地点"}


@lru_cache(maxsize=8192)
def _normalize_city(text: str) -> tuple[tuple[str, ...], bool]:
    """城市归一的缓存实现：返回 (城市元组, 是否全国)。

    整池打分时同一批城市字符串会被查上万次，逐次跑三段正则不划算；
    缓存值不可变，公开的 normalize_city 再转成独立 dict，调用方随便改。
    """
    raw = (text or "").strip()
    if not raw:
        return (), False
    cities: list[str] = []
    nationwide = False
    for token in (t.strip() for t in _CITY_SPLIT_RE.split(raw)):
        if not token:
            continue
        token = _CITY_WS_RE.sub("", token)
        if token in _NATIONWIDE_WORDS:
            nationwide = True
            continue
        for part in _CITY_DASH_SPLIT_RE.split(token):
            part = part.strip()
            while part:
                trimmed = _CITY_TAIL_RE.sub("", part)
                if trimmed == part:
                    break
                part = trimmed
            if part and part not in cities:
                cities.append(part)
    return tuple(cities), nationwide


def normalize_city(text: str) -> dict:
    """城市文本 → {"cities": [...], "nationwide": bool}。

    去「市/省/区/县」后缀、拆多城市、识别「全国/不限」。只做归一，不做省份补全，
    避免把「长沙」和「湖南」当成同一个词。
    """
    cities, nationwide = _normalize_city((text or "").strip())
    return {"cities": list(cities), "nationwide": nationwide}


def city_match(resume_city: str, job_city: str) -> tuple[str, str]:
    """返回 (状态, 说明)。状态：nationwide / pass / mismatch / no_resume / missing。"""
    job = normalize_city(job_city)
    if not (job["cities"] or job["nationwide"]):
        return "missing", "岗位数据没有工作地"
    if job["nationwide"]:
        return "nationwide", "全国岗位，工作地不受限"
    mine = normalize_city(resume_city)
    if not mine["cities"]:
        return "no_resume", "简历没填城市或意向城市"
    for a in mine["cities"]:
        for b in job["cities"]:
            if a in b or b in a:
                return "pass", f"与意向城市 {a} 一致"
    return "mismatch", f"意向城市 {mine['cities'][0]}，岗位在 {job_city}"


_EN_SIX = re.compile(r"cet[-_ ]?6|cet6|大学英语六级|英语六级|六级|专[业八]|tem[-_ ]?[468]", re.I)
_EN_FOUR = re.compile(r"cet[-_ ]?4|cet4|大学英语四级|英语四级|四级", re.I)


_EN_LEVEL_ANY = re.compile(r"cet|四级|六级|专[业八]|tem[-_ ]?[468]", re.I)
_EN_SPLIT_RE = re.compile(r"[。；;\n，,、/|]")


def english_level(text: str) -> int:
    """文本里的英语等级：0 未写 / 4 四级 / 6 六级（专八按六级计）。

    只认四六级这类可判定的等级；「英语良好」这种描述不给分，避免把模糊表述
    当成硬条件。招聘公告里的「优先」由调用方另行排除。
    """
    raw = str(text or "")
    # 先粗筛一次：没有具体等级词（只有「英语良好」之类）就直接返回，省掉两次正则
    if not _EN_LEVEL_ANY.search(raw):
        return 0
    if _EN_SIX.search(raw):
        return 6
    if _EN_FOUR.search(raw):
        return 4
    return 0


_EN_SPLIT_RE = re.compile(r"[。；;\n，,、/|]")


def job_english_need(job: dict) -> tuple[int, str]:
    """岗位要求的英语等级与原文依据。返回 (0|4|6, 依据片段)。

    分段判断：「六级优先」「通过四级者优先」这类是加分项，不设门槛；
    同一段里出现多个等级取最高。只看任职要求/职位描述/关键词/标题，不看福利。
    """
    text = " ".join(str(job.get(k) or "") for k in ("require", "descript", "keywords", "title"))
    # 绝大多数岗位根本没提四六级；先整段粗筛一次，避免逐段跑几百次正则
    if not _EN_LEVEL_ANY.search(text):
        return 0, ""
    best, evidence = 0, ""
    for segment in _EN_SPLIT_RE.split(text):
        level = english_level(segment)
        if not level:
            continue
        if "优先" in segment or "加分" in segment:
            continue
        if level > best:
            best, evidence = level, segment.strip()[:40]
    return best, evidence


def resume_context(data: dict) -> dict:
    """把简历侧信号算一次，供成百上千次打分复用。

    plain_text 与学历识别都是全简历扫描，逐条岗位重复调用会让「按公司」排序
    从 1 秒变成 6 秒；这里先算好，match_one 只做岗位侧的比对。
    """
    level, level_word = resume_degree(data)
    basics = data.get("basics") or {}
    text = plain_text(data).lower()
    return {
        "text": text,
        "major": resume_major(data),
        "level": level,
        "level_word": level_word,
        "city": (basics.get("intent_city") or basics.get("city") or "").strip(),
        "english": english_level(text),
        # 术语是否出现在简历里：整池打分时同一批术语会被查几万次，缓存一次结果
        "hits": {},
    }


def _term_hit(ctx: dict, term: str) -> bool:
    """术语是否命中简历，按 ctx 缓存结果。

    实测全池 3.7 万条要跑 8.7 万次 _contains，其中大量术语重复；缓存后每个术语
    只对全文搜一次，省掉约 1.2s。
    """
    hits = ctx.get("hits")
    if hits is None:
        hits = ctx["hits"] = {}
    found = hits.get(term)
    if found is None:
        found = _contains(ctx["text"], term)
        hits[term] = found
    return found


# ---- 打分开销的缓存层 ----
# 全池 3.6 万条 × 每条几十个术语，实测冷打分要 2 秒以上；翻页、切学校、切公司视图
# 都会重复算同一批 (简历, 岗位)。按「岗位池 + 简历」缓存术语和分数，再按筛选条件
# 缓存一次排好序的 job_id 列表，后续只用 SQL 取当页 120 条。
_CACHE_LOCK = threading.Lock()
_CACHE_STATE = {"pool": "", "resume": "", "scores": {}, "terms": {}, "queries": {}}
_QUERY_CACHE_MAX = 8

# 排序只需要这几列：职位职责正文有几百字，全池读进来再丢掉一半内存不划算。
_RANK_COLUMNS = "id,kind,degree,majors,city,title,require,descript,keywords,terms,date,time"

_PREWARM_LOCK = threading.Lock()
_PREWARMING: set[str] = set()
_PREWARMED: set[str] = set()
# 预热分片：每片约 0.1s 计算量，片间 sleep 让出 GIL 给请求处理线程
_WARM_CHUNK = 1000
_WARM_YIELD = 0.01


def _pool_key(conn=None) -> str:
    """岗位池指纹：同步后条数或最大 id 变化就全部失效。"""
    if conn is None:
        with _db() as own:
            row = own.execute("SELECT COUNT(*) c, COALESCE(MAX(id), 0) m FROM jobs").fetchone()
    else:
        row = conn.execute("SELECT COUNT(*) c, COALESCE(MAX(id), 0) m FROM jobs").fetchone()
    return f"{row['c']}-{row['m']}"


def _resume_key(ctx: dict) -> str:
    raw = "\x1f".join([ctx.get("text", ""), ctx.get("major", ""),
                       str(ctx.get("level", 0)), ctx.get("city", "")])
    return hashlib.md5(raw.encode()).hexdigest()


def _cache_for(ctx: dict) -> dict:
    """取当前 (岗位池, 简历) 的缓存。

    术语只取决于岗位本身，换简历时保留；分数与排序结果随简历失效。
    换简历/换池时整块替换 dict 而不是原地 update：后台预热线程可能还拿着旧
    dict 在写，原地改会让它把 A 简历的分数写进 B 简历的缓存；换对象后旧线程
    写的是没人读的孤儿，最多浪费一点 CPU。
    """
    global _CACHE_STATE
    pool, resume = _pool_key(), _resume_key(ctx)
    with _CACHE_LOCK:
        if _CACHE_STATE["pool"] != pool:
            _CACHE_STATE = {"pool": pool, "resume": resume,
                            "scores": {}, "terms": {}, "queries": {}}
        elif _CACHE_STATE["resume"] != resume:
            _CACHE_STATE = {"pool": pool, "resume": resume,
                            "scores": {}, "terms": _CACHE_STATE["terms"], "queries": {}}
        return _CACHE_STATE


def _job_terms(job: dict) -> list[str]:
    """岗位全文里的术语。sync 已把结果写进 jobs.terms，读到就直接用。

    以前冷查询要对 3.6 万条各跑一次 extract_terms（实测 12.5 秒）；现在只有
    新入库或原文改过的岗位才在 sync 里算一遍，其余直接反序列化。
    """
    raw = job.get("terms")
    if raw:
        try:
            payload = json.loads(raw)
            if isinstance(payload, list):
                return payload
        except ValueError:
            pass
    return extract_terms(" ".join(filter(None, [
        job.get("title", ""), job.get("require", ""), job.get("descript", ""),
        job.get("majors", ""), job.get("keywords", ""),
    ])))


def _cached_terms(job: dict, state: dict) -> list[str]:
    jid = job.get("id")
    with _CACHE_LOCK:
        terms = state["terms"].get(jid)
    if terms is None:
        terms = _job_terms(job)
        with _CACHE_LOCK:
            state["terms"][jid] = terms
    return terms


def _cached_score(data: dict, job: dict, ctx: dict, state: dict) -> dict:
    """缓存排序用的紧凑打分结果（score/verdict/coverage）。

    整池 3.7 万条只需要分数来排序，门槛文案只给当前页 40 条看；
    旧版把带 gates 的完整结果全缓存，内存和构造成本都浪费在没人看的数据上。
    """
    jid = job.get("id")
    with _CACHE_LOCK:
        hit = state["scores"].get(jid)
    if hit is None:
        hit = rank_one(job, ctx, terms=_cached_terms(job, state))
        with _CACHE_LOCK:
            state["scores"][jid] = hit
    return hit


def warm_resume(data: dict, limit: int = 0) -> dict:
    """把一份简历的术语/分数先算出来，冷查询首屏不用干等。

    `limit` 只用于自测（0 = 全池）。线程里调用，失败不影响主流程。
    """
    t0 = time.perf_counter()
    ctx = resume_context(data)
    state = _cache_for(ctx)
    items, total = rows(limit=limit or 100000, columns=_RANK_COLUMNS, with_past=False)
    with _CACHE_LOCK:
        done = len(state["scores"])
    if total and done >= total:
        # 用户先点了「岗位发现」，查询已经把全池分数算完，这里不用再跑一遍
        return {"resume": _resume_key(ctx), "pool": state["pool"],
                "scored": 0, "total": total, "skipped": True,
                "seconds": round(time.perf_counter() - t0, 3)}
    scored = 0
    for idx, job in enumerate(items, 1):
        _cached_score(data, job, ctx, state)
        scored += 1
        if idx % _WARM_CHUNK == 0:
            if _CACHE_STATE is not state:
                # 预热期间用户换了简历：旧 state 已经没人读，继续算纯属浪费 CPU
                return {"resume": _resume_key(ctx), "pool": state["pool"],
                        "scored": scored, "total": total, "aborted": True,
                        "seconds": round(time.perf_counter() - t0, 3)}
            # 每算 1000 条约 0.1s，主动让出 GIL：否则首屏 /api/* 要排在预热后面，
            # 实测旧版一次全池预热会把 /api/health 拖到 3.6s 才返回。
            time.sleep(_WARM_YIELD)
    return {"resume": _resume_key(ctx), "pool": state["pool"],
            "scored": scored, "total": total,
            "seconds": round(time.perf_counter() - t0, 3)}


def warm_async(data: dict) -> bool:
    """后台预热；同一份简历 + 同一个岗位池只跑一次，返回是否真的起了线程。"""
    if not data:
        return False
    ctx = resume_context(data)
    key = f"{_resume_key(ctx)}@{_pool_key()}"
    with _PREWARM_LOCK:
        if key in _PREWARMED or key in _PREWARMING:
            return False
        _PREWARMING.add(key)

    def _run():
        try:
            result = warm_resume(data)
            note = "，已有缓存跳过" if result.get("skipped") else ""
            print(f"[jobs] 预热完成：{result['scored']} 条 / {result['seconds']}s{note}")
            with _PREWARM_LOCK:
                _PREWARMED.add(key)
        except Exception as exc:  # noqa: BLE001 预热失败只影响速度，不影响结果
            print(f"[jobs] 预热失败：{type(exc).__name__} {exc}")
        finally:
            with _PREWARM_LOCK:
                _PREWARMING.discard(key)

    threading.Thread(target=_run, name="jobs-warm", daemon=True).start()
    return True


def warm_status() -> dict:
    with _PREWARM_LOCK:
        return {"warming": len(_PREWARMING), "warmed": len(_PREWARMED)}


def _jobs_by_ids(ids: list[int]) -> dict[int, dict]:
    """按 id 取岗位原文；只取当前这一页，不再把两万条全塞进内存。"""
    if not ids:
        return {}
    sql = f"SELECT * FROM jobs WHERE id IN ({','.join('?' * len(ids))})"
    with _db() as conn:
        rows = conn.execute(sql, list(ids)).fetchall()
    return {row["id"]: dict(row) for row in rows}


def _score_core(job: dict, ctx: dict, terms: list[str] | None = None) -> dict:
    """打分的共同内核：只算状态与分数，不构造给用户看的门槛文案。

    整池排序要跑 3.7 万次，match_one 里那一堆 dict/中文说明只在当前页 40 条
    真正展示时才需要；ranking 走这里，卡片再用 match_one 组装。
    """
    major = ctx["major"]
    level = ctx["level"]
    resume_en = ctx.get("english", 0)

    degree_state, need = _degree_state(job.get("degree", ""))
    job_majors, major_job_state = job_major_state(job.get("majors") or "")

    major_status = "unknown"
    major_hits: list[str] = []
    major_broad: list[str] = []
    if major_job_state == "missing":
        major_status = "missing"
    elif major_job_state == "unlimited":
        major_status = "unlimited"
    elif major_job_state == "unparsed":
        major_status = "missing"
    elif not major:
        major_status = "no_resume"
    else:
        major_hits, major_broad = major_match_items(major, job_majors)
        if major_hits:
            major_status = "pass"
        elif major_broad:
            major_status = "broad"
        else:
            # 专业是硬门槛：明确限了专业而简历不在其中，按不通过处理。
            # 「大类对得上」的情况已经走 broad 分支，只标待确认，不误杀。
            major_status = "mismatch"

    en_need, en_evidence = job_english_need(job)
    job_city = (job.get("city") or "").strip()
    city_state, city_note = city_match(ctx["city"], job_city)

    terms = _job_terms(job) if terms is None else terms
    hit = [t for t in terms if _term_hit(ctx, t)]
    if terms:
        cover = round(len(hit) / len(terms) * 100)
        # 术语太少时命中率不可信（土木、材料这类岗位现有的词表本来就抽不出几个词），
        # 按证据量打折：6 个词以上才算满权重。
        keyword_score = round(cover * min(1, len(terms) / 6))
    else:
        keyword_score = 50          # 没有 JD 证据：中性，不当零分

    major_score = {
        "pass": 100,                # 专业明确命中
        "unlimited": 65,            # 不限专业：中性偏正
        "broad": 50,                # 岗位只写了大类，字符串判断不了
        "missing": 50,              # 岗位没提供专业数据
        "no_resume": 50,            # 简历没写专业
        "mismatch": 25,             # 岗位限了专业但简历不在其中
    }.get(major_status, 50)

    if degree_state == "required":
        degree_score = 100 if level >= need else (50 if level == 0 else 0)
    elif degree_state == "unlimited":
        degree_score = 70
    else:
        degree_score = 50

    degree_fit, degree_bonus = _degree_fit(job.get("degree", ""), degree_state, need, level)

    city_score = {"pass": 100, "nationwide": 100, "mismatch": 40,
                  "no_resume": 50, "missing": 50}[city_state]

    base_score = round(keyword_score * 0.20 + major_score * 0.45 + degree_score * 0.20 + city_score * 0.15)
    raw_score = min(100, base_score + degree_bonus)
    # 与原 gates 里的三处 fail 完全等价：学历低一档、专业不符、英语不够
    degree_fail = degree_state == "required" and level > 0 and level < need
    english_fail = bool(en_need) and bool(resume_en) and resume_en < en_need
    gate_failed = degree_fail or major_status == "mismatch" or english_fail

    # 四个维度里真拿到岗位数据的有几个；缺数据的维度权重不计入「有据可依」的部分
    known_dims = (
        degree_state in ("required", "unlimited"),
        major_job_state in ("specified", "unlimited"),
        bool(job_city),
        bool(terms),
    )
    known_weight = sum(w for w, ok in zip((20, 45, 15, 20), known_dims) if ok)

    return {
        "raw_score": raw_score,
        "score": 0 if gate_failed else raw_score,
        "gate_failed": gate_failed,
        "degree_state": degree_state,
        "need": need,
        "degree_fit": degree_fit,
        "degree_bonus": degree_bonus,
        "degree_label": _degree_fit_label(degree_fit, degree_bonus),
        "job_majors": job_majors,
        "major_job_state": major_job_state,
        "major_status": major_status,
        "major_hits": major_hits,
        "major_broad": major_broad,
        "en_need": en_need,
        "en_evidence": en_evidence,
        "job_city": job_city,
        "city_state": city_state,
        "city_note": city_note,
        "terms": terms,
        "hit": hit,
        "keyword_score": keyword_score,
        "coverage": {"known": sum(known_dims), "total": 4, "percent": known_weight},
    }


def rank_one(job: dict, ctx: dict, terms: list[str] | None = None) -> dict:
    """排序用紧凑打分结果：只有分数/判定/覆盖度，不含门槛文案。"""
    core = _score_core(job, ctx, terms)
    return {
        "score": core["score"],
        "verdict": _verdict(core["raw_score"], core["gate_failed"]),
        "keyword_score": core["keyword_score"],
        "terms": len(core["terms"]),
        "coverage": core["coverage"],
        "degree_fit": core["degree_fit"],
        "degree_bonus": core["degree_bonus"],
        "degree_priority": 2 if core["degree_fit"] == "exact" and core["degree_bonus"] else
                           (1 if core["degree_fit"] == "preferred" and core["degree_bonus"] else 0),
    }


def match_one(data: dict, job: dict, ctx: dict | None = None, terms: list[str] | None = None) -> dict:
    """岗位 → 简历打分（含门槛明细）。ctx 由 resume_context() 预计算。

    缺失值语义见 _degree_state / job_major_state：岗位没提供数据时不再当「不限」
    给正分，也不按零分惩罚，统一记 50 分中性值并标 unknown；返回 coverage 说明
    四个维度里有几个真有数据，前端据此提示「分数仅供参考」。
    """
    ctx = ctx or resume_context(data)
    core = _score_core(job, ctx, terms)
    job_majors = core["job_majors"]
    major_status = core["major_status"]
    hits, broad = core["major_hits"], core["major_broad"]
    major = ctx["major"]
    level = ctx["level"]
    resume_en = ctx.get("english", 0)
    job_degree = job.get("degree", "")
    job_city = core["job_city"]
    city_state, city_note = core["city_state"], core["city_note"]
    en_need, en_evidence = core["en_need"], core["en_evidence"]

    gates: list[dict] = []
    degree_state, need = core["degree_state"], core["need"]
    level_word = ctx["level_word"]
    if degree_state == "missing":
        gates.append({"name": "学历", "requirement": "未提供", "status": "unknown",
                      "note": "岗位数据没有学历要求（不等于不限），该维度按中性计"})
    elif degree_state == "unlimited":
        gates.append({"name": "学历", "requirement": job_degree, "status": "pass",
                      "note": "岗位不限学历"})
    elif degree_state == "unparsed":
        gates.append({"name": "学历", "requirement": job_degree, "status": "unknown",
                      "note": "学历要求写法无法解析，该维度按中性计"})
    elif level >= need:
        gates.append({"name": "学历", "requirement": job_degree, "status": "pass",
                      "note": f"简历为{level_word or '未标明学历'}"})
    elif level == 0:
        gates.append({"name": "学历", "requirement": job_degree, "status": "unknown",
                      "note": "简历没写学历，补上后才能判断"})
    else:
        gates.append({"name": "学历", "requirement": job_degree, "status": "fail",
                      "note": f"简历为{level_word}，低于岗位要求"})

    major_job_state = core["major_job_state"]
    if major_job_state == "missing":
        gates.append({"name": "专业", "requirement": "未提供", "status": "unknown",
                      "note": "岗位数据没有专业要求（不等于不限），该维度按中性计"})
    elif major_job_state == "unlimited":
        gates.append({"name": "专业", "requirement": "不限", "status": "pass",
                      "note": "岗位不限专业"})
    elif major_job_state == "unparsed":
        gates.append({"name": "专业", "requirement": "未提供", "status": "unknown",
                      "note": "专业要求写法无法解析，该维度按中性计"})
    elif major_status == "no_resume":
        gates.append({"name": "专业", "requirement": "、".join(job_majors[:3]),
                      "status": "unknown", "note": "简历没识别到专业，在教育经历里补一句"})
    elif hits:
        # 只列命中的条目：原来固定写前 3 条，会把真正命中的那条藏起来，看着像误判
        gates.append({"name": "专业", "requirement": "、".join(hits[:3]), "status": "pass",
                      "note": f"简历专业：{major}，命中「{'、'.join(hits[:3])}」"})
    elif broad:
        gates.append({"name": "专业", "requirement": "、".join(broad[:2]), "status": "unknown",
                      "note": f"简历专业是{major}，岗位只写了大类「{'、'.join(broad[:2])}」，"
                              "是否覆盖需自行确认"})
    else:
        gates.append({"name": "专业", "requirement": "、".join(job_majors[:3]), "status": "fail",
                      "note": f"简历专业是{major}，不在需求专业内；跨专业投递需自行确认"})

    # 英语四六级：排在学历/专业之后、工作地之前，是第三道硬门槛
    if en_need:
        label = "英语六级" if en_need == 6 else "英语四级"
        if not resume_en:
            gates.append({"name": "英语", "requirement": label, "status": "unknown",
                          "note": f"简历未写四六级成绩；岗位明确要求{label}，补上后才能判断"})
        elif resume_en >= en_need:
            gates.append({"name": "英语", "requirement": label, "status": "pass",
                          "note": f"简历为{'英语六级' if resume_en == 6 else '英语四级'}"})
        else:
            gates.append({"name": "英语", "requirement": label, "status": "fail",
                          "note": f"简历为英语四级，低于岗位要求的{label}（依据：{en_evidence}）"})

    gates.append({"name": "工作地", "requirement": job_city or "未提供",
                  "status": "pass" if city_state in ("pass", "nationwide") else "unknown",
                  "note": city_note})

    terms = core["terms"]
    hit = core["hit"]
    return {
        "score": core["score"],
        "verdict": _verdict(core["raw_score"], core["gate_failed"]),
        "degree_fit": core["degree_fit"],
        "degree_bonus": core["degree_bonus"],
        "degree_label": core["degree_label"],
        "gates": gates,
        "hit": hit[:12],
        "missing": [t for t in terms if t not in hit][:12],
        "terms": len(terms),
        "keyword_score": core["keyword_score"],
        "coverage": core["coverage"],
    }


def company_rows(kind: str = "", school: str = "", keyword: str = "", limit: int = 30,
                 offset: int = 0, data: dict | None = None, min_jobs: int = 1,
                 keys: list[str] | None = None) -> dict:
    """按公司分组：岗位数、公司画像、覆盖学校、前几个岗位名，带简历时附最佳匹配分。

    带简历时先对全部命中岗位打分、再按公司取最高分排序，不能只对当前页的公司算分——
    否则高分公司可能因为岗位数少而排不进第一页，用户永远看不到它。
    为了不让这一步变成 N+1 查询，这里一次性把命中岗位读出来，在内存里聚合。

    `keys` 限定公司范围：国企入口点「校招岗位 N」时传该集团下属公司的 company_key，
    才能把「中国建筑集团」这类聚合行落到它的几十家子公司上；只用关键词搜不到。
    """
    if kind == "校内岗位":
        kind = KIND_CAMPUS
    where, params = [], []
    if kind:
        where.append(_kind_sql())
        params.append(_school_match(kind))
    if school:
        where.append("instr('、' || COALESCE(NULLIF(schools, ''), school) || '、', ?) > 0")
        params.append(_school_match(school))
    if keys:
        where.append(f"company_key IN ({','.join('?' * len(keys))})")
        params.extend(keys)
    if keyword:
        like = f"%{keyword}%"
        where.append("(company LIKE ? OR title LIKE ? OR majors LIKE ? OR city LIKE ? "
                     "OR company_industry LIKE ? OR keywords LIKE ?)")
        params.extend([like] * 6)
    where_sql = (" WHERE " + " AND ".join(where)) if where else ""

    ctx = resume_context(data) if data else None
    state = _cache_for(ctx) if ctx else None
    pool = state["pool"] if state else _pool_key()
    cache_key = (pool, _resume_key(ctx) if ctx else "", kind, school, keyword, min_jobs,
                 tuple(keys or ()))
    with _COMPANY_LOCK:
        cached = _COMPANY_CACHE.get(cache_key)
    if cached is None:
        cached = _company_items(where, params, ctx, data, state, min_jobs)
        with _COMPANY_LOCK:
            _COMPANY_CACHE[cache_key] = cached
            while len(_COMPANY_CACHE) > _COMPANY_CACHE_MAX:
                _COMPANY_CACHE.popitem()
    total = len(cached)
    return {"items": [dict(item) for item in cached[offset:offset + limit]],
            "total": total, "kind": kind}


_COMPANY_LOCK = threading.Lock()
_COMPANY_CACHE: dict[tuple, list[dict]] = {}
_COMPANY_CACHE_MAX = 8


def _company_items(where: list[str], params: list, ctx: dict | None, data: dict | None,
                   state: dict | None, min_jobs: int) -> list[dict]:
    """把命中岗位聚合成公司行并排好序；结果按筛选组合缓存，翻页只做切片。

    聚合只需要十来个小字段，但 jobs 表里还有职责/要求两大段正文。原先 `SELECT *`
    要把 3.7 万条的正文全读出来（0.6s+），这里只取聚合列；需要打分且缓存里还没有
    的岗位，再按 id 补一次全字段，热点路径（分数已预热）不会触发补查。
    """
    where_sql = (" WHERE " + " AND ".join(where)) if where else ""
    cols = ("id", "company_key", "company", "company_id", "company_property",
            "company_industry", "company_scale", "company_logo", "date", "schools",
            "school", "title")
    groups: dict[str, dict] = {}
    pending: list[int] = []
    scores = state["scores"] if state else {}
    with _db() as conn:
        for row in conn.execute("SELECT " + ", ".join(cols) + " FROM jobs" + where_sql, params):
            job = dict(row)
            key = job.get("company_key") or ""
            entry = groups.get(key)
            if entry is None:
                entry = {
                    "key": key,
                    "name": job.get("company") or "未标注企业",
                    "company_id": job.get("company_id") or "",
                    "property": job.get("company_property") or "",
                    "industry": job.get("company_industry") or "",
                    "scale": job.get("company_scale") or "",
                    "logo": job.get("company_logo") or "",
                    "job_count": 0,
                    "last_date": "",
                    "schools": [],
                    "job_titles": [],
                    "best": None,
                }
                groups[key] = entry
            entry["job_count"] += 1
            if (job.get("date") or "") > entry["last_date"]:
                entry["last_date"] = job.get("date") or ""
            for name in (job.get("schools") or job.get("school") or "").split("、"):
                if name and name not in entry["schools"]:
                    entry["schools"].append(name)
            if len(entry["job_titles"]) < 6 and job.get("title") not in entry["job_titles"]:
                entry["job_titles"].append(job.get("title") or "")
            # 画像字段按第一个非空值取，同一家公司不必逐条覆盖
            for field, source in (("property", "company_property"), ("industry", "company_industry"),
                                  ("scale", "company_scale"), ("logo", "company_logo"),
                                  ("company_id", "company_id")):
                if not entry[field] and job.get(source):
                    entry[field] = job[source]
            if ctx:
                jid = job.get("id")
                if jid in scores:
                    result = scores[jid]
                else:
                    pending.append(jid)
                    continue
                current = entry["best"]
                if current is None or result["score"] > current["score"]:
                    entry["best"] = {"score": result["score"], "verdict": result["verdict"],
                                     "job_id": jid, "title": job.get("title")}
        if pending:
            # 缓存没预热的岗位（新简历第一次进公司视图）补读全字段再打分
            for chunk_start in range(0, len(pending), 400):
                chunk = pending[chunk_start:chunk_start + 400]
                for row in conn.execute(
                        "SELECT * FROM jobs WHERE id IN (" + ",".join("?" * len(chunk)) + ")", chunk):
                    job = dict(row)
                    result = _cached_score(data, job, ctx, state)
                    entry = groups.get(job.get("company_key") or "")
                    if entry is None:
                        continue
                    current = entry["best"]
                    if current is None or result["score"] > current["score"]:
                        entry["best"] = {"score": result["score"], "verdict": result["verdict"],
                                         "job_id": job["id"], "title": job["title"]}

    items = [item for item in groups.values() if item["job_count"] >= min_jobs]
    if ctx:
        items.sort(key=lambda x: (-((x["best"] or {}).get("score") or 0), -x["job_count"], x["name"]))
    else:
        items.sort(key=lambda x: (x["key"] == "", -x["job_count"], x["name"]))
    return items


def company_jobs(key: str, kind: str = "", limit: int = 60, offset: int = 0,
                 data: dict | None = None) -> dict:
    """某家公司下的全部岗位（已按 publish_id 合并，学校字段为投放范围）。"""
    where, params = ["company_key = ?"], [key]
    if kind:
        where.append(_kind_sql())
        params.append(_school_match(kind))
    sql = "SELECT * FROM jobs WHERE " + " AND ".join(where)
    with _db() as conn:
        total = conn.execute(sql.replace("SELECT *", "SELECT COUNT(*) c"), params).fetchone()["c"]
        rows = conn.execute(
            sql + " ORDER BY date DESC, title LIMIT ? OFFSET ?", params + [limit, offset]
        ).fetchall()
    items = []
    ctx = resume_context(data) if data else None
    state = _cache_for(ctx) if ctx else None
    for row in rows:
        job = dict(row)
        job["past"] = 1 if is_past(job.get("date", ""), job.get("time", "")) else 0
        # 卡片用它区分「有职责原文 / 仅摘要」，与 /api/jobs 保持同一口径
        job["has_detail"] = bool(job.get("require") or job.get("descript"))
        if ctx:
            # 卡片上要看门槛明细，这里条数少（≤60），单独走完整打分
            job["match"] = match_one(data, job, ctx, terms=_cached_terms(job, state))
        items.append(job)
    return {"items": items, "total": total}


def best_by_company(data: dict, keys: list[str] | None = None) -> dict[str, dict]:
    """按 company_key 取「该公司最高匹配的一条岗位」，给国企入口用。

    与 `company_rows` 同一口径：分数取该公司当前岗位池里的最高分，门槛不通过的
    岗位分数为 0，不会顶到前面。只算传入的公司键，避免为了一个入口把全池都打一遍；
    实际取分仍走 `_cached_score`，和「按岗位 / 按公司」共用同一份缓存。
    """
    if not data:
        return {}
    ctx = resume_context(data)
    state = _cache_for(ctx)
    where, params = [], []
    if keys:
        where.append(f"company_key IN ({','.join('?' * len(keys))})")
        params.extend(keys)
    sql = "SELECT * FROM jobs" + ((" WHERE " + " AND ".join(where)) if where else "")
    best: dict[str, dict] = {}
    with _db() as conn:
        for row in conn.execute(sql, params):
            job = dict(row)
            key = job.get("company_key") or ""
            result = _cached_score(data, job, ctx, state)
            current = best.get(key)
            if current is None or result["score"] > current["score"]:
                best[key] = {
                    "score": result["score"],
                    "verdict": result["verdict"],
                    "job_id": job["id"],
                    "title": job["title"],
                }
    return best


def _job_item(job: dict, match: dict | None = None) -> dict:
    """岗位卡片字段。match 有值时才附带打分，避免无简历查询也构造一遍。"""
    past = job.get("past")
    if past is None:
        past = 1 if is_past(job.get("date", ""), job.get("time", "")) else 0
    item = {
        "id": job["id"], "job_key": job_key_str(job), "kind": job.get("kind") or KIND_XUAN,
        "school": job["school"], "company": job["company"],
        "company_key": job.get("company_key") or "",
        "company_property": job.get("company_property") or "",
        "company_industry": job.get("company_industry") or "",
        "company_scale": job.get("company_scale") or "",
        "schools": job.get("schools") or job["school"],
        "date": job["date"], "time": job["time"], "loc": job["loc"],
        "event_url": job["event_url"], "title": job["title"], "salary": job["salary"],
        "degree": job["degree"], "majors": job["majors"], "city": job["city"],
        "headcount": job["headcount"], "keywords": job["keywords"],
        "welfare": job["welfare"], "job_url": job["job_url"],
        "has_detail": bool(job["require"] or job["descript"]),
        "past": past,
    }
    if match is not None:
        item["match"] = match
    return item


# 岗位页排序：fresh = 最新发布优先（默认），score = 匹配分优先
RANK_SORTS = ("fresh", "score")
# 日期缺失或格式坏掉时按「离今天无限远」处理，直接沉底
_DATE_FAR = 10 ** 6


def _day_distance(date_text: str, today: date) -> int:
    """岗位日期离今天的天数（取绝对值）。

    `date` 在宣讲会里是场次时间，在校内/非校内里是发布时间；用「离今天多近」统一，
    新发布的公告和近期场次都靠前，两个月前的公告自然沉到后面。不能用日期直接排序：
    未来场次越大反而越靠前，宣讲会会挤掉当天的岗位。
    """
    text = (date_text or "").strip()[:10]
    if not text:
        return _DATE_FAR
    try:
        day = datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        return _DATE_FAR
    return abs((day - today).days)


def _ranked_ids(ranked: list[tuple], sort: str) -> list[int]:
    """把 (id, 分数, 学历优先, 日期距离, 门槛不过, 已结束场次) 排成最终 id 序列。

    fresh：新发布的在前（离今天越近越前），同一天再按匹配分与学历层次；
    score：匹配分高的在前，同分看学历层次，再按发布时间新→旧；
    两种模式都把门槛不过的岗位与已结束的宣讲会压到最后：这两类不可投/已散场，
    不该因为「日期新」占住首屏。
    """
    if sort == "score":
        ranked.sort(key=lambda row: (row[4], row[5], -row[1], -row[2], row[3], row[0]))
    else:
        ranked.sort(key=lambda row: (row[4], row[5], row[3], -row[1], -row[2], row[0]))
    return [row[0] for row in ranked]


def query(school: str = "", keyword: str = "", limit: int = 120, offset: int = 0,
          data: dict | None = None, kind: str = "", status: str = "",
          sort: str = "fresh") -> dict:
    if kind == "校内岗位":
        kind = KIND_CAMPUS
    if sort not in RANK_SORTS:
        sort = "fresh"
    if not data:
        items, total = rows(school, keyword, kind, limit, offset, status=status)
        return {"items": [_job_item(job) for job in items], "total": total, "kind": kind}

    ctx = resume_context(data)
    state = _cache_for(ctx)
    today = datetime.now().date()
    cache_key = (school, keyword, kind, status, sort, today.strftime("%Y-%m-%d"))
    with _CACHE_LOCK:
        cached = state["queries"].get(cache_key)
    if cached is None:
        # 带简历时要对全部命中岗位打分再排序，分页不能先切后排；也不能只取前 N 条，
        # 否则高分岗位只要不在最新 N 条里就永远排不出来（实测只取 1000 条时，
        # 全池最高分 73 会被截到 66）。分数与术语都缓存，第二次查询不再重算。
        # 只读打分行需要的那几列：全池 SELECT * 要 400ms，收窄到打分列约 170ms。
        items, total = rows(school, keyword, kind, limit=100000, offset=0, status=status,
                            columns=_RANK_COLUMNS, with_past=False)
        distances: dict[str, int] = {}
        ranked = []
        for job in items:
            match = _cached_score(data, job, ctx, state)
            day = job.get("date") or ""
            distance = distances.get(day)
            if distance is None:
                # 全池 4.3 万条但日期只有几百种，逐条 strptime 会把首查拖慢 0.3s 以上
                distance = _day_distance(day, today)
                distances[day] = distance
            ended = job.get("kind") == KIND_XUAN and is_past(day, job.get("time") or "")
            blocked = (match.get("verdict") or {}).get("key") == "blocked"
            ranked.append((job["id"], match["score"], match.get("degree_priority", 0),
                           distance, blocked, ended))
        cached = (_ranked_ids(ranked, sort), total)
        with _CACHE_LOCK:
            state["queries"][cache_key] = cached
            while len(state["queries"]) > _QUERY_CACHE_MAX:  # 筛选组合不能无限堆积
                # popitem 是原子操作：next(iter(...)) 会先建迭代器，若另一线程同时在
                # 写入，可能在迭代中触发 "dictionary changed size during iteration"。
                state["queries"].popitem()

    ordered, total = cached
    page_ids = ordered[offset:offset + limit]
    by_id = _jobs_by_ids(page_ids)
    out = []
    for jid in page_ids:
        job = by_id.get(jid)
        if job is None:
            continue
        out.append(_job_item(job, match_one(data, job, ctx, terms=_cached_terms(job, state))))
    return {"items": out, "total": total, "kind": kind}
