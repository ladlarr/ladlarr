"""The components index: storing, re-deriving and searching recipe parts.

Components are derived from the stored recipe (see
:mod:`ladlarr.extract.components`) every time a recipe is stored, and for
every stored recipe when the derivation rules change.
"""
from __future__ import annotations

import sqlite3
from typing import Any, Literal

from pydantic import BaseModel, Field

from .. import db
from ..extract import components as comp
from ..indexers import fts_query
from ..models import Component, EquipmentHit, IngredientGroup, Instruction


def derive_row(row: sqlite3.Row) -> list[Component]:
    groups = db.jload(row["ingredient_groups"])
    return comp.derive(
        row["title"], db.jload(row["ingredients"], []), [Instruction(**i) for i in db.jload(row["instructions"], [])],
        [IngredientGroup(**g) for g in groups] if groups else None, row["total_minutes"],
    )


def save(conn: sqlite3.Connection, recipe_id: int, components: list[Component]) -> None:
    """Replace a recipe's components, keeping the id of any whose key is
    unchanged (so an open link or modal survives a re-derivation)."""
    with db.tx(conn):
        keys = [c.key for c in components]
        conn.execute(
            f"DELETE FROM component WHERE recipe_id = ? AND key NOT IN ({','.join('?' * len(keys)) or 'NULL'})",
            [recipe_id, *keys],
        )
        for position, c in enumerate(components):
            values = (recipe_id, c.key, position, c.name, c.kind, db.jdump(c.headings), db.jdump(c.steps),
                      db.jdump(c.ingredients), c.ingredients_source, db.jdump([t.model_dump() for t in c.times]),
                      c.est_minutes, c.time_source)
            component_id = conn.execute(
                "INSERT INTO component(recipe_id, key, position, name, kind, headings, steps, ingredients, "
                "ingredients_source, times, est_minutes, time_source) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(recipe_id, key) DO UPDATE SET position = excluded.position, name = excluded.name, "
                "kind = excluded.kind, headings = excluded.headings, steps = excluded.steps, "
                "ingredients = excluded.ingredients, ingredients_source = excluded.ingredients_source, "
                "times = excluded.times, est_minutes = excluded.est_minutes, time_source = excluded.time_source "
                "RETURNING id",
                values,
            ).fetchone()[0]
            conn.execute("DELETE FROM component_equipment WHERE component_id = ?", (component_id,))
            conn.executemany(
                "INSERT OR IGNORE INTO component_equipment(component_id, name, equipment_id, optional, alt_group, evidence) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                [(component_id, h.name, h.equipment_id, int(h.optional), h.alt_group, h.evidence) for h in c.equipment],
            )


def rederive_all(conn: sqlite3.Connection) -> int:
    """Re-derive every stored recipe's components from stored data only."""
    rows = conn.execute("SELECT id, title, ingredients, instructions, ingredient_groups, total_minutes FROM recipe").fetchall()
    with db.tx(conn):
        for row in rows:
            save(conn, row["id"], derive_row(row))
    return len(rows)


