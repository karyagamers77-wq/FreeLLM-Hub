import sqlite3
import threading
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks(
  id INTEGER PRIMARY KEY, agent TEXT, prompt TEXT, workspace TEXT, route TEXT,
  priority INTEGER, status TEXT, attempts INTEGER DEFAULT 0, max_attempts INTEGER,
  timeout INTEGER, not_before REAL DEFAULT 0, note TEXT DEFAULT '',
  created REAL, started REAL, finished REAL);
CREATE TABLE IF NOT EXISTS requests(
  id INTEGER PRIMARY KEY, ts REAL, provider TEXT, model TEXT, status TEXT,
  tokens_in INTEGER DEFAULT 0, tokens_out INTEGER DEFAULT 0, ms INTEGER);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value REAL);
"""


class DB:
    def __init__(self, path: Path):
        self.lock = threading.Lock()
        self.con = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.con.row_factory = sqlite3.Row
        self.con.execute("PRAGMA journal_mode=WAL")
        self.con.executescript(SCHEMA)

    def run(self, sql: str, *args) -> int:
        with self.lock:
            return self.con.execute(sql, args).lastrowid

    def all(self, sql: str, *args) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.con.execute(sql, args)]

    def one(self, sql: str, *args) -> dict | None:
        rows = self.all(sql, *args)
        return rows[0] if rows else None

    def update_task(self, task_id: int, **fields) -> None:
        cols = ",".join(f"{k}=?" for k in fields)  # keys come from our code only
        self.run(f"UPDATE tasks SET {cols} WHERE id=?", *fields.values(), task_id)

    def log_request(self, provider, model, status, started, usage=None) -> None:
        usage = usage or {}
        self.run("INSERT INTO requests(ts,provider,model,status,tokens_in,tokens_out,ms) VALUES(?,?,?,?,?,?,?)",
                 time.time(), provider, model, str(status), usage.get("prompt_tokens") or 0,
                 usage.get("completion_tokens") or 0, int((time.time() - started) * 1000))
