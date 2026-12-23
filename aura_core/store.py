"""Lưu hội thoại, nhật ký chạy và trạng thái bằng SQLite."""
import sqlite3
import threading
import time
from datetime import datetime

from .paths import DATA

SCHEMA = """
CREATE TABLE IF NOT EXISTS messages(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, role TEXT, source TEXT, text TEXT);
CREATE TABLE IF NOT EXISTS claude_runs(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, day TEXT, kind TEXT, status TEXT, seconds REAL);
CREATE TABLE IF NOT EXISTS state(key TEXT PRIMARY KEY, value TEXT);
"""


class Store:
    def __init__(self, path=None):
        path = path or DATA / "aura.db"
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None, timeout=30)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def _run(self, sql, args=()):
        with self.lock:
            return self.db.execute(sql, args).fetchall()

    def add_message(self, role, source, text):
        with self.lock:
            return self.db.execute(
                "INSERT INTO messages(ts, role, source, text) VALUES(?,?,?,?)",
                (time.time(), role, source, text)).lastrowid

    def messages_after(self, last_id, limit=200):
        rows = self._run("SELECT * FROM messages WHERE id > ? ORDER BY id DESC LIMIT ?", (last_id, limit))
        return [dict(r) for r in reversed(rows)]

    def get(self, key, default=None):
        rows = self._run("SELECT value FROM state WHERE key=?", (key,))
        return rows[0]["value"] if rows else default

    def set(self, key, value):
        if value is None:
            self._run("DELETE FROM state WHERE key=?", (key,))
        else:
            self._run("INSERT INTO state(key,value) VALUES(?,?) "
                      "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))

    def log_run(self, kind, status, seconds):
        self._run("INSERT INTO claude_runs(ts, day, kind, status, seconds) VALUES(?,?,?,?,?)",
                  (time.time(), datetime.now().strftime("%Y-%m-%d"), kind, status, seconds))

    def runs_today(self, kind=None):
        day = datetime.now().strftime("%Y-%m-%d")
        if kind:
            return self._run("SELECT COUNT(*) n FROM claude_runs WHERE day=? AND kind=?", (day, kind))[0]["n"]
        return self._run("SELECT COUNT(*) n FROM claude_runs WHERE day=?", (day,))[0]["n"]
