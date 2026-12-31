"""SQLite persistence for tasks, agents and their event history."""
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import json
import sqlite3
import uuid

from .adapters import AGENTS

STATUSES = ("READY", "RUNNING", "REVIEW", "DONE", "BLOCKED", "FAILED")

SCHEMA = """
CREATE TABLE agents (name TEXT PRIMARY KEY);
CREATE TABLE tasks (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL,
    agent TEXT NOT NULL REFERENCES agents(name),
    status TEXT NOT NULL CHECK(status IN ('READY','RUNNING','REVIEW','DONE','BLOCKED','FAILED')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT NOT NULL REFERENCES tasks(id),
    agent TEXT NOT NULL REFERENCES agents(name),
    kind TEXT NOT NULL,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX events_task ON events(task_id, id);
"""


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


class Store:
    def __init__(self, path):
        self.path = Path(path).resolve()

    def initialize(self):
        # Exclusive creation protects existing databases from replacement.
        with self.path.open("xb"):
            pass
        with self.connection() as db:
            db.executescript(SCHEMA)
            db.executemany("INSERT INTO agents(name) VALUES (?)", ((a,) for a in AGENTS))

    @contextmanager
    def connection(self):
        # mode=rw prevents a typo from silently creating another database.
        db = sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def _event(db, task_id, agent, kind, payload, timestamp):
        db.execute(
            "INSERT INTO events(task_id,agent,kind,payload,created_at) VALUES (?,?,?,?,?)",
            (task_id, agent, kind, json.dumps(payload, ensure_ascii=False), timestamp),
        )

    def agents(self):
        with self.connection() as db:
            return [r["name"] for r in db.execute("SELECT name FROM agents ORDER BY name")]

    def register_agents(self):
        """Add missing built-in agents to an existing database."""
        with self.connection() as db:
            db.executemany("INSERT OR IGNORE INTO agents(name) VALUES (?)", ((a,) for a in AGENTS))

    def add_task(self, name, description, agent):
        if not name.strip():
            raise ValueError("Nazwa zadania nie może być pusta.")
        if agent not in AGENTS:
            raise ValueError("Nieznany agent.")
        task_id, timestamp = str(uuid.uuid4()), now()
        with self.connection() as db:
            db.execute("INSERT OR IGNORE INTO agents(name) VALUES (?)", (agent,))
            db.execute("INSERT INTO tasks VALUES (?,?,?,?,?,?,?)",
                       (task_id, name.strip(), description, agent, "READY", timestamp, timestamp))
            self._event(db, task_id, agent, "CREATED", {"status": "READY"}, timestamp)
        return task_id

    def list_tasks(self):
        with self.connection() as db:
            return [dict(r) for r in db.execute("SELECT * FROM tasks ORDER BY created_at, id")]

    def _task(self, db, task_id):
        row = db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        if row is None:
            raise ValueError("Nie znaleziono zadania.")
        return row

    def get_task(self, task_id):
        with self.connection() as db:
            return dict(self._task(db, task_id))

    def claim_task(self, task_id, agent):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            task = self._task(db, task_id)
            if task["agent"] != agent or task["status"] != "READY":
                raise ValueError("Zadanie musi mieć status READY i właściwego agenta.")
            timestamp = now()
            db.execute("UPDATE tasks SET status='RUNNING', updated_at=? WHERE id=?",
                       (timestamp, task_id))
            self._event(db, task_id, agent, "STATUS_CHANGED",
                        {"from": "READY", "to": "RUNNING"}, timestamp)
            return dict(self._task(db, task_id))

    def finish_execution(self, task_id, result, agent="Codex"):
        status = "REVIEW" if result.successful else "FAILED"
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            task = self._task(db, task_id)
            if task["agent"] != agent or task["status"] != "RUNNING":
                raise ValueError("Zadanie nie jest w stanie RUNNING dla wskazanego agenta.")
            timestamp = now()
            self._event(db, task_id, agent, "RESULT",
                        {"summary": result.summary, "successful": result.successful,
                         "metadata": result.metadata}, timestamp)
            db.execute("UPDATE tasks SET status=?, updated_at=? WHERE id=?",
                       (status, timestamp, task_id))
            self._event(db, task_id, agent, "STATUS_CHANGED",
                        {"from": "RUNNING", "to": status}, timestamp)

    def set_status(self, task_id, status):
        if status not in STATUSES:
            raise ValueError("Nieznany status.")
        with self.connection() as db:
            task = self._task(db, task_id)
            if task["status"] == status:
                return
            timestamp = now()
            db.execute("UPDATE tasks SET status=?, updated_at=? WHERE id=?",
                       (status, timestamp, task_id))
            self._event(db, task_id, task["agent"], "STATUS_CHANGED",
                        {"from": task["status"], "to": status}, timestamp)

    def record_result(self, task_id, summary, successful):
        if not summary.strip():
            raise ValueError("Wynik nie może być pusty.")
        with self.connection() as db:
            task = self._task(db, task_id)
            self._event(db, task_id, task["agent"], "RESULT",
                        {"summary": summary, "successful": bool(successful)}, now())

    def history(self, task_id):
        with self.connection() as db:
            self._task(db, task_id)
            rows = db.execute("SELECT * FROM events WHERE task_id=? ORDER BY id", (task_id,))
            result = []
            for row in rows:
                event = dict(row)
                event["payload"] = json.loads(event["payload"])
                result.append(event)
            return result
