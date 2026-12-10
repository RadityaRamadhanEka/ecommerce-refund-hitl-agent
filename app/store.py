"""SQLite companion index (`ticket_index`) for listing pending & historical tickets."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import Settings, get_settings


def _resolve_db_path(
    db_path: Path | str | None = None, settings: Settings | None = None
) -> Path:
    if db_path is not None:
        return Path(db_path)
    cfg = settings or get_settings()
    return cfg.resolved_db_path


def init_ticket_index(
    db_path: Path | str | None = None, settings: Settings | None = None
) -> Path:
    """Create the `ticket_index` table if it does not already exist."""
    resolved = _resolve_db_path(db_path=db_path, settings=settings)
    resolved.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(resolved))
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS ticket_index (
                thread_id TEXT PRIMARY KEY,
                ticket_id TEXT UNIQUE NOT NULL,
                order_id TEXT,
                customer_message TEXT NOT NULL,
                category TEXT,
                status TEXT NOT NULL,
                risk_level TEXT,
                refund_amount INTEGER NOT NULL DEFAULT 0,
                risk_reasons_json TEXT NOT NULL DEFAULT '[]',
                latency_ms REAL NOT NULL DEFAULT 0.0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.commit()
    finally:
        conn.close()
    return resolved


def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    data = dict(row)
    raw_reasons = data.pop("risk_reasons_json", "[]")
    try:
        data["risk_reasons"] = json.loads(raw_reasons)
    except (TypeError, json.JSONDecodeError):
        data["risk_reasons"] = []
    return data


def upsert_ticket_record(
    *,
    thread_id: str,
    ticket_id: str,
    order_id: str | None,
    customer_message: str,
    category: str | None,
    status: str,
    risk_level: str | None,
    refund_amount: int,
    risk_reasons: list[str] | None = None,
    latency_ms: float = 0.0,
    db_path: Path | str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Insert or update a ticket summary row while preserving original `created_at`."""
    resolved = init_ticket_index(db_path=db_path, settings=settings)
    now_iso = datetime.now(timezone.utc).isoformat()
    reasons_json = json.dumps(risk_reasons or [], ensure_ascii=False)

    conn = sqlite3.connect(str(resolved))
    conn.row_factory = sqlite3.Row
    try:
        existing = conn.execute(
            "SELECT created_at FROM ticket_index WHERE thread_id = ?",
            (thread_id,),
        ).fetchone()
        created_at = existing["created_at"] if existing is not None else now_iso

        conn.execute(
            """
            INSERT INTO ticket_index (
                thread_id, ticket_id, order_id, customer_message, category,
                status, risk_level, refund_amount, risk_reasons_json,
                latency_ms, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(thread_id) DO UPDATE SET
                order_id = excluded.order_id,
                category = excluded.category,
                status = excluded.status,
                risk_level = excluded.risk_level,
                refund_amount = excluded.refund_amount,
                risk_reasons_json = excluded.risk_reasons_json,
                latency_ms = excluded.latency_ms,
                updated_at = excluded.updated_at
            """,
            (
                thread_id,
                ticket_id,
                order_id,
                customer_message,
                category,
                status,
                risk_level,
                int(refund_amount or 0),
                reasons_json,
                float(latency_ms),
                created_at,
                now_iso,
            ),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM ticket_index WHERE thread_id = ?",
            (thread_id,),
        ).fetchone()
        assert row is not None
        return _row_to_dict(row)
    finally:
        conn.close()


def get_ticket_record(
    thread_id: str,
    db_path: Path | str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any] | None:
    """Fetch a single ticket index record by `thread_id`."""
    resolved = init_ticket_index(db_path=db_path, settings=settings)
    conn = sqlite3.connect(str(resolved))
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            "SELECT * FROM ticket_index WHERE thread_id = ?",
            (thread_id,),
        ).fetchone()
        return _row_to_dict(row) if row is not None else None
    finally:
        conn.close()


def list_ticket_records(
    status: str | None = None,
    db_path: Path | str | None = None,
    settings: Settings | None = None,
) -> list[dict[str, Any]]:
    """List indexed tickets ordered by newest update, optionally filtered by `status`."""
    resolved = init_ticket_index(db_path=db_path, settings=settings)
    conn = sqlite3.connect(str(resolved))
    conn.row_factory = sqlite3.Row
    try:
        if status:
            rows = conn.execute(
                "SELECT * FROM ticket_index WHERE status = ? ORDER BY updated_at DESC",
                (status,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM ticket_index ORDER BY updated_at DESC"
            ).fetchall()
        return [_row_to_dict(row) for row in rows]
    finally:
        conn.close()
