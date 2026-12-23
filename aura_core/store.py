"""Lưu hội thoại, nhật ký chạy và trạng thái bằng SQLite."""
import json
import os
import sqlite3
import threading
import time
import unicodedata
from datetime import datetime

from .paths import DATA

VERSION = 2  # tăng lên mỗi khi đổi cấu trúc bảng; Aura sao lưu trước khi nâng cấp
SCHEMA = """
CREATE TABLE IF NOT EXISTS messages(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, role TEXT, source TEXT, text TEXT);
CREATE TABLE IF NOT EXISTS conversations(
  id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, session_id TEXT, updated REAL);
CREATE TABLE IF NOT EXISTS claude_runs(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, day TEXT, kind TEXT, status TEXT, seconds REAL);
CREATE TABLE IF NOT EXISTS state(key TEXT PRIMARY KEY, value TEXT);
"""


def fold(text):
    """Bỏ hoa thường và dấu tiếng Việt để tìm kiếm: "Đà Lạt" khớp "da lat"."""
    text = unicodedata.normalize("NFD", (text or "").casefold().replace("đ", "d"))
    return "".join(c for c in text if not unicodedata.combining(c))


def make_title(text):
    line = " ".join(text.split())
    return line if len(line) <= 60 else line[:59].rstrip() + "…"


class Store:
    def __init__(self, path=None):
        path = path or DATA / "aura.db"
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None, timeout=30)
        self.db.row_factory = sqlite3.Row
        self.db.create_function("fold", 1, fold)
        found = self._version()
        if found > VERSION:
            raise SystemExit(f"{path} do bản Aura mới hơn tạo ra. Hãy cập nhật Aura rồi chạy lại.")
        if found < VERSION:
            if self._run("SELECT 1 FROM sqlite_master WHERE type='table'"):
                self._backup(path, found)
            self._upgrade()

    def _version(self):
        return self._run("PRAGMA user_version")[0][0]

    def _backup(self, path, version):
        folder = path.parent / "backup"
        folder.mkdir(exist_ok=True, mode=0o700)
        target = folder / f"{path.stem}-v{version}-{datetime.now():%Y%m%d-%H%M%S-%f}.db"
        os.close(os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
        copy = sqlite3.connect(str(target))
        try:
            self.db.backup(copy)
        finally:
            copy.close()

    def _upgrade(self):
        """Mọi thay đổi nằm trong một giao dịch: lỗi giữa chừng thì cơ sở dữ liệu giữ nguyên như cũ."""
        with self.lock:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                if self._version() < VERSION:  # tiến trình khác có thể vừa nâng cấp xong
                    for statement in filter(str.strip, SCHEMA.split(";")):
                        self.db.execute(statement)
                    self._split_conversations()
                    columns = {r["name"] for r in self._run("PRAGMA table_info(messages)")}
                    for column in ("model", "images"):  # images: danh sách tên tệp trong data/anh, dạng JSON
                        if column not in columns:
                            self._run(f"ALTER TABLE messages ADD COLUMN {column} TEXT")
                    self._run("CREATE INDEX IF NOT EXISTS messages_conversation ON messages(conversation_id, id)")
                    self._run(f"PRAGMA user_version={VERSION}")
                self.db.execute("COMMIT")
            except BaseException:
                self.db.execute("ROLLBACK")
                raise

    def _run(self, sql, args=()):
        with self.lock:
            return self.db.execute(sql, args).fetchall()

    def _split_conversations(self):
        """Bản đầu chưa tách hội thoại: gom tin nhắn cũ vào một hội thoại."""
        if "conversation_id" in {r["name"] for r in self._run("PRAGMA table_info(messages)")}:
            return
        self.db.execute("ALTER TABLE messages ADD COLUMN conversation_id INTEGER")
        first = self._run("SELECT text FROM messages WHERE role='user' AND text NOT LIKE '/%' ORDER BY id")
        if first:
            updated = self._run("SELECT MAX(ts) t FROM messages WHERE role<>'notice'")[0]["t"]
            conversation = self.create_conversation(first[0]["text"], updated)
            self.set_session(conversation, self.get("session_id"))
            self._run("UPDATE messages SET conversation_id=? WHERE role<>'notice'", (conversation,))
            self.set("conversation_id", conversation)
        self._run("DELETE FROM state WHERE key IN ('session_id', 'session_ts')")

    # Hội thoại. Tin có conversation_id NULL là hoạt động chung: thông báo tác vụ và lệnh /...
    def create_conversation(self, first_text, updated=None):
        with self.lock:
            return self.db.execute("INSERT INTO conversations(title, updated) VALUES(?,?)",
                                   (make_title(first_text), updated or time.time())).lastrowid

    def conversation(self, conversation):
        rows = self._run("SELECT * FROM conversations WHERE id=?", (conversation,))
        return dict(rows[0]) if rows else None

    def conversations(self, search="", limit=300):
        like = "%" + fold(search).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        return [dict(r) for r in self._run(
            "SELECT id, title, updated FROM conversations c WHERE ?='%%' OR fold(title) LIKE ? ESCAPE '\\' "
            "OR EXISTS(SELECT 1 FROM messages m WHERE m.conversation_id=c.id AND fold(m.text) LIKE ? ESCAPE '\\') "
            "ORDER BY updated DESC LIMIT ?", (like, like, like, limit))]

    def set_session(self, conversation, session):
        self._run("UPDATE conversations SET session_id=? WHERE id=?", (session, conversation))

    def rename_conversation(self, conversation, title):
        self._run("UPDATE conversations SET title=? WHERE id=?", (make_title(title), conversation))

    def delete_conversation(self, conversation):
        with self.lock:
            self._run("DELETE FROM messages WHERE conversation_id=?", (conversation,))
            self._run("DELETE FROM conversations WHERE id=?", (conversation,))
            if self.get("conversation_id") == str(conversation):
                self.set("conversation_id", None)

    def add_message(self, role, source, text, conversation=None, model=None, images=()):
        now = time.time()
        with self.lock:
            if conversation:
                self._run("UPDATE conversations SET updated=? WHERE id=?", (now, conversation))
            return self.db.execute(
                "INSERT INTO messages(ts, role, source, text, conversation_id, model, images) VALUES(?,?,?,?,?,?,?)",
                (now, role, source, text, conversation, model, json.dumps(images) if images else None)).lastrowid

    def messages_after(self, last_id, conversation=None, limit=2000):
        rows = self._run("SELECT id, ts, role, source, text, model, images FROM messages WHERE id > ? AND conversation_id IS ? "
                         "ORDER BY id DESC LIMIT ?", (last_id, conversation, limit))
        return [{**dict(r), "images": json.loads(r["images"] or "[]")} for r in reversed(rows)]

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
