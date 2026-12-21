"""The local recipe catalogue: storing recipes and searching/filtering them."""
from __future__ import annotations

import sqlite3
import time
from typing import Any, Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import BaseModel, Field

from .. import db
from ..extract import equipment as eq
from ..indexers import fts_query
from . import components
from ..models import EquipmentHit, IngredientGroup, Instruction, RecipeData

TRACKING_PREFIXES = ("utm_", "mc_", "fbclid", "gclid", "msclkid", "ref", "_ga")


def url_key(url: str) -> str:
    parts = urlsplit(url.strip())
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query) if not k.lower().startswith(TRACKING_PREFIXES)])
    path = parts.path.rstrip("/") or "/"
    return urlunsplit(("https" if parts.scheme in ("http", "https") else parts.scheme, parts.netloc.lower(), path, query, ""))


# ---------------------------------------------------------------- storing

def upsert(conn: sqlite3.Connection, indexer_id: int | None, data: RecipeData) -> int:
    values = {
        "indexer_id": indexer_id,
        "url": data.url,
        "url_key": url_key(data.url),
        "title": data.title,
        "description": data.description,
        "author": data.author,
        "image_url": data.image_url,
        "prep_minutes": data.prep_minutes,
        "cook_minutes": data.cook_minutes,
        "total_minutes": data.total_minutes,
        "time_text": db.jdump(data.time_text),
        "yield_text": data.yield_text,
        "servings": data.servings,
        "cuisine": db.jdump(data.cuisine),
        "category": db.jdump(data.category),
        "diet": db.jdump(data.diet),
        "keywords": db.jdump(data.keywords),
        "nutrition": db.jdump(data.nutrition) if data.nutrition else None,
        "rating": data.rating,
        "rating_count": data.rating_count,
        "ingredients": db.jdump(data.ingredients),
        "ingredient_groups": (db.jdump([g.model_dump() for g in data.ingredient_groups])
                              if data.ingredient_groups is not None else None),
        "instructions": db.jdump([i.model_dump() for i in data.instructions]),
        "extras": db.jdump(data.extras),
        "published_at": data.published_at,
        "paywalled": int(data.paywalled),
        "source": data.source,
        "jsonld": db.jdump(data.jsonld) if data.jsonld else None,
        "fetched_at": db.now(),
        "updated_at": db.now(),
    }
    cols = ", ".join(values)
    marks = ", ".join(f":{k}" for k in values)
    updates = ", ".join(f"{k} = excluded.{k}" for k in values if k != "url_key")
    with db.tx(conn):
        recipe_id = conn.execute(
            f"INSERT INTO recipe({cols}) VALUES ({marks}) ON CONFLICT(url_key) DO UPDATE SET {updates} RETURNING id",
            values,
        ).fetchone()[0]
        conn.execute("DELETE FROM recipe_equipment WHERE recipe_id = ?", (recipe_id,))
        conn.executemany(
            "INSERT OR IGNORE INTO recipe_equipment(recipe_id, name, equipment_id, source, optional, alt_group, evidence) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            [(recipe_id, h.name, h.equipment_id, h.source, int(h.optional), h.alt_group, h.evidence) for h in data.equipment],
        )
        components.save(conn, recipe_id, components.derive_row(
            conn.execute("SELECT * FROM recipe WHERE id = ?", (recipe_id,)).fetchone()))
    return recipe_id


def touch(conn: sqlite3.Connection, recipe_id: int) -> None:
    conn.execute("UPDATE recipe SET fetched_at = ? WHERE id = ?", (db.now(), recipe_id))


def lookup(conn: sqlite3.Connection, url: str) -> sqlite3.Row | None:
    key = url_key(url)
    return conn.execute(
        "SELECT * FROM recipe WHERE url_key = ? UNION ALL "
        "SELECT r.* FROM recipe_alias a JOIN recipe r ON r.id = a.recipe_id WHERE a.url_key = ? LIMIT 1",
        (key, key),
    ).fetchone()


def add_alias(conn: sqlite3.Connection, url: str, recipe_id: int) -> None:
    key = url_key(url)
    if conn.execute("SELECT 1 FROM recipe WHERE url_key = ?", (key,)).fetchone():
        return
    conn.execute(
        "INSERT INTO recipe_alias(url_key, recipe_id) VALUES (?, ?) ON CONFLICT(url_key) DO UPDATE SET recipe_id = excluded.recipe_id",
        (key, recipe_id),
    )


