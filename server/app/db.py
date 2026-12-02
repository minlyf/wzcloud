"""SQLite 存储层：每个资源一张表，动态字段以 JSON 存储。"""
import json
import os
import sqlite3
import threading
import time

DB_PATH = os.environ.get("WGCLONE_DB", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "wgclone.db"))

_local = threading.local()


def get_db() -> sqlite3.Connection:
    conn = getattr(_local, "conn", None)
    if conn is None:
        conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA synchronous=NORMAL")  # WAL 下安全且显著降低写放大（1000台高频上报）
        conn.execute("PRAGMA busy_timeout=15000")
        _local.conn = conn
    return conn


def init_db():
    db = get_db()
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_name TEXT UNIQUE NOT NULL,
            md5pwd TEXT NOT NULL,
            role TEXT DEFAULT '管理员'
        );
        CREATE TABLE IF NOT EXISTS sessions (
            token TEXT PRIMARY KEY,
            user_name TEXT NOT NULL,
            theme TEXT DEFAULT '1',
            menu_open INTEGER DEFAULT 1,
            created_at REAL
        );
        CREATE TABLE IF NOT EXISTS records (
            id TEXT PRIMARY KEY,
            res TEXT NOT NULL,
            data TEXT NOT NULL,
            created_at REAL,
            updated_at REAL
        );
        CREATE INDEX IF NOT EXISTS idx_records_res ON records(res);
        -- 主机维度索引：agent 上报/任务拉取按 hostname 直达，避免全表扫描（1000 台规模关键优化）
        CREATE INDEX IF NOT EXISTS idx_records_res_host
            ON records(res, json_extract(data, '$.hostname'));
        CREATE TABLE IF NOT EXISTS settings (
            k TEXT PRIMARY KEY,
            v TEXT
        );
        """
    )
    db.commit()


_id_counter = int(time.time() * 1000) % 100000000
_id_lock = threading.Lock()


def new_id() -> str:
    """雪花风格 ID（与原平台 19 位数字 ID 形态一致）。"""
    global _id_counter
    with _id_lock:
        _id_counter += 1
        return str(int(time.time() * 1000) * 1000000 + _id_counter % 1000000)


def now_str() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


# ---------- 写后缓存失效（任务拉取缓存等，惰性导入避免循环依赖） ----------

def _invalidate_caches(res: str):
    try:
        from . import agent_api
        agent_api.invalidate_task_cache(res)
    except Exception:
        pass


# ---------- 通用记录存取 ----------

def insert_record(res: str, data: dict, rid: str | None = None) -> str:
    rid = rid or new_id()
    t = time.time()
    data.setdefault("createTime", now_str())
    data.setdefault("updateTime", now_str())
    get_db().execute(
        "INSERT INTO records(id,res,data,created_at,updated_at) VALUES(?,?,?,?,?)",
        (rid, res, json.dumps(data, ensure_ascii=False), t, t),
    )
    get_db().commit()
    _invalidate_caches(res)
    return rid


def update_record(res: str, rid: str, data: dict) -> bool:
    row = get_record(res, rid)
    if row is None:
        return False
    merged = row["data"]
    merged.update(data)
    merged["updateTime"] = now_str()
    get_db().execute(
        "UPDATE records SET data=?, updated_at=? WHERE id=? AND res=?",
        (json.dumps(merged, ensure_ascii=False), time.time(), rid, res),
    )
    get_db().commit()
    _invalidate_caches(res)
    return True


def get_record(res: str, rid: str) -> dict | None:
    r = get_db().execute("SELECT * FROM records WHERE id=? AND res=?", (rid, res)).fetchone()
    if r is None:
        return None
    return {"id": r["id"], "res": r["res"], "data": json.loads(r["data"]), "created_at": r["created_at"]}


def delete_records(res: str, ids: list[str]) -> int:
    q = ",".join("?" for _ in ids)
    cur = get_db().execute(f"DELETE FROM records WHERE res=? AND id IN ({q})", [res, *ids])
    get_db().commit()
    _invalidate_caches(res)
    return cur.rowcount


def list_records(res: str) -> list[dict]:
    rows = get_db().execute("SELECT * FROM records WHERE res=? ORDER BY created_at DESC, id DESC", (res,)).fetchall()
    return [{"id": r["id"], **json.loads(r["data"])} for r in rows]


def count_records(res: str) -> int:
    return get_db().execute("SELECT COUNT(*) c FROM records WHERE res=?", (res,)).fetchone()["c"]


def find_by(res: str, field: str, value: str) -> dict | None:
    """按 JSON 字段等值查找单条记录（走表达式索引，O(logN)）。"""
    r = get_db().execute(
        f"SELECT * FROM records WHERE res=? AND json_extract(data, '$.{field}')=? LIMIT 1",
        (res, value)).fetchone()
    return {"id": r["id"], **json.loads(r["data"])} if r else None


def list_for_host(res: str, hostname: str) -> list[dict]:
    """按主机取记录（走表达式索引）；兼容多主机逗号分隔字段的匹配由调用方处理。"""
    rows = get_db().execute(
        "SELECT * FROM records WHERE res=? AND json_extract(data, '$.hostname')=? ORDER BY created_at DESC",
        (res, hostname)).fetchall()
    return [{"id": r["id"], **json.loads(r["data"])} for r in rows]


def list_like(res: str, field: str, pattern: str) -> list[dict]:
    """按 JSON 字段 LIKE 匹配（表达式索引范围扫描），用于多主机逗号列表等场景。"""
    rows = get_db().execute(
        f"SELECT * FROM records WHERE res=? AND json_extract(data, '$.{field}') LIKE ?",
        (res, pattern)).fetchall()
    return [{"id": r["id"], **json.loads(r["data"])} for r in rows]


def get_setting(k: str, default: str = "") -> str:
    r = get_db().execute("SELECT v FROM settings WHERE k=?", (k,)).fetchone()
    return r["v"] if r else default


def set_setting(k: str, v: str):
    get_db().execute("INSERT INTO settings(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, v))
    get_db().commit()
