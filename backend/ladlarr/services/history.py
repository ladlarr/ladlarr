"""The activity log."""
from __future__ import annotations

import sqlite3
from typing import Any

from .. import db

EVENT_TYPES = (
    "recipeSent", "recipeLinked", "sendFailed", "searchCompleted", "indexerSynced", "indexerError", "robotsBlocked",
    "hostAdded", "hostUpdated", "hostDeleted", "indexerUpdated", "kitchenUpdated", "apiKeyRegenerated",
    "componentSent", "componentLinked", "componentSendFailed", "componentsRead",
)


def record(conn: sqlite3.Connection, event_type: str, message: str, *, level: str = "info", recipe_id: int | None = None,
           indexer_id: int | None = None, host_id: int | None = None, data: dict[str, Any] | None = None) -> None:
    conn.execute(
        "INSERT INTO history(date, event_type, level, message, recipe_id, indexer_id, host_id, data) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (db.now(), event_type, level, message, recipe_id, indexer_id, host_id, db.jdump(data or {})),
    )


def page(conn: sqlite3.Connection, *, page: int = 1, page_size: int = 50, event_type: str | None = None,
         level: str | None = None) -> dict[str, Any]:
    where, params = [], []
    if event_type:
        where.append("h.event_type = ?")
        params.append(event_type)
    if level:
        where.append("h.level = ?")
        params.append(level)
    clause = ("WHERE " + " AND ".join(where)) if where else ""
    total = conn.execute(f"SELECT COUNT(*) FROM history h {clause}", params).fetchone()[0]
    rows = conn.execute(
        f"SELECT h.*, r.title AS recipe_title, r.url AS recipe_url, i.name AS indexer_name, ho.name AS host_name "
        f"FROM history h LEFT JOIN recipe r ON r.id = h.recipe_id LEFT JOIN indexer i ON i.id = h.indexer_id "
        f"LEFT JOIN host ho ON ho.id = h.host_id {clause} ORDER BY h.id DESC LIMIT ? OFFSET ?",
        [*params, page_size, (page - 1) * page_size],
    ).fetchall()
    return {
        "page": page, "pageSize": page_size, "sortKey": "date", "sortDirection": "descending", "totalRecords": total,
        "records": [
            {"id": r["id"], "date": r["date"], "eventType": r["event_type"], "level": r["level"], "message": r["message"],
             "recipeId": r["recipe_id"], "recipeTitle": r["recipe_title"], "recipeUrl": r["recipe_url"],
             "indexerId": r["indexer_id"], "indexerName": r["indexer_name"], "hostId": r["host_id"],
             "hostName": r["host_name"], "data": db.jload(r["data"], {})}
            for r in rows
        ],
    }