def is_fresh(row: sqlite3.Row, ttl_days: int) -> bool:
    fetched = db.parse_time(row["fetched_at"])
    return fetched is not None and time.time() - fetched.timestamp() < ttl_days * 86400


def load(conn: sqlite3.Connection, recipe_id: int) -> RecipeData | None:
    """Rebuild a RecipeData from storage (what hosts are given)."""
    row = conn.execute("SELECT * FROM recipe WHERE id = ?", (recipe_id,)).fetchone()
    if row is None:
        return None
    return RecipeData(
        url=row["url"], title=row["title"], description=row["description"], author=row["author"],
        image_url=row["image_url"], prep_minutes=row["prep_minutes"], cook_minutes=row["cook_minutes"],
        total_minutes=row["total_minutes"], time_text=db.jload(row["time_text"], {}), yield_text=row["yield_text"], servings=row["servings"],
        cuisine=db.jload(row["cuisine"], []), category=db.jload(row["category"], []), diet=db.jload(row["diet"], []),
        keywords=db.jload(row["keywords"], []), nutrition=db.jload(row["nutrition"]), rating=row["rating"],
        rating_count=row["rating_count"], ingredients=db.jload(row["ingredients"], []),
        ingredient_groups=[IngredientGroup(**g) for g in groups] if (groups := db.jload(row["ingredient_groups"])) is not None else None,
        instructions=[Instruction(**i) for i in db.jload(row["instructions"], [])],
        equipment=equipment_for(conn, recipe_id), extras=db.jload(row["extras"], {}),
        published_at=row["published_at"], paywalled=bool(row["paywalled"]), source=row["source"],
        jsonld=db.jload(row["jsonld"]),
    )


def rederive_equipment(conn: sqlite3.Connection) -> int:
    """Re-run equipment detection over every stored recipe, from stored data
    only (no requests). Returns the number of recipes processed."""
    site_names = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM indexer")}
    rows = conn.execute("SELECT id, indexer_id, url, title, instructions FROM recipe").fetchall()
    with db.tx(conn):
        for row in rows:
            listed = [r["name"] for r in conn.execute(
                "SELECT name FROM recipe_equipment WHERE recipe_id = ? AND source = 'listed' ORDER BY rowid", (row["id"],))]
            steps = [i.get("text", "") for i in db.jload(row["instructions"], [])]
            site = site_names.get(row["indexer_id"]) or url_key(row["url"]).split("/")[2]
            hits = eq.combine(listed, row["title"], steps, site)
            conn.execute("DELETE FROM recipe_equipment WHERE recipe_id = ?", (row["id"],))
            conn.executemany(
                "INSERT OR IGNORE INTO recipe_equipment(recipe_id, name, equipment_id, source, optional, alt_group, evidence) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                [(row["id"], h.name, h.equipment_id, h.source, int(h.optional), h.alt_group, h.evidence) for h in hits],
            )
    return len(rows)


def equipment_for(conn: sqlite3.Connection, recipe_id: int) -> list[EquipmentHit]:
    rows = conn.execute(
        "SELECT * FROM recipe_equipment WHERE recipe_id = ? ORDER BY source DESC, name", (recipe_id,)
    ).fetchall()
    return [
        EquipmentHit(name=r["name"], equipment_id=r["equipment_id"], source=r["source"], optional=bool(r["optional"]),
                     alt_group=r["alt_group"], evidence=r["evidence"])
        for r in rows
    ]


# ---------------------------------------------------------------- kitchen

def kitchen(conn: sqlite3.Connection) -> set[str]:
    return {r[0] for r in conn.execute("SELECT equipment_id FROM kitchen")}


def set_kitchen(conn: sqlite3.Connection, ids: list[str]) -> set[str]:
    valid = [i for i in dict.fromkeys(ids) if i in eq.BY_ID]
    with db.tx(conn):
        conn.execute("DELETE FROM kitchen")
        conn.executemany("INSERT INTO kitchen(equipment_id) VALUES (?)", [(i,) for i in valid])
    return set(valid)


