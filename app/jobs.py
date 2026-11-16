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

import json
import os
import re
import sqlite3
from datetime import datetime
from pathlib import Path

from . import companies as company_index, db, llm
from .analysis import EDU_LEVELS, _contains, extract_terms, _verdict, _degree_from_text
from .parsing import plain_text
from .textnorm import clean_company

BASE_DIR = Path(__file__).resolve().parent.parent

KIND_XUAN = "宣讲会"
KIND_OFF = "非校内"
KIND_CAMPUS = "校内"

# jobs.json 的候选位置：先读 .env 里的 JOBS_SOURCE（可多个，英文逗号分隔），
# 否则把湖南、湖北、江西三地的文件都读进来合并成一个岗位池。
# 宣讲会岗位使用已迁出的冻结快照；事件爬虫目录不再产出岗位文件。
DEFAULT_SOURCES = (
    Path(r"<仓库根目录>\湖南\校内岗位\jobs.json"),                  # 湖南校内岗位（独立爬虫）
    Path(r"<仓库根目录>\湖北\校内岗位\jobs.json"),                  # 湖北校内岗位（独立爬虫）
    Path(r"<仓库根目录>\江西\校内岗位\jobs.json"),                  # 江西校内岗位（独立爬虫）
    Path(r"<仓库根目录>\宣讲会岗位归档\湖南\jobs.json"),              # 湖南宣讲会岗位（冻结快照）
    Path(r"<仓库根目录>\宣讲会岗位归档\湖北\jobs.json"),              # 湖北宣讲会岗位（冻结快照）
    Path(r"<仓库根目录>\宣讲会岗位归档\江西\jobs.json"),              # 江西宣讲会岗位（冻结快照）
    Path(r"<仓库根目录>\宣讲会岗位归档\江西\jobs-platform.json"),     # 江西宣讲会补充岗位（冻结快照）
    Path(r"<仓库根目录>\非校内招聘信息\湖北\jobs.json"),              # 湖北非校内招聘公告
    Path(r"<仓库根目录>\非校内招聘信息\湖南\jobs.json"),              # 湖南非校内招聘公告
    Path(r"<仓库根目录>\非校内招聘信息\江西\jobs.json"),              # 江西非校内招聘公告
    Path(r"<仓库根目录>\非校内招聘信息\江西\jobs-online.json"),        # 江西非校内在线职位（省平台三校 job/search）
    Path(r"<仓库根目录>\宣讲会岗位归档\湖南\jobs_history.json"),      # 已结束宣讲会（场次过期后留档）
    Path(r"<仓库根目录>\宣讲会岗位归档\湖北\jobs_history.json"),
    Path(r"<仓库根目录>\宣讲会岗位归档\江西\jobs_history.json"),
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
                       "company_scale", "company_logo", "schools", "kinds"):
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
    text = str(path)
    if "校内岗位" in text:
        return KIND_CAMPUS
    return KIND_OFF if "非校内" in text else KIND_XUAN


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
        pid = _field(row, "publish_id").strip()
        if pid:
            return ("岗位", "pid", pid)
        return ("岗位", "sig", _field(row, "company_key"), _field(row, "title").strip().lower(),
                _field(row, "city").strip(), _field(row, "salary").strip())
    return (
        kind,
        _field(row, "school").strip(),
        _field(row, "title").strip(),
        _field(row, "date").strip(),
        _field(row, "time").strip(),
        _field(row, "loc").strip(),
        clean_company(_field(row, "company"), _field(row, "school")),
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
                    degree=job.get("degree", ""), majors="、".join(job.get("majors") or []),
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
                    degree=job.get("degree", ""), majors="、".join(job.get("majors") or []),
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
               "schools", "kinds")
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

    with _conn() as conn:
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

    # 分类计数按 kinds 整词统计，与筛选口径保持一致：
    # 同一岗位可能同时属于校内和非校内，所以三类之和会大于 count。
    per_kind: dict[str, int] = {}
    for rec in recs:
        for name in (rec.get("kinds") or rec["kind"]).split("、"):
            if name:
                per_kind[name] = per_kind.get(name, 0) + 1
    events[KIND_CAMPUS] = per_kind.get(KIND_CAMPUS, 0)
    return {
        "ok": True,
        "count": len(values),
        "kinds": {
            kind: {"jobs": per_kind.get(kind, 0), "events": events[kind]}
            for kind in (KIND_XUAN, KIND_CAMPUS, KIND_OFF)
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
    sig = _input_signature(paths)
    with _conn() as conn:
        total = conn.execute("SELECT COUNT(*) AS n FROM jobs").fetchone()["n"]
    if total and _meta("source_mtime") == sig:
        return {"ok": True, "skipped": True, "count": total}
    return sync()


def stats() -> dict:
    expr, ps = _past_expr()
    with _conn() as conn:
        total = conn.execute("SELECT COUNT(*) c FROM jobs").fetchone()["c"]
        # 一条岗位可能同时来自校内与非校内两条链路，按 kinds 逐类计数，
        # 因此三类之和会大于 total（这是口径差异，不是重复）。
        kinds = {KIND_XUAN: 0, KIND_CAMPUS: 0, KIND_OFF: 0}
        for row in conn.execute("SELECT COALESCE(NULLIF(kinds, ''), kind) AS k FROM jobs"):
            for name in (row["k"] or "").split("、"):
                if name in kinds:
                    kinds[name] += 1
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
            "SELECT " + event_expr + " c FROM jobs WHERE " + _kind_sql(), (_school_match(KIND_OFF),)
        ).fetchone()["c"]
        schools = conn.execute(
            "SELECT school, COUNT(*) jobs, "
            "SUM(CASE WHEN kind=? THEN 1 ELSE 0 END) xuan, "
            "SUM(CASE WHEN kind=? THEN 1 ELSE 0 END) off, "
            "SUM(CASE WHEN kind=? THEN 1 ELSE 0 END) campus, "
            "SUM(CASE WHEN kind=? AND " + expr + " THEN 1 ELSE 0 END) xuan_past, "
            "SUM(CASE WHEN kind=? AND NOT (" + expr + ") THEN 1 ELSE 0 END) xuan_now, "
            "COUNT(DISTINCT company) companies, MIN(date) next_date "
            "FROM jobs GROUP BY school ORDER BY jobs DESC",
            [KIND_XUAN, KIND_OFF, KIND_CAMPUS, KIND_XUAN] + ps + [KIND_XUAN] + ps
        ).fetchall()
        company_total = conn.execute(
            "SELECT COUNT(DISTINCT company_key) c FROM jobs WHERE company_key <> ''"
        ).fetchone()["c"]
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

    merged_schools: dict[str, dict] = {}
    for row in schools:
        item = dict(row)
        item["companies"] = item.get("companies") or 0
        merged_schools[item["school"]] = item
    for name, bucket in spread.items():
        item = merged_schools.setdefault(name, {
            "school": name, "jobs": 0, "xuan": 0, "off": 0, "campus": 0,
            "xuan_past": 0, "xuan_now": 0, "companies": 0, "next_date": "",
        })
        item["off"] = bucket["off"]
        item["campus"] = bucket["campus"]
        item["companies"] = max(item.get("companies") or 0, len(bucket["companies"]))
    for item in merged_schools.values():
        item["jobs"] = (item.get("xuan") or 0) + (item.get("off") or 0) + (item.get("campus") or 0)
    school_list = sorted(merged_schools.values(), key=lambda x: -x["jobs"])
    xuan_jobs = kinds.get(KIND_XUAN, 0)
    off_jobs = kinds.get(KIND_OFF, 0)
    campus_jobs = kinds.get(KIND_CAMPUS, 0)
    return {
        "total": total,
        "companies": company_total,
        "company_index": company_index.index_signature(),
        "company_index_ok": company_index.load_index().ok,
        "kinds": {
            KIND_XUAN: {
                "jobs": xuan_jobs, "events": xuan_events,
                "past": past_n, "upcoming": xuan_jobs - past_n,
                "events_past": xuan_past_events,
                "events_upcoming": xuan_events - xuan_past_events,
            },
            KIND_CAMPUS: {
                "jobs": campus_jobs, "events": campus_jobs,
                "past": 0, "upcoming": campus_jobs,
                "events_past": 0, "events_upcoming": campus_jobs,
            },
            KIND_OFF: {
                "jobs": off_jobs, "events": off_events,
                "past": 0, "upcoming": off_jobs,
                "events_past": 0, "events_upcoming": off_events,
            },
        },
        "schools": school_list,
        "updated_at": _meta("updated_at"),
        "source": _meta("source"),
        "synced_mtime": _meta("source_mtime"),
    }


def rows(school: str = "", keyword: str = "", kind: str = "",
         limit: int = 120, offset: int = 0, status: str = "") -> tuple[list[dict], int]:
    if kind == "校内岗位":
        kind = KIND_CAMPUS
    sql = "SELECT * FROM jobs"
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
    with _conn() as conn:
        total = conn.execute(sql.replace("SELECT *", "SELECT COUNT(*) c"), params).fetchone()["c"]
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
    """与 analysis._degree_requirement 同口径：本科及以上取本科，硕士优先不抬门槛。"""
    if not text:
        return 0
    return _degree_from_text(text)


def resume_context(data: dict) -> dict:
    """把简历侧信号算一次，供成百上千次打分复用。

    plain_text 与学历识别都是全简历扫描，逐条岗位重复调用会让「按公司」排序
    从 1 秒变成 6 秒；这里先算好，match_one 只做岗位侧的比对。
    """
    level, level_word = resume_degree(data)
    basics = data.get("basics") or {}
    return {
        "text": plain_text(data).lower(),
        "major": resume_major(data),
        "level": level,
        "level_word": level_word,
        "city": (basics.get("intent_city") or basics.get("city") or "").strip(),
    }


def match_one(data: dict, job: dict, ctx: dict | None = None) -> dict:
    """岗位 → 简历打分。门槛先行，再算维度。ctx 由 resume_context() 预计算。"""
    ctx = ctx or resume_context(data)
    text = ctx["text"]
    major = ctx["major"]
    level, level_word = ctx["level"], ctx["level_word"]
    resume_city = ctx["city"]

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


def company_rows(kind: str = "", school: str = "", keyword: str = "", limit: int = 30,
                 offset: int = 0, data: dict | None = None, min_jobs: int = 1) -> dict:
    """按公司分组：岗位数、公司画像、覆盖学校、前几个岗位名，带简历时附最佳匹配分。

    带简历时先对全部命中岗位打分、再按公司取最高分排序，不能只对当前页的公司算分——
    否则高分公司可能因为岗位数少而排不进第一页，用户永远看不到它。
    为了不让这一步变成 N+1 查询，这里一次性把命中岗位读出来，在内存里聚合。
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
    if keyword:
        like = f"%{keyword}%"
        where.append("(company LIKE ? OR title LIKE ? OR majors LIKE ? OR city LIKE ? "
                     "OR company_industry LIKE ? OR keywords LIKE ?)")
        params.extend([like] * 6)
    where_sql = (" WHERE " + " AND ".join(where)) if where else ""

    ctx = resume_context(data) if data else None
    groups: dict[str, dict] = {}
    with _conn() as conn:
        for row in conn.execute("SELECT * FROM jobs" + where_sql, params):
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
                result = match_one(data, job, ctx)
                current = entry["best"]
                if current is None or result["score"] > current["score"]:
                    entry["best"] = {"score": result["score"], "verdict": result["verdict"],
                                     "job_id": job["id"], "title": job["title"]}

    items = [item for item in groups.values() if item["job_count"] >= min_jobs]
    if ctx:
        items.sort(key=lambda x: (-((x["best"] or {}).get("score") or 0), -x["job_count"], x["name"]))
    else:
        items.sort(key=lambda x: (x["key"] == "", -x["job_count"], x["name"]))
    total = len(items)
    return {"items": items[offset:offset + limit], "total": total, "kind": kind}


def company_jobs(key: str, kind: str = "", limit: int = 60, offset: int = 0,
                 data: dict | None = None) -> dict:
    """某家公司下的全部岗位（已按 publish_id 合并，学校字段为投放范围）。"""
    where, params = ["company_key = ?"], [key]
    if kind:
        where.append(_kind_sql())
        params.append(_school_match(kind))
    sql = "SELECT * FROM jobs WHERE " + " AND ".join(where)
    with _conn() as conn:
        total = conn.execute(sql.replace("SELECT *", "SELECT COUNT(*) c"), params).fetchone()["c"]
        rows = conn.execute(
            sql + " ORDER BY date DESC, title LIMIT ? OFFSET ?", params + [limit, offset]
        ).fetchall()
    items = []
    ctx = resume_context(data) if data else None
    for row in rows:
        job = dict(row)
        job["past"] = 1 if is_past(job.get("date", ""), job.get("time", "")) else 0
        # 卡片用它区分「有职责原文 / 仅摘要」，与 /api/jobs 保持同一口径
        job["has_detail"] = bool(job.get("require") or job.get("descript"))
        if ctx:
            job["match"] = match_one(data, job, ctx)
        items.append(job)
    return {"items": items, "total": total}


def query(school: str = "", keyword: str = "", limit: int = 120, offset: int = 0,
          data: dict | None = None, kind: str = "", status: str = "") -> dict:
    if kind == "校内岗位":
        kind = KIND_CAMPUS
    if data:
        # 带简历时要对全部命中岗位打分再排序，分页不能先切后排；也不能只取前 N 条，
        # 否则高分岗位只要不在最新 N 条里就永远排不出来（实测只取 1000 条时，
        # 全池最高分 73 会被截到 66）。简历侧信号已缓存，全量打分的成本可以接受。
        items, total = rows(school, keyword, kind, limit=100000, offset=0, status=status)
    else:
        items, total = rows(school, keyword, kind, limit, offset, status=status)
    out = []
    ctx = resume_context(data) if data else None
    for job in items:
        item = {
            "id": job["id"], "kind": job.get("kind") or KIND_XUAN,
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
            "past": job.get("past", 0),
        }
        if data:
            item["match"] = match_one(data, job, ctx)
        out.append(item)
    if data:
        out.sort(key=lambda x: (-x["match"]["score"], x["date"]))
        out = out[offset:offset + limit]
    return {"items": out, "total": total, "kind": kind}
