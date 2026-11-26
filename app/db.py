"""SQLite 存储层：简历、版本快照、投递库。依赖标准库 + 本地 textnorm。"""
from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .textnorm import clean_company

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
UPLOAD_DIR = DATA_DIR / "uploads"
EXPORT_DIR = DATA_DIR / "exports"
PHOTO_DIR = DATA_DIR / "photos"
DB_PATH = DATA_DIR / "workbench.db"

for _d in (DATA_DIR, UPLOAD_DIR, EXPORT_DIR, PHOTO_DIR):
    _d.mkdir(parents=True, exist_ok=True)


def now() -> str:
    return datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")


def photo_file(name: str) -> Path | None:
    """把 basics.photo 里的文件名解析成 photos 目录内的真实文件。

    basics.photo 是用户可以随手改的 JSON 字段，直接 `PHOTO_DIR / name` 会被
    `../` 或绝对路径带到目录外（实测能读到 data/workbench.db）。这里只接受
    纯文件名，并再用 resolve 确认落在 photos 目录里。
    """
    name = (name or "").strip()
    if not name or "/" in name or "\\" in name or name in (".", ".."):
        return None
    path = (PHOTO_DIR / name).resolve()
    if PHOTO_DIR.resolve() not in path.parents:
        return None
    return path if path.is_file() else None


def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