# ---------------------------------------------------------------- searching

# recipe_fts columns: title, description, author, ingredients, keywords, cuisine, category, instructions
_BM25_WEIGHTS = "10.0, 2.0, 1.0, 1.5, 3.0, 2.0, 2.0, 0.5"


class RecipeFilters(BaseModel):
    query: str = ""
    indexer_ids: list[int] = Field(default_factory=list)
    max_total: int | None = Field(None, ge=1)
    max_prep: int | None = Field(None, ge=1)
    max_cook: int | None = Field(None, ge=0)
    # A recipe whose site did not list a time is hidden by a time filter
    # unless this is set.
    include_unknown_time: bool = False
    equipment: list[str] = Field(default_factory=list)          # must use all of these
    exclude_equipment: list[str] = Field(default_factory=list)  # must not require any of these
    kitchen: Literal["off", "flag", "hide"] = "off"
    cuisine: list[str] = Field(default_factory=list)            # any of
    category: list[str] = Field(default_factory=list)           # any of
    diet: list[str] = Field(default_factory=list)               # all of
    min_rating: float | None = Field(None, ge=0, le=5)
    min_reviews: int | None = Field(None, ge=0)
    min_servings: int | None = Field(None, ge=1)
    max_servings: int | None = Field(None, ge=1)
    hide_paywalled: bool = False
    hide_sent: bool = False
    sort: Literal["relevance", "rating", "total_time", "newest", "title"] = "relevance"
    page: int = Field(1, ge=1)
    page_size: int = Field(24, ge=1, le=200)


def _json_any(column: str, values: list[str], params: list[Any]) -> str:
    marks = ", ".join("?" for _ in values)
    params.extend(v.lower() for v in values)
    return f"EXISTS (SELECT 1 FROM json_each(r.{column}) WHERE lower(value) IN ({marks}))"


