"""SQLite persistence layer (parameterised queries only)."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator

import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL CHECK (kind IN ('lost', 'found')),
    description TEXT NOT NULL,
    location TEXT NOT NULL,
    event_time TEXT NOT NULL,
    contact TEXT NOT NULL,
    image_file TEXT,
    attributes TEXT NOT NULL DEFAULT '{}',
    hidden_details TEXT NOT NULL DEFAULT '',
    token TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_reports_kind_status ON reports(kind, status);
CREATE TABLE IF NOT EXISTS matches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lost_id INTEGER NOT NULL REFERENCES reports(id),
    found_id INTEGER NOT NULL REFERENCES reports(id),
    score REAL NOT NULL,
    breakdown TEXT NOT NULL,
    reasoning TEXT NOT NULL,
    decision TEXT NOT NULL,
    status TEXT NOT NULL,
    questions TEXT NOT NULL DEFAULT '[]',
    attempts INTEGER NOT NULL DEFAULT 0,
    handover TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (lost_id, found_id)
);
CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    report_id INTEGER,
    match_id INTEGER,
    message TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""

_MATCH_UPDATABLE = {"status", "attempts", "handover", "questions"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    """Open a connection, commit on success, roll back on error, always close."""
    conn = sqlite3.connect(config.db_path())
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    """Create tables if they do not exist (idempotent)."""
    with connect() as conn:
        conn.executescript(SCHEMA)


def _report(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    d = dict(row)
    d["attributes"] = json.loads(d["attributes"] or "{}")
    return d


def _match(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    d = dict(row)
    d["breakdown"] = json.loads(d["breakdown"])
    d["questions"] = json.loads(d["questions"] or "[]")
    return d


def insert_report(kind: str, description: str, location: str, event_time: str, contact: str,
                  image_file: str | None, attributes: dict, hidden_details: str, token: str) -> int:
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO reports (kind, description, location, event_time, contact, image_file,"
            " attributes, hidden_details, token, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (kind, description, location, event_time, contact, image_file,
             json.dumps(attributes), hidden_details, token, _now()),
        )
        return int(cur.lastrowid)


def get_report(report_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        return _report(conn.execute("SELECT * FROM reports WHERE id = ?", (report_id,)).fetchone())


def open_reports(kind: str) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM reports WHERE kind = ? AND status = 'open' ORDER BY id", (kind,)
        ).fetchall()
    return [_report(r) for r in rows]  # type: ignore[misc]


def set_report_status(report_id: int, status: str) -> None:
    with connect() as conn:
        conn.execute("UPDATE reports SET status = ? WHERE id = ?", (status, report_id))


def insert_match(lost_id: int, found_id: int, score: float, breakdown: dict, reasoning: str,
                 decision: str, status: str, questions: list[str]) -> int | None:
    """Insert a match; returns None if this pair already exists."""
    with connect() as conn:
        cur = conn.execute(
            "INSERT OR IGNORE INTO matches (lost_id, found_id, score, breakdown, reasoning,"
            " decision, status, questions, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (lost_id, found_id, score, json.dumps(breakdown), reasoning, decision, status,
             json.dumps(questions), _now()),
        )
        return int(cur.lastrowid) if cur.rowcount else None


def get_match(match_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        return _match(conn.execute("SELECT * FROM matches WHERE id = ?", (match_id,)).fetchone())


def matches_for_report(report_id: int) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM matches WHERE lost_id = ? OR found_id = ? ORDER BY score DESC",
            (report_id, report_id),
        ).fetchall()
    return [_match(r) for r in rows]  # type: ignore[misc]


def matches_by_status(status: str) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM matches WHERE status = ? ORDER BY score DESC", (status,)
        ).fetchall()
    return [_match(r) for r in rows]  # type: ignore[misc]


def update_match(match_id: int, **fields: Any) -> None:
    """Update whitelisted columns of a match."""
    bad = set(fields) - _MATCH_UPDATABLE
    if bad:
        raise ValueError(f"Cannot update columns: {sorted(bad)}")
    if "questions" in fields:
        fields["questions"] = json.dumps(fields["questions"])
    sets = ", ".join(f"{col} = ?" for col in fields)  # column names come from the whitelist
    with connect() as conn:
        conn.execute(f"UPDATE matches SET {sets} WHERE id = ?", (*fields.values(), match_id))


def close_other_matches(report_ids: list[int], keep_match_id: int) -> None:
    """Close every still-open match that involves the given (now returned) reports."""
    marks = ",".join("?" * len(report_ids))
    with connect() as conn:
        conn.execute(
            f"UPDATE matches SET status = 'closed' WHERE id != ? AND status IN"
            f" ('awaiting_verification', 'pending_review')"
            f" AND (lost_id IN ({marks}) OR found_id IN ({marks}))",
            (keep_match_id, *report_ids, *report_ids),
        )


def add_notification(report_id: int | None, match_id: int | None, message: str) -> None:
    """Store a notification; ``report_id=None`` means campus staff."""
    with connect() as conn:
        conn.execute(
            "INSERT INTO notifications (report_id, match_id, message, created_at) VALUES (?,?,?,?)",
            (report_id, match_id, message, _now()),
        )


def notifications_for(report_id: int) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT id, message, created_at FROM notifications WHERE report_id = ? ORDER BY id",
            (report_id,),
        ).fetchall()
    return [dict(r) for r in rows]

def public_found_items(limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
    """Return safe, public information about open found-item reports."""
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT id, description, location, event_time,
                   image_file, attributes, status
            FROM reports
            WHERE kind = 'found' AND status = 'open'
            ORDER BY created_at DESC
            LIMIT ? OFFSET ?
            """,
            (limit, offset),
        ).fetchall()

    items = []

    for row in rows:
        item = dict(row)
        item["attributes"] = json.loads(item["attributes"] or "{}")
        items.append(item)

    return items