@contextmanager
def _db():
    """连接作用域：成功提交、异常回滚、最后一定要关。

    `with sqlite3.connect(...)` 只负责事务，不关连接，靠 GC 回收；Windows 下长期
    运行会累积句柄，备份/删库时容易遇到文件占用。这里统一收口。
    """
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
            """CREATE TABLE IF NOT EXISTS resumes(
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                target TEXT DEFAULT '',
                source TEXT DEFAULT '',
                raw_text TEXT DEFAULT '',
                data_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )"""
        )
        conn.execute(
            """CREATE TABLE IF NOT EXISTS versions(
                id TEXT PRIMARY KEY,
                resume_id TEXT NOT NULL,
                label TEXT NOT NULL,
                data_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )"""
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_versions_resume ON versions(resume_id)")
        conn.execute(
            """CREATE TABLE IF NOT EXISTS applications(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id INTEGER UNIQUE,
                kind TEXT DEFAULT '宣讲会',
                resume_id TEXT DEFAULT '',
                company TEXT DEFAULT '',
                title TEXT DEFAULT '',
                school TEXT DEFAULT '',
                date TEXT DEFAULT '',
                time TEXT DEFAULT '',
                loc TEXT DEFAULT '',
                event_url TEXT DEFAULT '',
                job_url TEXT DEFAULT '',
                status TEXT DEFAULT '已投递',
                note TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )"""
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_applications_status ON applications(status, created_at)")
        conn.execute(
            """CREATE TABLE IF NOT EXISTS tata_jobs(
                id TEXT PRIMARY KEY,
                resume_id TEXT NOT NULL,
                target_name TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                message TEXT DEFAULT '',
                tata_resume_id TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )"""
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_tata_jobs_status ON tata_jobs(status, created_at)")
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(resumes)").fetchall()}
        if "file_path" not in cols:
            conn.execute("ALTER TABLE resumes ADD COLUMN file_path TEXT DEFAULT ''")
        if "revision" not in cols:
            # 保存冲突检测：前端每次 PUT 带上自己读到的 revision，条件更新失败即 409。
            conn.execute("ALTER TABLE resumes ADD COLUMN revision INTEGER NOT NULL DEFAULT 0")
        acols = {r["name"] for r in conn.execute("PRAGMA table_info(applications)").fetchall()}
        if "kind" not in acols:
            conn.execute("ALTER TABLE applications ADD COLUMN kind TEXT DEFAULT '宣讲会'")
        if "job_key" not in acols:
            # 岗位 id 每次 sync 全量重排，投递记录不能再靠 job_id 认岗位；
            # job_key 是「类别+学校/企业+岗位+日期…」拼出来的稳定身份。
            conn.execute("ALTER TABLE applications ADD COLUMN job_key TEXT DEFAULT ''")
        # 稳定键唯一：同一条岗位重复点「投递库」不会插出第二行。
        # 老记录 job_key 为空，走 job_id 的原有判重，不受这个部分索引影响。
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_applications_jobkey "
            "ON applications(job_key) WHERE job_key <> ''"
        )


class RevisionConflict(Exception):
    """乐观锁冲突：调用方手里的 revision 与库内不一致，说明别处已经改过这份简历。"""



def row_to_resume(row: sqlite3.Row, with_raw: bool = True) -> dict:
    item = {
        "id": row["id"],
        "name": row["name"],
        "target": row["target"],
        "source": row["source"],
        "data": json.loads(row["data_json"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "revision": row["revision"] if "revision" in row.keys() else 0,
    }
    if with_raw:
        item["raw_text"] = row["raw_text"]
    return item


def list_resumes() -> list[dict]:
    with _db() as conn:
        rows = conn.execute(
            "SELECT id,name,target,source,created_at,updated_at FROM resumes ORDER BY updated_at DESC"
        ).fetchall()
    return [dict(r) for r in rows]


def get_resume(resume_id: str) -> dict | None:
    with _db() as conn:
        row = conn.execute("SELECT * FROM resumes WHERE id=?", (resume_id,)).fetchone()
    return row_to_resume(row) if row else None


def create_resume(name: str, target: str, source: str, raw_text: str, data: dict, file_path: str = "") -> dict:
    rid = uuid.uuid4().hex[:12]
    ts = now()
    with _db() as conn:
        conn.execute(
            "INSERT INTO resumes(id,name,target,source,raw_text,data_json,created_at,updated_at,file_path) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            (rid, name, target, source, raw_text, json.dumps(data, ensure_ascii=False), ts, ts, file_path),
        )
    return get_resume(rid)


def update_resume(resume_id: str, revision: int | None = None, **fields) -> dict | None:
    """更新简历。传 revision 时走乐观锁：版本不一致抛 RevisionConflict，不静默覆盖。

    前端每次保存都带上读到的 revision，慢请求或多标签页同时编辑时，后到的旧内容
    会被 409 挡住，而不是把新内容覆盖掉。
    """
    allowed = {"name", "target", "raw_text"}
    sets, vals = [], []
    for key in allowed:
        if key in fields and fields[key] is not None:
            sets.append(f"{key}=?")
            vals.append(fields[key])
    if "data" in fields and fields["data"] is not None:
        sets.append("data_json=?")
        vals.append(json.dumps(fields["data"], ensure_ascii=False))
    if not sets:
        return get_resume(resume_id)
    sets.append("revision=revision+1")
    sets.append("updated_at=?")
    vals.append(now())
    if revision is None:
        vals.append(resume_id)
        with _db() as conn:
            conn.execute(f"UPDATE resumes SET {', '.join(sets)} WHERE id=?", vals)
        return get_resume(resume_id)

    vals.extend([resume_id, int(revision)])
    with _db() as conn:
        cur = conn.execute(f"UPDATE resumes SET {', '.join(sets)} WHERE id=? AND revision=?", vals)
        if cur.rowcount == 0:
            if get_resume(resume_id) is None:
                return None
            raise RevisionConflict("简历已在别处被修改，当前版本号与库里不一致")
    return get_resume(resume_id)


def rename_resume(resume_id: str, name: str) -> dict | None:
    """只改简历库里的名称，不动内容、revision 和 updated_at。

    改名不是内容编辑：如果顺带把 revision 加一，正在编辑这份简历的窗口下一次
    自动保存会拿着旧 revision 撞 409；把 updated_at 刷新，列表还会跳回最前，
    掩盖真正的最近编辑顺序。所以这里只写 name 一列。
    """
    with _db() as conn:
        cur = conn.execute("UPDATE resumes SET name=? WHERE id=?", (name, resume_id))
        if cur.rowcount == 0:
            return None
    return get_resume(resume_id)


def set_photo(resume_id: str, photo: str, revision: int | None = None) -> dict | None:
    """只改 basics.photo，不整份覆盖 data_json。

    旧版上传照片会把读到的旧快照整份写回，防抖窗口里的编辑或另一标签页的修改
    会被无声覆盖。这里在同一个写事务里读-改-写，并且支持 revision 乐观锁：
    版本不一致直接抛 RevisionConflict，前端提示刷新，而不是覆盖。
    """
    conn = _conn()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM resumes WHERE id=?", (resume_id,)).fetchone()
        if not row:
            conn.rollback()
            return None
        current = row["revision"] if "revision" in row.keys() else 0
        if revision is not None and int(revision) != int(current):
            conn.rollback()
            raise RevisionConflict("简历已在别处被修改，当前版本号与库里不一致")
        data = json.loads(row["data_json"])
        basics = data.setdefault("basics", {})
        if photo:
            basics["photo"] = photo
        else:
            basics.pop("photo", None)
        conn.execute(
            "UPDATE resumes SET data_json=?, revision=revision+1, updated_at=? WHERE id=?",
            (json.dumps(data, ensure_ascii=False), now(), resume_id),
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return get_resume(resume_id)


def delete_resume(resume_id: str) -> None:
    with _db() as conn:
        row = conn.execute("SELECT file_path, data_json FROM resumes WHERE id=?", (resume_id,)).fetchone()
        conn.execute("DELETE FROM resumes WHERE id=?", (resume_id,))
        conn.execute("DELETE FROM versions WHERE resume_id=?", (resume_id,))
    path = Path(row["file_path"]) if row and row["file_path"] else None
    if path and path.exists():
        try:
            if path.resolve().is_relative_to(UPLOAD_DIR.resolve()):
                path.unlink()
        except OSError:
            pass
    photo = (json.loads(row["data_json"]).get("basics") or {}).get("photo") if row else ""
    if photo:
        # 同上传/读取走同一条解析：只删照片目录内、文件名合法的那一张
        target = photo_file(photo)
        if target:
            try:
                target.unlink()
            except OSError:
                pass


def add_version(resume_id: str, label: str, data: dict) -> dict:
    vid = uuid.uuid4().hex[:10]
    ts = now()
    with _db() as conn:
        conn.execute(
            "INSERT INTO versions(id,resume_id,label,data_json,created_at) VALUES(?,?,?,?,?)",
            (vid, resume_id, label, json.dumps(data, ensure_ascii=False), ts),
        )
    return {"id": vid, "label": label, "created_at": ts}


def list_versions(resume_id: str) -> list[dict]:
    with _db() as conn:
        rows = conn.execute(
            "SELECT id,label,created_at FROM versions WHERE resume_id=? ORDER BY created_at DESC",
            (resume_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def get_version(resume_id: str, version_id: str) -> dict | None:
    with _db() as conn:
        row = conn.execute(
            "SELECT * FROM versions WHERE id=? AND resume_id=?", (version_id, resume_id)
        ).fetchone()
    if not row:
        return None
    return {"id": row["id"], "label": row["label"], "created_at": row["created_at"],
            "data": json.loads(row["data_json"])}


# ---------------------------------------------------------------- 塔塔同步任务

def _job_row(row: sqlite3.Row, with_payload: bool = True) -> dict:
    job = {
        "id": row["id"],
        "resume_id": row["resume_id"],
        "target_name": row["target_name"],
        "status": row["status"],
        "message": row["message"],
        "tata_resume_id": row["tata_resume_id"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }
    if with_payload:
        job["payload"] = json.loads(row["payload_json"])
    return job


def create_tata_job(resume_id: str, target_name: str, payload: dict) -> dict:
    jid = uuid.uuid4().hex[:12]
    ts = now()
    with _db() as conn:
        conn.execute(
            "INSERT INTO tata_jobs(id,resume_id,target_name,payload_json,status,message,"
            "tata_resume_id,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (jid, resume_id, target_name, json.dumps(payload, ensure_ascii=False),
             "pending", "", "", ts, ts),
        )
        row = conn.execute("SELECT * FROM tata_jobs WHERE id=?", (jid,)).fetchone()
    return _job_row(row)


def find_active_tata_job(resume_id: str) -> dict | None:
    with _db() as conn:
        row = conn.execute(
            "SELECT * FROM tata_jobs WHERE resume_id=? AND status IN ('pending','claimed') "
            "ORDER BY created_at DESC LIMIT 1", (resume_id,)
        ).fetchone()
    return _job_row(row) if row else None


def claim_tata_job() -> dict | None:
    ts = now()
    with _db() as conn:
        # 桥接扩展关掉页面后任务会卡在 claimed，超过 10 分钟自动放回队列
        conn.execute(
            "UPDATE tata_jobs SET status='pending', updated_at=? WHERE status='claimed' "
            "AND updated_at < datetime('now','localtime','-10 minutes')", (ts,)
        )
        row = conn.execute(
            "SELECT * FROM tata_jobs WHERE status='pending' ORDER BY created_at LIMIT 1"
        ).fetchone()
        if not row:
            return None
        conn.execute(
            "UPDATE tata_jobs SET status='claimed', updated_at=? WHERE id=? AND status='pending'",
            (ts, row["id"]),
        )
        row = conn.execute("SELECT * FROM tata_jobs WHERE id=?", (row["id"],)).fetchone()
    return _job_row(row)


def finish_tata_job(job_id: str, ok: bool, message: str, tata_resume_id: str = "") -> dict | None:
    ts = now()
    status = "done" if ok else "error"
    with _db() as conn:
        conn.execute(
            "UPDATE tata_jobs SET status=?, message=?, tata_resume_id=?, updated_at=? WHERE id=?",
            (status, message or "", tata_resume_id or "", ts, job_id),
        )
        row = conn.execute("SELECT * FROM tata_jobs WHERE id=?", (job_id,)).fetchone()
    return _job_row(row, with_payload=False) if row else None


def get_tata_job(job_id: str) -> dict | None:
    with _db() as conn:
        row = conn.execute("SELECT * FROM tata_jobs WHERE id=?", (job_id,)).fetchone()
    return _job_row(row, with_payload=False) if row else None


def list_tata_jobs(limit: int = 20) -> list[dict]:
    with _db() as conn:
        rows = conn.execute(
            "SELECT * FROM tata_jobs ORDER BY created_at DESC LIMIT ?", (max(1, limit),)
        ).fetchall()
    return [_job_row(r, with_payload=False) for r in rows]


def retry_tata_job(job_id: str) -> dict | None:
    ts = now()
    with _db() as conn:
        conn.execute(
            "UPDATE tata_jobs SET status='pending', message='', updated_at=? WHERE id=?",
            (ts, job_id),
        )
        row = conn.execute("SELECT * FROM tata_jobs WHERE id=?", (job_id,)).fetchone()
    return _job_row(row, with_payload=False) if row else None


# ---------------------------------------------------------------- 投递库

def _application_row(row: sqlite3.Row | None) -> dict | None:
    if not row:
        return None
    item = dict(row)
    item["company"] = clean_company(item.get("company", ""), item.get("school", ""))
    return item


def list_applications() -> list[dict]:
    with _db() as conn:
        rows = conn.execute(
            "SELECT * FROM applications ORDER BY created_at DESC, id DESC"
        ).fetchall()
    return [_application_row(r) for r in rows]


def get_application(app_id: int) -> dict | None:
    with _db() as conn:
        row = conn.execute("SELECT * FROM applications WHERE id=?", (app_id,)).fetchone()
    return _application_row(row)


APPLICATION_STATUSES = ("意向", "已投递", "笔试", "一面", "二面", "终面", "Offer", "已结束")


def add_application(job: dict, resume_id: str = "", status: str = "已投递",
                    job_key: str = "") -> dict:
    """新增投递记录。job_key 是稳定身份，同一条岗位重复点「投递库」不会插出第二行。"""
    ts = now()
    status = status if status in APPLICATION_STATUSES else "已投递"
    jid = int(job["id"])
    with _db() as conn:
        conn.execute(
            """INSERT OR IGNORE INTO applications(
                job_id,job_key,kind,resume_id,company,title,school,date,time,loc,event_url,job_url,
                status,note,created_at,updated_at
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                jid, job_key or "", job.get("kind", "宣讲会"), resume_id, job.get("company", ""),
                job.get("title", ""), job.get("school", ""), job.get("date", ""),
                job.get("time", ""), job.get("loc", ""), job.get("event_url", ""),
                job.get("job_url", ""), status, "", ts, ts,
            ),
        )
        if job_key:
            row = conn.execute("SELECT * FROM applications WHERE job_key=?", (job_key,)).fetchone()
        else:
            row = conn.execute("SELECT * FROM applications WHERE job_id=?", (jid,)).fetchone()
    return _application_row(row)


def bind_application(app_id: int, job_id: int | None, job_key: str, company: str = "") -> None:
    """把一条投递记录接到岗位；岗位已下线时 job_id 传 None，记录本身保留。"""
    with _db() as conn:
        conn.execute(
            "UPDATE applications SET job_id=?, job_key=?, company=?, updated_at=? WHERE id=?",
            (job_id, job_key, company, now(), app_id),
        )


def update_application(app_id: int, status: str | None = None, note: str | None = None) -> dict | None:
    sets, vals = [], []
    if status is not None:
        sets.append("status=?")
        vals.append(str(status).strip() or "已投递")
    if note is not None:
        sets.append("note=?")
        vals.append(str(note).strip())
    if not sets:
        return get_application(app_id)
    sets.append("updated_at=?")
    vals.extend([now(), app_id])
    with _db() as conn:
        conn.execute(f"UPDATE applications SET {', '.join(sets)} WHERE id=?", vals)
        row = conn.execute("SELECT * FROM applications WHERE id=?", (app_id,)).fetchone()
    return _application_row(row)


def delete_application(app_id: int) -> None:
    with _db() as conn:
        conn.execute("DELETE FROM applications WHERE id=?", (app_id,))
