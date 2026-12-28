from __future__ import annotations

import json
import os
import sqlite3
import time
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
        db.execute("""
            CREATE TABLE IF NOT EXISTS integration_connections (
                provider TEXT PRIMARY KEY,
                encrypted_tokens TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS integration_oauth_states (
                state TEXT PRIMARY KEY,
                provider TEXT NOT NULL,
                expires_at INTEGER NOT NULL
            )
        """)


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


def save_oauth_state(state: str, provider: str, expires_at: int) -> None:
    with connect() as db:
        db.execute("DELETE FROM integration_oauth_states WHERE expires_at <= ?", (int(time.time()),))
        db.execute(
            "INSERT INTO integration_oauth_states(state, provider, expires_at) VALUES (?, ?, ?)",
            (state, provider, expires_at),
        )


def consume_oauth_state(state: str, now: int) -> str | None:
    with connect() as db:
        row = db.execute(
            "DELETE FROM integration_oauth_states WHERE state = ? AND expires_at > ? "
            "RETURNING provider",
            (state, now),
        ).fetchone()
    return row["provider"] if row else None


def save_integration_tokens(provider: str, encrypted_tokens: str, updated_at: str) -> None:
    with connect() as db:
        db.execute(
            """
            INSERT INTO integration_connections(provider, encrypted_tokens, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(provider) DO UPDATE SET
                encrypted_tokens = excluded.encrypted_tokens,
                updated_at = excluded.updated_at
            """,
            (provider, encrypted_tokens, updated_at),
        )


def get_integration_tokens(provider: str) -> str | None:
    with connect() as db:
        row = db.execute(
            "SELECT encrypted_tokens FROM integration_connections WHERE provider = ?",
            (provider,),
        ).fetchone()
    return row["encrypted_tokens"] if row else None


def list_connected_integrations() -> set[str]:
    with connect() as db:
        rows = db.execute("SELECT provider FROM integration_connections").fetchall()
    return {row["provider"] for row in rows}


def delete_integration(provider: str) -> bool:
    with connect() as db:
        cursor = db.execute("DELETE FROM integration_connections WHERE provider = ?", (provider,))
    return cursor.rowcount > 0


init_db()
