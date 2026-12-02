"""登录会话：MD5 密码 + Cookie wzcloud-server（与原平台协议一致）。"""
import hashlib
import secrets
import time

from . import db

COOKIE_NAME = "wzcloud-server"
SESSION_TTL = 86400 * 7

# 主题 → navbar/content/footer 附加类（实测原平台：2=dark 3=success 4~7=teal）
THEME_CLASSES = {
    "1": "",
    "2": "navbar-dark bg-dark darkbg-border-color",
    "3": "navbar-success bg-success",
    "4": "navbar-teal bg-teal",
    "5": "navbar-teal bg-teal",
    "6": "navbar-teal bg-teal",
    "7": "navbar-teal bg-teal",
}
THEME_NAMES = {"1": "经典白", "2": "暗夜黑", "3": "护眼绿", "4": "柔和绿",
               "5": "紫罗兰", "6": "神秘紫", "7": "航海蓝"}


def md5(s: str) -> str:
    return hashlib.md5(s.encode("utf-8")).hexdigest()


def ensure_admin():
    row = db.get_db().execute("SELECT * FROM users WHERE user_name='admin'").fetchone()
    if row is None:
        db.get_db().execute("INSERT INTO users(user_name,md5pwd,role) VALUES('admin',?,'管理员')", (md5("111111"),))
        db.get_db().commit()


def login(user_name: str, md5pwd: str) -> str | None:
    row = db.get_db().execute("SELECT * FROM users WHERE user_name=?", (user_name,)).fetchone()
    if row is None or row["md5pwd"] != md5pwd.lower():
        return None
    token = secrets.token_hex(16).upper()
    db.get_db().execute(
        "INSERT INTO sessions(token,user_name,theme,menu_open,created_at) VALUES(?,?,?,?,?)",
        (token, user_name, "1", 1, time.time()))
    db.get_db().commit()
    return token


def get_session(token: str | None) -> dict | None:
    if not token:
        return None
    row = db.get_db().execute("SELECT * FROM sessions WHERE token=?", (token,)).fetchone()
    if row is None:
        return None
    if time.time() - row["created_at"] > SESSION_TTL:
        db.get_db().execute("DELETE FROM sessions WHERE token=?", (token,))
        db.get_db().commit()
        return None
    return dict(row)


def logout(token: str):
    db.get_db().execute("DELETE FROM sessions WHERE token=?", (token,))
    db.get_db().commit()


def set_theme(token: str, theme: str) -> bool:
    if theme not in THEME_CLASSES:
        return False
    db.get_db().execute("UPDATE sessions SET theme=? WHERE token=?", (theme, token))
    db.get_db().commit()
    return True


def swap_menu(token: str):
    row = db.get_db().execute("SELECT menu_open FROM sessions WHERE token=?", (token,)).fetchone()
    if row:
        db.get_db().execute("UPDATE sessions SET menu_open=? WHERE token=?", (0 if row["menu_open"] else 1, token))
        db.get_db().commit()
