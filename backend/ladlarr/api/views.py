"""Database rows -> API JSON (camelCase, *arr style)."""
from __future__ import annotations

import sqlite3
from typing import Any

from starlette.datastructures import QueryParams

from .. import db
from ..core import Core
from ..extract import equipment as eq
from ..hosts import HOSTS
from ..models import KNOWN_FIELDS
from ..services import catalog, components
from ..services.catalog import RecipeFilters
from ..services.components import ComponentFilters

MASK = "********"

_FILTER_KEYS = {
    "query": "query", "indexerIds": "indexer_ids", "maxTotal": "max_total", "maxPrep": "max_prep",
    "maxCook": "max_cook", "includeUnknownTime": "include_unknown_time", "equipment": "equipment",
    "excludeEquipment": "exclude_equipment", "kitchen": "kitchen", "cuisine": "cuisine", "category": "category",
    "diet": "diet", "minRating": "min_rating", "minReviews": "min_reviews", "minServings": "min_servings",
    "maxServings": "max_servings", "hidePaywalled": "hide_paywalled", "hideSent": "hide_sent", "sort": "sort",
    "page": "page", "pageSize": "page_size",
}
_LIST_FIELDS = {"indexer_ids", "equipment", "exclude_equipment", "cuisine", "category", "diet"}


def filters_from_query(params: QueryParams) -> RecipeFilters:
    """Query string -> filters. Lists may repeat (?diet=a&diet=b) or be
    comma separated (?diet=a,b)."""
    data: dict[str, Any] = {}
    for key, field in _FILTER_KEYS.items():
        if field in _LIST_FIELDS:
            values = [v.strip() for raw in params.getlist(key) for v in raw.split(",") if v.strip()]
            if values:
                data[field] = values
        elif key in params and params[key] != "":
            value = params[key]
            data[field] = value.lower() in ("1", "true", "yes") if field.startswith(("include_", "hide_")) else value
    return RecipeFilters.model_validate(data)


def indexer_fields(core: Core) -> dict[int, tuple[list[str], list[str], str]]:
    out = {}
    for row in core.indexer_rows():
        d = core.definitions.get(row["definition"])
        out[row["id"]] = (d.fields, d.partial_fields, d.name) if d else ([], [], row["name"])
    return out


def recipe(core: Core, row: sqlite3.Row, *, owned: set[str], fields: dict[int, tuple[list[str], list[str], str]],
           full: bool = False) -> dict[str, Any]:
    conn = core.conn
    hits = catalog.equipment_for(conn, row["id"])
    missing = eq.missing(hits, owned)
    imports = conn.execute(
        "SELECT i.*, h.name AS host_name FROM import i JOIN host h ON h.id = i.host_id WHERE i.recipe_id = ?", (row["id"],)
    ).fetchall()
    supported, partial, site = fields.get(row["indexer_id"], ([], [], core.site_name(row["indexer_id"], row["url"])))
    out: dict[str, Any] = {
        "id": row["id"],
        "url": row["url"],
        "title": row["title"],
        "description": row["description"],
        "author": row["author"],
        "imageUrl": row["image_url"],
        "site": {"indexerId": row["indexer_id"], "name": site},
        "prepMinutes": row["prep_minutes"],
        "cookMinutes": row["cook_minutes"],
        "totalMinutes": row["total_minutes"],
        "timeText": db.jload(row["time_text"], {}),
        "yieldText": row["yield_text"],
        "servings": row["servings"],
        "cuisine": db.jload(row["cuisine"], []),
        "category": db.jload(row["category"], []),
        "diet": db.jload(row["diet"], []),
        "rating": row["rating"],
        "ratingCount": row["rating_count"],
        "extras": db.jload(row["extras"], {}),
        "publishedAt": row["published_at"],
        "paywalled": bool(row["paywalled"]),
        "source": row["source"],
        "fetchedAt": row["fetched_at"],
        "equipment": [
            {"name": h.name, "equipmentId": h.equipment_id, "source": h.source, "optional": h.optional,
             "altGroup": h.alt_group, "evidence": h.evidence, "owned": h.equipment_id in owned if h.equipment_id else None}
            for h in hits
        ],
        "missingEquipment": [h.name for h in missing],
        "imports": [{"hostId": i["host_id"], "hostName": i["host_name"], "status": i["status"],
                     "remoteUrl": i["remote_url"], "error": i["error"], "updatedAt": i["updated_at"]} for i in imports],
        "siteFields": {"supported": supported, "partial": partial},
    }
    if full:
        out.update({
            "keywords": db.jload(row["keywords"], []),
            "nutrition": db.jload(row["nutrition"]),
            "ingredients": db.jload(row["ingredients"], []),
            "instructions": db.jload(row["instructions"], []),
        })
    return out


