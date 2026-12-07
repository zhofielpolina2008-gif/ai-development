"""SQLite-сховище станів і записів про виконання дії."""

import json
import os
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import asdict
from pathlib import Path

from dotenv import load_dotenv

from .state import Run, Step

load_dotenv(Path(__file__).resolve().parents[1] / ".env")
RUNS_DIR = Path(os.getenv("RUNS_DIR", "runs"))


@contextmanager
def connect():
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(RUNS_DIR / "requests.sqlite3", timeout=5)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS runs (
            id TEXT PRIMARY KEY, status TEXT NOT NULL, created TEXT NOT NULL, body TEXT NOT NULL
        )""")
        db.execute("""CREATE TABLE IF NOT EXISTS actions (
            id TEXT PRIMARY KEY, run_id TEXT NOT NULL, result TEXT
        )""")
        yield db


def unpack(body: str) -> Run:
    data = json.loads(body)
    data["steps"] = [Step(**item) for item in data["steps"]]
    return Run(**data)


def save(run: Run, *, expected_status: str | None = None) -> bool:
    body = json.dumps(asdict(run), ensure_ascii=False)
    with connect() as db:
        if expected_status is not None:
            cursor = db.execute(
                "UPDATE runs SET status=?, body=? WHERE id=? AND status=?",
                (run.status, body, run.run_id, expected_status),
            )
            return cursor.rowcount == 1
        db.execute("""INSERT INTO runs (id,status,created,body) VALUES (?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET status=excluded.status, body=excluded.body""",
            (run.run_id, run.status, run.created_at or "", body))
        return True


def load(run_id: str) -> Run | None:
    with connect() as db:
        row = db.execute("SELECT body FROM runs WHERE id=?", (run_id,)).fetchone()
    return unpack(row[0]) if row else None


def list_runs(status: str | None = None) -> list[Run]:
    with connect() as db:
        if status is None:
            rows = db.execute("SELECT body FROM runs ORDER BY created DESC").fetchall()
        else:
            rows = db.execute("SELECT body FROM runs WHERE status=? ORDER BY created DESC", (status,)).fetchall()
    return [unpack(row[0]) for row in rows]


def action(action_id: str) -> dict | None:
    with connect() as db:
        row = db.execute("SELECT run_id,result FROM actions WHERE id=?", (action_id,)).fetchone()
    return {"run_id": row[0], "result": json.loads(row[1]) if row[1] else None} if row else None


def claim(action_id: str, run_id: str) -> bool:
    with connect() as db:
        cursor = db.execute("INSERT OR IGNORE INTO actions VALUES (?, ?, NULL)", (action_id, run_id))
        return cursor.rowcount == 1


def finish_action(action_id: str, result: dict) -> None:
    with connect() as db:
        db.execute("UPDATE actions SET result=? WHERE id=?", (json.dumps(result, ensure_ascii=False), action_id))


def release(action_id: str) -> None:
    with connect() as db:
        db.execute("DELETE FROM actions WHERE id=? AND result IS NULL", (action_id,))