def needing_groups(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Recipes stored before ingredient groups were read, that have named
    sections (the only recipes whose components the groups would change)."""
    return conn.execute(
        "SELECT r.id, r.url, r.indexer_id, r.title FROM recipe r WHERE r.ingredient_groups IS NULL AND r.paywalled = 0 "
        "AND (SELECT COUNT(DISTINCT json_extract(value, '$.section')) FROM json_each(r.instructions)) >= 2 "
        "ORDER BY r.indexer_id, r.id"
    ).fetchall()


def equipment_for(conn: sqlite3.Connection, component_id: int) -> list[EquipmentHit]:
    return [
        EquipmentHit(name=r["name"], equipment_id=r["equipment_id"], source="detected", optional=bool(r["optional"]),
                     alt_group=r["alt_group"], evidence=r["evidence"])
        for r in conn.execute("SELECT * FROM component_equipment WHERE component_id = ? ORDER BY name", (component_id,))
    ]


def get(conn: sqlite3.Connection, component_id: int) -> sqlite3.Row | None:
    return conn.execute(
        f"SELECT {COLUMNS} FROM component c JOIN recipe r ON r.id = c.recipe_id WHERE c.id = ?", (component_id,)
    ).fetchone()


def to_model(conn: sqlite3.Connection, row: sqlite3.Row) -> Component:
    from ..models import TimeHint

    return Component(
        key=row["key"], name=row["name"], kind=row["kind"], headings=db.jload(row["headings"], []),
        steps=db.jload(row["steps"], []), ingredients=db.jload(row["ingredients"], []),
        ingredients_source=row["ingredients_source"], times=[TimeHint(**t) for t in db.jload(row["times"], [])],
        est_minutes=row["est_minutes"], time_source=row["time_source"], equipment=equipment_for(conn, row["id"]),
    )


# ---------------------------------------------------------------- searching

# component_fts columns: name, headings, ingredients
_BM25_WEIGHTS = "10.0, 4.0, 1.0"
COLUMNS = ("c.*, r.title AS recipe_title, r.url AS recipe_url, r.image_url AS recipe_image, "
            "r.indexer_id AS recipe_indexer_id, r.total_minutes AS recipe_total, r.published_at AS recipe_published")


class ComponentFilters(BaseModel):
    query: str = ""
    indexer_ids: list[int] = Field(default_factory=list)
    max_minutes: int | None = Field(None, ge=1)
    include_unknown_time: bool = False
    kind: Literal["any", "section", "recipe"] = "any"
    equipment: list[str] = Field(default_factory=list)
    exclude_equipment: list[str] = Field(default_factory=list)
    kitchen: Literal["off", "flag", "hide"] = "off"
    sort: Literal["relevance", "time", "name", "newest"] = "relevance"
    page: int = Field(1, ge=1)
    page_size: int = Field(24, ge=1, le=200)


def query(conn: sqlite3.Connection, f: ComponentFilters) -> tuple[list[sqlite3.Row], int]:
    where: list[str] = []
    params: list[Any] = []
    joins = ""
    order = {
        "time": "c.est_minutes IS NULL, c.est_minutes ASC",
        "name": "c.name COLLATE NOCASE",
        "newest": "r.published_at IS NULL, r.published_at DESC",
        "relevance": "r.fetched_at DESC, c.position",
    }[f.sort]
    text = fts_query(f.query) if f.query else None
    if text:
        joins = ("JOIN (SELECT rowid, bm25(component_fts, " + _BM25_WEIGHTS + ") AS score "
                 "FROM component_fts WHERE component_fts MATCH ?) fts ON fts.rowid = c.id")
        params.append(text)
        if f.sort == "relevance":
            order = "fts.score, c.position"
    if f.indexer_ids:
        where.append(f"r.indexer_id IN ({','.join('?' * len(f.indexer_ids))})")
        params.extend(f.indexer_ids)
    if f.max_minutes is not None:
        clause = "c.est_minutes <= ?"
        where.append(f"({clause} OR c.est_minutes IS NULL)" if f.include_unknown_time else clause)
        params.append(f.max_minutes)
    if f.kind != "any":
        where.append("c.kind = ?")
        params.append(f.kind)
    for eid in f.equipment:
        where.append("EXISTS (SELECT 1 FROM component_equipment e WHERE e.component_id = c.id AND e.equipment_id = ?)")
        params.append(eid)
    for eid in f.exclude_equipment:
        where.append("NOT EXISTS (SELECT 1 FROM component_equipment e WHERE e.component_id = c.id AND e.equipment_id = ? "
                     "AND e.optional = 0 AND e.alt_group IS NULL)")
        params.append(eid)
    if f.kitchen == "hide":
        where.append(
            "NOT EXISTS (SELECT 1 FROM component_equipment e WHERE e.component_id = c.id AND e.equipment_id IS NOT NULL "
            "AND e.optional = 0 AND e.equipment_id NOT IN (SELECT equipment_id FROM kitchen) "
            "AND (e.alt_group IS NULL OR NOT EXISTS (SELECT 1 FROM component_equipment e2 WHERE e2.component_id = c.id "
            "AND e2.alt_group = e.alt_group AND e2.equipment_id IN (SELECT equipment_id FROM kitchen))))"
        )
    clause = ("WHERE " + " AND ".join(where)) if where else ""
    base = f"FROM component c JOIN recipe r ON r.id = c.recipe_id {joins} {clause}"
    total = conn.execute(f"SELECT COUNT(*) {base}", params).fetchone()[0]
    rows = conn.execute(
        f"SELECT {COLUMNS} {base} ORDER BY {order}, c.id DESC LIMIT ? OFFSET ?",
        [*params, f.page_size, (f.page - 1) * f.page_size],
    ).fetchall()
    return rows, total


def counts(conn: sqlite3.Connection) -> dict[str, int]:
    row = conn.execute(
        "SELECT COUNT(*) total, COUNT(DISTINCT recipe_id) recipes, SUM(kind = 'recipe') whole FROM component"
    ).fetchone()
    return {"components": row["total"], "recipes": row["recipes"], "wholeRecipes": row["whole"] or 0}