def indexer(core: Core, row: sqlite3.Row) -> dict[str, Any]:
    d = core.definitions.get(row["definition"])
    count = core.conn.execute("SELECT COUNT(*) FROM catalog_url WHERE indexer_id = ?", (row["id"],)).fetchone()[0]
    recipes = core.conn.execute("SELECT COUNT(*) FROM recipe WHERE indexer_id = ?", (row["id"],)).fetchone()[0]
    base = {
        "id": row["id"], "definition": row["definition"], "name": row["name"], "enabled": bool(row["enabled"]),
        "rateLimitSeconds": row["rate_limit_seconds"], "lastSyncAt": row["last_sync_at"], "lastError": row["last_error"],
        "catalogLinks": count, "recipesStored": recipes, "available": d is not None,
    }
    if d is None:
        return base
    return {
        **base,
        "description": d.description, "baseUrl": d.base_url, "language": d.language,
        "defaultRateLimitSeconds": d.rate_limit_seconds,
        "effectiveRateLimitSeconds": max(d.rate_limit_seconds, row["rate_limit_seconds"] or 0),
        "searchStrategy": d.search.strategy, "catalog": d.catalog is not None,
        "fields": [{"key": k, "label": d.field_label(k), "coverage": "most"} for k in d.fields]
        + [{"key": k, "label": d.field_label(k), "coverage": "some"} for k in d.partial_fields],
        "notes": d.notes.strip(),
    }


def host(row: sqlite3.Row) -> dict[str, Any]:
    cls = HOSTS.get(row["kind"])
    settings = db.jload(row["settings"], {})
    if cls:
        for f in cls.settings_schema:
            if f.type == "password" and settings.get(f.name):
                settings[f.name] = MASK
    return {"id": row["id"], "kind": row["kind"], "kindName": cls.display_name if cls else row["kind"],
            "name": row["name"], "enabled": bool(row["enabled"]), "settings": settings, "addedAt": row["added_at"]}


def known_fields() -> list[dict[str, str]]:
    return [{"key": k, "label": v} for k, v in KNOWN_FIELDS.items()]


_COMPONENT_KEYS = {
    "query": "query", "indexerIds": "indexer_ids", "maxMinutes": "max_minutes",
    "includeUnknownTime": "include_unknown_time", "kind": "kind", "equipment": "equipment",
    "excludeEquipment": "exclude_equipment", "kitchen": "kitchen", "sort": "sort", "page": "page", "pageSize": "page_size",
}


def component_filters(params: QueryParams) -> ComponentFilters:
    data: dict[str, Any] = {}
    for key, field in _COMPONENT_KEYS.items():
        if field in _LIST_FIELDS:
            values = [v.strip() for raw in params.getlist(key) for v in raw.split(",") if v.strip()]
            if values:
                data[field] = values
        elif key in params and params[key] != "":
            value = params[key]
            data[field] = value.lower() in ("1", "true", "yes") if field.startswith("include_") else value
    return ComponentFilters.model_validate(data)


def component(core: Core, row: sqlite3.Row, *, owned: set[str], full: bool = False) -> dict[str, Any]:
    conn = core.conn
    hits = components.equipment_for(conn, row["id"])
    missing = eq.missing(hits, owned)
    if row["kind"] == "recipe":  # a whole recipe is sent as the recipe itself
        sent = conn.execute(
            "SELECT i.*, h.name AS host_name FROM import i JOIN host h ON h.id = i.host_id WHERE i.recipe_id = ?",
            (row["recipe_id"],)).fetchall()
    else:
        sent = conn.execute(
            "SELECT i.*, h.name AS host_name FROM component_import i JOIN host h ON h.id = i.host_id "
            "WHERE i.recipe_id = ? AND i.component_key = ?", (row["recipe_id"], row["key"])).fetchall()
    ingredients = db.jload(row["ingredients"], [])
    out: dict[str, Any] = {
        "id": row["id"],
        "key": row["key"],
        "name": row["name"],
        "kind": row["kind"],
        "headings": db.jload(row["headings"], []),
        "recipe": {"id": row["recipe_id"], "title": row["recipe_title"], "url": row["recipe_url"],
                   "imageUrl": row["recipe_image"],
                   "site": {"indexerId": row["recipe_indexer_id"], "name": core.site_name(row["recipe_indexer_id"], row["recipe_url"])}},
        "estMinutes": row["est_minutes"],
        "timeSource": row["time_source"],
        "times": db.jload(row["times"], []),
        "ingredientsSource": row["ingredients_source"],
        "ingredientCount": len(ingredients),
        "stepCount": len(db.jload(row["steps"], [])),
        "equipment": [
            {"name": h.name, "equipmentId": h.equipment_id, "source": h.source, "optional": h.optional,
             "altGroup": h.alt_group, "evidence": h.evidence, "owned": h.equipment_id in owned if h.equipment_id else None}
            for h in hits
        ],
        "missingEquipment": [h.name for h in missing],
        "imports": [{"hostId": i["host_id"], "hostName": i["host_name"], "status": i["status"],
                     "remoteUrl": i["remote_url"], "error": i["error"], "updatedAt": i["updated_at"]} for i in sent],
    }
    if full:
        out.update({"ingredients": ingredients, "steps": db.jload(row["steps"], [])})
    return out
