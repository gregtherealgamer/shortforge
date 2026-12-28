from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

ROOT = Path(__file__).resolve().parent.parent
STORAGE_DIR = Path(os.getenv("STORAGE_DIR", ROOT / "storage")).resolve()
DB_PATH = Path(os.getenv("DATABASE_PATH", STORAGE_DIR / "shortforge.sqlite3")).resolve()
DB_PATH.parent.mkdir(parents=True, exist_ok=True)


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    connection = sqlite3.connect(DB_PATH, timeout=30)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("PRAGMA busy_timeout = 30000")
        connection.execute("PRAGMA journal_mode = WAL")
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def init_db() -> None:
    with connect() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                payload TEXT NOT NULL
            )
        """)
        db.execute("CREATE INDEX IF NOT EXISTS jobs_created_at_idx ON jobs(created_at DESC)")


def save_job(job: dict[str, Any]) -> None:
    payload = json.dumps(job, ensure_ascii=False)
    with connect() as db:
        db.execute(
            """
            INSERT INTO jobs(id, status, created_at, payload)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                status = excluded.status,
                created_at = excluded.created_at,
                payload = excluded.payload
            """,
            (job["id"], job["status"], job["created_at"], payload),
        )


def get_job(job_id: str) -> dict[str, Any] | None:
    with connect() as db:
        row = db.execute("SELECT payload FROM jobs WHERE id = ?", (job_id,)).fetchone()
    return json.loads(row["payload"]) if row else None


def list_jobs() -> list[dict[str, Any]]:
    with connect() as db:
        rows = db.execute("SELECT payload FROM jobs ORDER BY created_at DESC").fetchall()
    return [json.loads(row["payload"]) for row in rows]


def delete_job(job_id: str) -> dict[str, Any] | None:
    with connect() as db:
        row = db.execute("SELECT payload FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not row:
            return None
        db.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
    return json.loads(row["payload"])


def recover_interrupted_jobs() -> list[str]:
    """Requeue unfinished work after a process restart."""
    jobs = list_jobs()
    recovered: list[str] = []
    for job in jobs:
        if job.get("status") in {"queued", "processing"}:
            job["status"] = "queued"
            job["progress"] = 0
            job["message"] = "Resuming after server restart…"
            save_job(job)
            recovered.append(job["id"])
    return recovered


init_db()
