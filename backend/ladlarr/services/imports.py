"""Sending a recipe to a host, exactly once."""
from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING, Any

from .. import db
from ..extract.components import describe_times
from ..extract.durations import human
from ..hosts import HostError, PushOptions
from ..models import Component, Instruction, RecipeData
from . import catalog, components, history

if TYPE_CHECKING:
    from ..core import Core


class SendError(Exception):
    pass


def import_row(conn: sqlite3.Connection, recipe_id: int, host_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM import WHERE recipe_id = ? AND host_id = ?", (recipe_id, host_id)).fetchone()


def as_dict(row: sqlite3.Row, host_name: str | None = None) -> dict[str, Any]:
    return {"id": row["id"], "recipeId": row["recipe_id"], "hostId": row["host_id"], "hostName": host_name,
            "status": row["status"], "remoteId": row["remote_id"], "remoteUrl": row["remote_url"], "error": row["error"],
            "createdAt": row["created_at"], "updatedAt": row["updated_at"]}


def _save(conn: sqlite3.Connection, recipe_id: int, host_id: int, status: str, remote_id: str | None,
          remote_url: str | None, error: str | None) -> sqlite3.Row:
    conn.execute(
        "INSERT INTO import(recipe_id, host_id, status, remote_id, remote_url, error, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(recipe_id, host_id) DO UPDATE SET status = excluded.status, "
        "remote_id = excluded.remote_id, remote_url = excluded.remote_url, error = excluded.error, updated_at = excluded.updated_at",
        (recipe_id, host_id, status, remote_id, remote_url, error, db.now(), db.now()),
    )
    return import_row(conn, recipe_id, host_id)


async def send(core: "Core", recipe_id: int, host_id: int) -> tuple[dict[str, Any], bool]:
    """Send a recipe. Returns (import record, created_now). A recipe that
    was already sent to this host is never sent again; one the host already
    has (same source URL) is linked rather than duplicated."""
    conn = core.conn
    found = core.host(host_id)
    if found is None:
        raise SendError("No such host")
    host_row, host = found
    if not host_row["enabled"]:
        raise SendError(f"{host_row['name']} is disabled")
    async with core.send_lock(recipe_id, host_id):
        existing = import_row(conn, recipe_id, host_id)
        if existing is not None and existing["status"] in ("sent", "linked"):
            return as_dict(existing, host_row["name"]), False
        recipe = catalog.load(conn, recipe_id)
        if recipe is None:
            raise SendError("No such recipe")
        row = conn.execute("SELECT indexer_id FROM recipe WHERE id = ?", (recipe_id,)).fetchone()
        site = core.site_name(row["indexer_id"], recipe.url)
        try:
            ref = await host.find_by_source_url(recipe.url)
            if ref is not None:
                saved = _save(conn, recipe_id, host_id, "linked", ref.remote_id, ref.url, None)
                history.record(conn, "recipeLinked", f'"{recipe.title}" was already in {host_row["name"]}; linked it',
                               recipe_id=recipe_id, host_id=host_id, data={"remoteUrl": ref.url})
                return as_dict(saved, host_row["name"]), False
            ref = await host.push(recipe, PushOptions(site_name=site, load_image=core.load_image))
        except HostError as exc:
            _save(conn, recipe_id, host_id, "failed", None, None, str(exc))
            history.record(conn, "sendFailed", f'"{recipe.title}" → {host_row["name"]}: {exc}', level="error",
                           recipe_id=recipe_id, host_id=host_id)
            raise SendError(str(exc)) from exc
        saved = _save(conn, recipe_id, host_id, "sent", ref.remote_id, ref.url, None)
        history.record(conn, "recipeSent", f'"{recipe.title}" sent to {host_row["name"]}', recipe_id=recipe_id,
                       host_id=host_id, data={"remoteUrl": ref.url, "notes": ref.notes})
        return as_dict(saved, host_row["name"]), True


# ---------------------------------------------------------------- components

def component_import_row(conn: sqlite3.Connection, recipe_id: int, key: str, host_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM component_import WHERE recipe_id = ? AND component_key = ? AND host_id = ?",
                        (recipe_id, key, host_id)).fetchone()


def _save_component(conn: sqlite3.Connection, recipe_id: int, key: str, host_id: int, status: str,
                    remote_id: str | None, remote_url: str | None, error: str | None) -> sqlite3.Row:
    conn.execute(
        "INSERT INTO component_import(recipe_id, component_key, host_id, status, remote_id, remote_url, error, created_at, "
        "updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(recipe_id, component_key, host_id) DO UPDATE SET "
        "status = excluded.status, remote_id = excluded.remote_id, remote_url = excluded.remote_url, "
        "error = excluded.error, updated_at = excluded.updated_at",
        (recipe_id, key, host_id, status, remote_id, remote_url, error, db.now(), db.now()),
    )
    return component_import_row(conn, recipe_id, key, host_id)


def component_as_dict(row: sqlite3.Row, component_id: int, host_name: str | None = None) -> dict[str, Any]:
    return {"id": row["id"], "componentId": component_id, "recipeId": row["recipe_id"], "hostId": row["host_id"],
            "hostName": host_name, "status": row["status"], "remoteId": row["remote_id"], "remoteUrl": row["remote_url"],
            "error": row["error"], "createdAt": row["created_at"], "updatedAt": row["updated_at"]}


def component_recipe(recipe: RecipeData, part: Component, site: str) -> tuple[RecipeData, PushOptions]:
    """A component as a recipe of its own: "Ragù (from Lasagna Bolognese)".
    Its source link is the parent recipe's with a #fragment, so the host
    keeps it apart from the full recipe (and from the recipe's other parts)
    while the link still opens the original page."""
    notes = [f'Part of "{recipe.title}" on {site}: {recipe.url}']
    if part.ingredients_source == "detected":
        notes.append("Ingredients were matched from the steps by Ladlarr, not grouped by the site. "
                     "Check quantities against the full recipe: a line the recipe divides is listed whole.")
    elif part.ingredients_source == "none":
        notes.append("Ladlarr could not tell which of the recipe's ingredients this part uses; see the full recipe.")
    if part.times:
        line = "Times in the steps: " + describe_times(part.times)
        if part.est_minutes:
            line += f" (about {human(part.est_minutes)} in all, estimated by Ladlarr)"
        notes.append(line + ".")
    data = RecipeData(
        url=f"{recipe.url}#{part.key}", title=f"{part.name} (from {recipe.title})",
        description=f"The {part.name[:1].lower() + part.name[1:]} from {recipe.title} ({site}).",
        author=recipe.author, image_url=recipe.image_url, ingredients=part.ingredients,
        instructions=[Instruction(text=s) for s in part.steps], equipment=part.equipment, source=recipe.source,
    )
    return data, PushOptions(site_name=site, tags=["Component"], note_lines=notes)


async def send_component(core: "Core", component_id: int, host_id: int) -> tuple[dict[str, Any], bool]:
    """Send one component as its own recipe, exactly once per host."""
    conn = core.conn
    row = components.get(conn, component_id)
    if row is None:
        raise SendError("No such component")
    found = core.host(host_id)
    if found is None:
        raise SendError("No such host")
    host_row, host = found
    if not host_row["enabled"]:
        raise SendError(f"{host_row['name']} is disabled")
    recipe_id, key = row["recipe_id"], row["key"]
    async with core.lock(("component", recipe_id, key, host_id)):
        existing = component_import_row(conn, recipe_id, key, host_id)
        if existing is not None and existing["status"] in ("sent", "linked"):
            return component_as_dict(existing, component_id, host_row["name"]), False
        recipe = catalog.load(conn, recipe_id)
        if recipe is None:
            raise SendError("No such recipe")
        site = core.site_name(row["recipe_indexer_id"], recipe.url)
        data, options = component_recipe(recipe, components.to_model(conn, row), site)
        options.load_image = core.load_image
        label = data.title
        try:
            ref = await host.find_by_source_url(data.url)
            if ref is not None:
                saved = _save_component(conn, recipe_id, key, host_id, "linked", ref.remote_id, ref.url, None)
                history.record(conn, "componentLinked", f'"{label}" was already in {host_row["name"]}; linked it',
                               recipe_id=recipe_id, host_id=host_id, data={"remoteUrl": ref.url, "component": key})
                return component_as_dict(saved, component_id, host_row["name"]), False
            ref = await host.push(data, options)
        except HostError as exc:
            _save_component(conn, recipe_id, key, host_id, "failed", None, None, str(exc))
            history.record(conn, "componentSendFailed", f'"{label}" → {host_row["name"]}: {exc}', level="error",
                           recipe_id=recipe_id, host_id=host_id, data={"component": key})
            raise SendError(str(exc)) from exc
        saved = _save_component(conn, recipe_id, key, host_id, "sent", ref.remote_id, ref.url, None)
        history.record(conn, "componentSent", f'"{label}" sent to {host_row["name"]}', recipe_id=recipe_id,
                       host_id=host_id, data={"remoteUrl": ref.url, "component": key, "notes": ref.notes})
        return component_as_dict(saved, component_id, host_row["name"]), True