def query(conn: sqlite3.Connection, f: RecipeFilters, *, only_ids: set[int] | None = None) -> tuple[list[sqlite3.Row], int]:
    where: list[str] = []
    params: list[Any] = []
    joins = ""
    order = {
        "rating": "r.rating IS NULL, r.rating DESC, r.rating_count DESC",
        "total_time": "r.total_minutes IS NULL, r.total_minutes ASC",
        "newest": "r.published_at IS NULL, r.published_at DESC",
        "title": "r.title COLLATE NOCASE",
        "relevance": "r.fetched_at DESC",
    }[f.sort]

    text = fts_query(f.query) if f.query else None
    if text:
        # Weighted BM25: a word in the title counts far more than the same
        # word in a description or ingredient list. WordPress and catalogue
        # searches match body text, so without this a short-rib recipe that
        # mentions chicken thighs once ranks with the chicken thigh recipes.
        # (The join's parameter comes first because the join precedes WHERE.)
        joins = (
            "LEFT JOIN (SELECT rowid, bm25(recipe_fts, " + _BM25_WEIGHTS + ") AS score "
            "FROM recipe_fts WHERE recipe_fts MATCH ?) fts ON fts.rowid = r.id"
        )
        params.append(text)
        if f.sort == "relevance":
            order = "fts.score IS NULL, fts.score, r.fetched_at DESC"
    if text and only_ids is None:
        where.append("fts.score IS NOT NULL")
    elif text and only_ids is not None:
        # A live search: every stored recipe whose OWN text matches, which
        # includes what the site returned. A site result that does not match
        # is left out: WordPress search matches the whole page (comments,
        # related-post blurbs), so "cookie dough" returned meatballs whose
        # only "dough" was in "sourdough". hidden_site_results() counts them.
        where.append("fts.score IS NOT NULL")
    elif only_ids is not None:
        where.append(f"r.id IN ({','.join('?' * len(only_ids)) or 'NULL'})")
        params.extend(only_ids)

    if f.indexer_ids:
        where.append(f"r.indexer_id IN ({','.join('?' * len(f.indexer_ids))})")
        params.extend(f.indexer_ids)

    for column, limit in (("total_minutes", f.max_total), ("prep_minutes", f.max_prep), ("cook_minutes", f.max_cook)):
        if limit is not None:
            clause = f"r.{column} <= ?"
            where.append(f"({clause} OR r.{column} IS NULL)" if f.include_unknown_time else clause)
            params.append(limit)

    for eid in f.equipment:
        where.append("EXISTS (SELECT 1 FROM recipe_equipment e WHERE e.recipe_id = r.id AND e.equipment_id = ?)")
        params.append(eid)
    for eid in f.exclude_equipment:
        where.append(
            "NOT EXISTS (SELECT 1 FROM recipe_equipment e WHERE e.recipe_id = r.id AND e.equipment_id = ? "
            "AND e.optional = 0 AND e.alt_group IS NULL)"
        )
        params.append(eid)
    if f.kitchen == "hide":
        where.append(
            "NOT EXISTS (SELECT 1 FROM recipe_equipment e WHERE e.recipe_id = r.id AND e.equipment_id IS NOT NULL "
            "AND e.optional = 0 AND e.equipment_id NOT IN (SELECT equipment_id FROM kitchen) "
            "AND (e.alt_group IS NULL OR NOT EXISTS (SELECT 1 FROM recipe_equipment e2 WHERE e2.recipe_id = r.id "
            "AND e2.alt_group = e.alt_group AND e2.equipment_id IN (SELECT equipment_id FROM kitchen))))"
        )

    if f.cuisine:
        where.append(_json_any("cuisine", f.cuisine, params))
    if f.category:
        where.append(_json_any("category", f.category, params))
    for diet in f.diet:
        where.append("EXISTS (SELECT 1 FROM json_each(r.diet) WHERE lower(value) = ?)")
        params.append(diet.lower())
    if f.min_rating is not None:
        where.append("r.rating >= ?")
        params.append(f.min_rating)
    if f.min_reviews is not None:
        where.append("r.rating_count >= ?")
        params.append(f.min_reviews)
    if f.min_servings is not None:
        where.append("r.servings >= ?")
        params.append(f.min_servings)
    if f.max_servings is not None:
        where.append("r.servings <= ?")
        params.append(f.max_servings)
    if f.hide_paywalled:
        where.append("r.paywalled = 0")
    if f.hide_sent:
        where.append("NOT EXISTS (SELECT 1 FROM import i WHERE i.recipe_id = r.id AND i.status IN ('sent', 'linked'))")

    clause = ("WHERE " + " AND ".join(where)) if where else ""
    total = conn.execute(f"SELECT COUNT(*) FROM recipe r {joins} {clause}", params).fetchone()[0]
    rows = conn.execute(
        f"SELECT r.* FROM recipe r {joins} {clause} ORDER BY {order}, r.id DESC LIMIT ? OFFSET ?",
        [*params, f.page_size, (f.page - 1) * f.page_size],
    ).fetchall()
    return rows, total


def hidden_site_results(conn: sqlite3.Connection, query: str, ids: set[int]) -> dict[str, int]:
    """Per site, how many recipes a site returned for ``query`` that do not
    mention it themselves (and so are not shown)."""
    text = fts_query(query) if query else None
    if not text or not ids:
        return {}
    rows = conn.execute(
        f"SELECT i.name, COUNT(*) FROM recipe r JOIN indexer i ON i.id = r.indexer_id "
        f"WHERE r.id IN ({','.join('?' * len(ids))}) "
        f"AND r.id NOT IN (SELECT rowid FROM recipe_fts WHERE recipe_fts MATCH ?) GROUP BY i.name",
        [*ids, text],
    ).fetchall()
    return {name: n for name, n in rows}


def facets(conn: sqlite3.Connection, indexer_ids: list[int] | None = None) -> dict[str, list[dict[str, Any]]]:
    """Values present in the catalogue for the list filters."""
    scope = ""
    params: list[Any] = []
    if indexer_ids:
        scope = f"WHERE r.indexer_id IN ({','.join('?' * len(indexer_ids))})"
        params = list(indexer_ids)
    out = {}
    for column in ("cuisine", "category", "diet"):
        rows = conn.execute(
            f"SELECT value, COUNT(*) n FROM recipe r, json_each(r.{column}) {scope} GROUP BY lower(value) ORDER BY n DESC LIMIT 60",
            params,
        ).fetchall()
        out[column] = [{"value": r["value"], "count": r["n"]} for r in rows]
    return out
