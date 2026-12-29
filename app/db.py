"""Dasturning o'z ma'lumotlari (SQLite): foydalanuvchilar, xodimlar, sozlamalar, nakladnoylar, Telegram foydalanuvchilari."""
import hashlib
import json
import os
import secrets
import sqlite3
import threading

DB_PATH = os.environ.get("OMBOR_DB", os.path.join(os.path.dirname(__file__), "..", "data", "ombor.db"))
_lock = threading.Lock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
  password_hash TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'manager',
  can_edit_price INTEGER NOT NULL DEFAULT 1, can_reports INTEGER NOT NULL DEFAULT 0,
  active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, user_id INTEGER NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS staff(id INTEGER PRIMARY KEY, kind TEXT NOT NULL, name TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS projects(id INTEGER PRIMARY KEY, name TEXT NOT NULL, client_id INTEGER, active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS groups(inventory_id INTEGER PRIMARY KEY, grp TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS nakls(
  id INTEGER PRIMARY KEY, no TEXT, date TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP, kind TEXT,
  client_id INTEGER, client_name TEXT, obligation_id INTEGER, total REAL, currency TEXT,
  project TEXT, manager TEXT, picker TEXT, engineer TEXT, calc_id INTEGER, comment TEXT, created_by TEXT);  -- engineer, calc_id: eski, ishlatilmaydi
CREATE TABLE IF NOT EXISTS nakl_lines(id INTEGER PRIMARY KEY, nakl_id INTEGER, inventory_id INTEGER, name TEXT, qty REAL, price REAL, cost REAL);
CREATE TABLE IF NOT EXISTS tg_users(
  tg_user_id INTEGER PRIMARY KEY, chat_id INTEGER, tg_name TEXT, lang TEXT,
  counterparty_id INTEGER UNIQUE, cp_name TEXT, phone TEXT, linked_at TEXT);
CREATE TABLE IF NOT EXISTS employees(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, position TEXT, phone TEXT, hired TEXT, note TEXT,
  active INTEGER NOT NULL DEFAULT 1, photo BLOB, photo_type TEXT, photo_v INTEGER DEFAULT 0, created_at TEXT);
CREATE TABLE IF NOT EXISTS emp_salary(id INTEGER PRIMARY KEY, emp_id INTEGER NOT NULL, from_month TEXT NOT NULL, amount REAL NOT NULL);
CREATE TABLE IF NOT EXISTS emp_month(
  emp_id INTEGER NOT NULL, month TEXT NOT NULL, base REAL, kpi REAL DEFAULT 0, kpi_note TEXT,
  fine REAL DEFAULT 0, fine_note TEXT, PRIMARY KEY(emp_id, month));
CREATE TABLE IF NOT EXISTS emp_pay(
  id INTEGER PRIMARY KEY, emp_id INTEGER NOT NULL, month TEXT NOT NULL, date TEXT NOT NULL, kind TEXT NOT NULL,
  amount REAL NOT NULL, note TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS nakl_buys(
  id INTEGER PRIMARY KEY, nakl_id INTEGER, inventory_id INTEGER, name TEXT, qty REAL, price REAL,
  supplier_id INTEGER, supplier_name TEXT, posted_nakl_id INTEGER);
"""

# Eski bazaga keyin qo'shilgan ustunlar: (jadval, ustun, turi)
MIGRATIONS = [
    ("nakls", "tg_status", "TEXT"),
    # yig'ish jarayoni: status = pending (yig'ilmoqda) | done (genfin'da o'tgan) | cancelled; NULL = eski, o'tgan
    ("nakls", "status", "TEXT"), ("nakls", "picker_id", "INTEGER"), ("nakls", "manager_id", "INTEGER"),
    ("nakls", "created_by_id", "INTEGER"), ("nakls", "parent_id", "INTEGER"), ("nakls", "posted_at", "TEXT"),
    ("nakls", "posted_by", "TEXT"), ("nakls", "post_error", "TEXT"), ("nakls", "pick_chat", "INTEGER"),
    ("nakls", "pick_msg", "INTEGER"), ("nakls", "pick_status", "TEXT"),
    ("staff", "phone", "TEXT"),
    ("tg_users", "staff_id", "INTEGER"), ("tg_users", "role", "TEXT"),
    ("employees", "last_name", "TEXT"), ("employees", "first_name", "TEXT"),
]

DEFAULTS = {
    "direction_name": "AURATON",
    "rate_mode": "auto",
    "rate_manual": "12950",
    "debt_currency": "USD",
    "firm_name": "",
    "firm_phone": "",
    "print_format": "A4",
    "print_balance": "1",
    "min_stock": "5",
    "nakl_counter": "1",
}


def conn():
    os.makedirs(os.path.dirname(os.path.abspath(DB_PATH)), exist_ok=True)
    c = sqlite3.connect(DB_PATH, check_same_thread=False)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    return c


_conn = None


def db():
    global _conn
    if _conn is None:
        _conn = conn()
        _conn.executescript(SCHEMA)
        for table, col, typ in MIGRATIONS:
            cols = {r[1] for r in _conn.execute(f"PRAGMA table_info({table})")}
            if col not in cols:
                _conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")
        # eski xodimlar: bitta FIO -> familiya (1-so'z) va ism (2-so'z), otasining ismi tashlanadi
        for eid, name in _conn.execute("SELECT id,name FROM employees WHERE last_name IS NULL").fetchall():
            w = (name or "").split()
            last, first = (w[0] if w else ""), (w[1] if len(w) > 1 else "")
            _conn.execute("UPDATE employees SET last_name=?, first_name=? WHERE id=?", (last, first, eid))
        # ko'rsatiladigan ism: avval ism, keyin familiya
        _conn.execute("UPDATE employees SET name=TRIM(COALESCE(first_name,'')||' '||COALESCE(last_name,'')) "
                      "WHERE last_name IS NOT NULL AND name IS NOT TRIM(COALESCE(first_name,'')||' '||COALESCE(last_name,''))")
        for k, v in DEFAULTS.items():
            _conn.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, v))
        _conn.commit()
    return _conn


def q(sql, args=()):
    with _lock:
        return [dict(r) for r in db().execute(sql, args).fetchall()]


def q1(sql, args=()):
    rows = q(sql, args)
    return rows[0] if rows else None


def ex(sql, args=()):
    with _lock:
        cur = db().execute(sql, args)
        db().commit()
        return cur.lastrowid


def get_settings():
    return {r["key"]: r["value"] for r in q("SELECT key,value FROM settings")}


def set_settings(values: dict):
    with _lock:
        for k, v in values.items():
            db().execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, str(v)))
        db().commit()


def next_counter(key):
    with _lock:
        row = db().execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        n = int(row[0]) if row else 1
        db().execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(n + 1)))
        db().commit()
        return n


# ---------- parollar ----------
def hash_password(pw: str) -> str:
    salt = secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 200_000).hex()
    return f"{salt}${h}"


def check_password(pw: str, stored: str) -> bool:
    try:
        salt, h = stored.split("$", 1)
    except ValueError:
        return False
    return secrets.compare_digest(hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 200_000).hex(), h)


def dumps(x):
    return json.dumps(x, ensure_ascii=False)
