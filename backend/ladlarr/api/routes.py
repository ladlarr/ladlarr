"""REST API, v1. Every route except /ping and /api/v1/auth/* needs auth."""
from __future__ import annotations

import os
import secrets
import time
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from .. import __version__, auth, db
from ..extract import equipment as eq
from ..fetch import Blocked, FetchError
from ..hosts import HOSTS, HostError
from ..services import catalog, components, history, imports
from . import views
from .deps import Authed, CoreDep, session_user

STARTED = time.time()
public = APIRouter()
api = APIRouter(prefix="/api/v1", dependencies=[Authed])
throttle = auth.LoginThrottle()


class Body(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")


# ------------------------------------------------------------------ public

@public.get("/ping")
async def ping() -> dict[str, str]:
    return {"status": "OK"}


class Credentials(Body):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)
    remember: bool = True


@public.get("/api/v1/auth/status")
async def auth_status(request: Request, core: CoreDep) -> dict[str, Any]:
    has_user = core.conn.execute("SELECT 1 FROM user LIMIT 1").fetchone() is not None
    user_id = session_user(request, core)
    name = None
    if user_id is not None:
        name = core.conn.execute("SELECT username FROM user WHERE id = ?", (user_id,)).fetchone()["username"]
    external = core.settings.auth_method == "external"
    return {"method": core.settings.auth_method, "setupRequired": not external and not has_user,
            "authenticated": external or user_id is not None, "username": name}


def _set_session(response: Response, core: CoreDep, user_id: int, remember: bool, request: Request) -> None:
    token = auth.make_session(db.get_config(core.conn, "session_secret"), user_id)
    response.set_cookie(auth.SESSION_COOKIE, token, max_age=auth.SESSION_DAYS * 86400 if remember else None,
                        httponly=True, samesite="strict", secure=request.url.scheme == "https", path="/")


@public.post("/api/v1/auth/setup")
async def auth_setup(body: Credentials, request: Request, response: Response, core: CoreDep) -> dict[str, Any]:
    if core.settings.auth_method != "forms":
        raise HTTPException(400, "Login is handled by your reverse proxy (LADLARR__AUTH__METHOD=external)")
    if len(body.password) < 8:
        raise HTTPException(400, "Use a password of at least 8 characters")
    with db.tx(core.conn):
        if core.conn.execute("SELECT 1 FROM user LIMIT 1").fetchone():
            raise HTTPException(409, "An account already exists")
        user_id = core.conn.execute(
            "INSERT INTO user(username, password_hash, created_at) VALUES (?, ?, ?) RETURNING id",
            (body.username.strip(), auth.hash_password(body.password), db.now()),
        ).fetchone()[0]
    _set_session(response, core, user_id, True, request)
    return {"username": body.username.strip()}


@public.post("/api/v1/auth/login")
async def auth_login(body: Credentials, request: Request, response: Response, core: CoreDep) -> dict[str, Any]:
    ip = request.client.host if request.client else "?"
    wait = throttle.retry_after(ip)
    if wait > 0:
        raise HTTPException(429, f"Too many failed attempts; try again in {int(wait) + 1} seconds")
    row = core.conn.execute("SELECT * FROM user WHERE username = ?", (body.username.strip(),)).fetchone()
    if row is None or not auth.verify_password(body.password, row["password_hash"]):
        throttle.fail(ip)
        raise HTTPException(401, "Wrong username or password")
    throttle.succeed(ip)
    _set_session(response, core, row["id"], body.remember, request)
    return {"username": row["username"]}


@public.post("/api/v1/auth/logout")
async def auth_logout(response: Response) -> dict[str, bool]:
    response.delete_cookie(auth.SESSION_COOKIE, path="/")
    return {"ok": True}


# ------------------------------------------------------------------ system

@api.get("/system/status")
async def system_status(core: CoreDep) -> dict[str, Any]:
    return {
        "appName": "Ladlarr", "version": __version__, "startTime": STARTED, "authenticationMethod": core.settings.auth_method,
        "userAgent": core.settings.user_agent, "databaseVersion": core.conn.execute("PRAGMA user_version").fetchone()[0],
        "isDocker": os.path.exists("/.dockerenv"), "recipeTtlDays": core.settings.recipe_ttl_days,
    }


@api.get("/health")
async def health(core: CoreDep) -> list[dict[str, str]]:
    out = []
    if not core.conn.execute("SELECT 1 FROM host WHERE enabled = 1").fetchone():
        out.append({"source": "Hosts", "type": "warning", "message": "No recipe host is set up, so recipes cannot be sent anywhere yet."})
    for row in core.indexer_rows():
        if row["definition"] not in core.definitions:
            out.append({"source": row["name"], "type": "error", "message": f"Indexer definition {row['definition']!r} is missing."})
        elif row["enabled"] and row["last_error"]:
            out.append({"source": row["name"], "type": "warning", "message": row["last_error"]})
    if not any(r["enabled"] for r in core.indexer_rows()):
        out.append({"source": "Indexers", "type": "warning", "message": "No indexer is enabled."})
    return out


@api.get("/config/host")
async def config_host(core: CoreDep) -> dict[str, Any]:
    return {"apiKey": core.api_key, "apiKeyFromEnvironment": core.settings.api_key is not None,
            "authenticationMethod": core.settings.auth_method, "userAgent": core.settings.user_agent}


@api.post("/config/host/apikey/regenerate")
async def regenerate_api_key(core: CoreDep) -> dict[str, str]:
    if core.settings.api_key:
        raise HTTPException(400, "The API key is set by LADLARR__AUTH__APIKEY; change it there")
    key = secrets.token_hex(16)
    db.set_config(core.conn, "api_key", key)
    history.record(core.conn, "apiKeyRegenerated", "API key regenerated", level="warning")
    return {"apiKey": key}


@api.get("/field")
async def fields() -> list[dict[str, str]]:
    return views.known_fields()


# ------------------------------------------------------------------ search

class SearchRequest(Body):
    query: str = Field("", max_length=200)
    indexer_ids: list[int] = Field(default_factory=list)
    page: int = Field(1, ge=1, le=50)


@api.post("/search", status_code=201)
async def start_search(body: SearchRequest, core: CoreDep) -> dict[str, Any]:
    if not core.indexers(body.indexer_ids or None):
        raise HTTPException(400, "No enabled indexer matches")
    return core.jobs.start(body.query, body.indexer_ids, body.page).as_dict()


@api.get("/search/{job_id}")
async def search_results(job_id: str, request: Request, core: CoreDep) -> dict[str, Any]:
    job = core.jobs.get(job_id)
    if job is None:
        raise HTTPException(404, "Search not found (searches are kept for an hour)")
    filters = views.filters_from_query(request.query_params)
    filters.query = job.query
    if not filters.indexer_ids:
        filters.indexer_ids = job.indexer_ids
    rows, total = catalog.query(core.conn, filters, only_ids=job.recipe_ids)
    owned, fields = catalog.kitchen(core.conn), views.indexer_fields(core)
    hidden = catalog.hidden_site_results(core.conn, job.query, job.recipe_ids)
    return {**job.as_dict(), "page": filters.page, "pageSize": filters.page_size, "totalRecords": total,
            "hiddenSiteResults": [{"site": k, "count": v} for k, v in sorted(hidden.items())],
            "records": [views.recipe(core, r, owned=owned, fields=fields) for r in rows]}


# ------------------------------------------------------------------ recipes

@api.get("/recipe")
async def list_recipes(request: Request, core: CoreDep) -> dict[str, Any]:
    filters = views.filters_from_query(request.query_params)
    rows, total = catalog.query(core.conn, filters)
    owned, fields = catalog.kitchen(core.conn), views.indexer_fields(core)
    return {"page": filters.page, "pageSize": filters.page_size, "sortKey": filters.sort, "totalRecords": total,
            "records": [views.recipe(core, r, owned=owned, fields=fields) for r in rows]}


@api.get("/recipe/facets")
async def recipe_facets(request: Request, core: CoreDep) -> dict[str, Any]:
    ids = [int(v) for raw in request.query_params.getlist("indexerIds") for v in raw.split(",") if v.strip().isdigit()]
    return catalog.facets(core.conn, ids or None)


@api.get("/recipe/{recipe_id}")
async def get_recipe(recipe_id: int, core: CoreDep) -> dict[str, Any]:
    row = core.conn.execute("SELECT * FROM recipe WHERE id = ?", (recipe_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Recipe not found")
    owned = catalog.kitchen(core.conn)
    out = views.recipe(core, row, owned=owned, fields=views.indexer_fields(core), full=True)
    parts = core.conn.execute(
        f"SELECT {components.COLUMNS} FROM component c JOIN recipe r ON r.id = c.recipe_id WHERE c.recipe_id = ? "
        "ORDER BY c.position", (recipe_id,)).fetchall()
    out["components"] = [views.component(core, p, owned=owned) for p in parts]
    out["ingredientGroups"] = db.jload(row["ingredient_groups"])
    return out


class SendRequest(Body):
    host_id: int


@api.post("/recipe/{recipe_id}/send")
async def send_recipe(recipe_id: int, body: SendRequest, response: Response, core: CoreDep) -> dict[str, Any]:
    try:
        record, created = await imports.send(core, recipe_id, body.host_id)
    except imports.SendError as exc:
        raise HTTPException(400 if "No such" not in str(exc) else 404, str(exc)) from exc
    response.status_code = 201 if created else 200
    return {**record, "created": created}


# ------------------------------------------------------------------ components

@api.get("/component")
async def list_components(request: Request, core: CoreDep) -> dict[str, Any]:
    filters = views.component_filters(request.query_params)
    rows, total = components.query(core.conn, filters)
    owned = catalog.kitchen(core.conn)
    return {"page": filters.page, "pageSize": filters.page_size, "sortKey": filters.sort, "totalRecords": total,
            "index": components.counts(core.conn),
            "records": [views.component(core, r, owned=owned) for r in rows]}


@api.get("/component/{component_id}")
async def get_component(component_id: int, core: CoreDep) -> dict[str, Any]:
    row = components.get(core.conn, component_id)
    if row is None:
        raise HTTPException(404, "Component not found")
    return views.component(core, row, owned=catalog.kitchen(core.conn), full=True)


@api.post("/component/{component_id}/send")
async def send_component(component_id: int, body: SendRequest, response: Response, core: CoreDep) -> dict[str, Any]:
    row = components.get(core.conn, component_id)
    if row is None:
        raise HTTPException(404, "Component not found")
    try:
        if row["kind"] == "recipe":  # the whole recipe is the component
            record, created = await imports.send(core, row["recipe_id"], body.host_id)
        else:
            record, created = await imports.send_component(core, component_id, body.host_id)
    except imports.SendError as exc:
        raise HTTPException(400 if "No such" not in str(exc) else 404, str(exc)) from exc
    response.status_code = 201 if created else 200
    return {**record, "created": created}


@api.get("/import")
async def list_imports(core: CoreDep, page: int = 1, pageSize: int = 50) -> dict[str, Any]:
    total = core.conn.execute("SELECT COUNT(*) FROM import").fetchone()[0]
    rows = core.conn.execute(
        "SELECT i.*, h.name AS host_name, r.title, r.url FROM import i JOIN host h ON h.id = i.host_id "
        "JOIN recipe r ON r.id = i.recipe_id ORDER BY i.updated_at DESC LIMIT ? OFFSET ?",
        (pageSize, (page - 1) * pageSize),
    ).fetchall()
    return {"page": page, "pageSize": pageSize, "totalRecords": total,
            "records": [{**imports.as_dict(r, r["host_name"]), "recipeTitle": r["title"], "recipeUrl": r["url"]} for r in rows]}


# ------------------------------------------------------------------ equipment / kitchen

@api.get("/equipment")
async def list_equipment(core: CoreDep) -> list[dict[str, Any]]:
    owned = catalog.kitchen(core.conn)
    counts = {r[0]: r[1] for r in core.conn.execute(
        "SELECT equipment_id, COUNT(DISTINCT recipe_id) FROM recipe_equipment WHERE equipment_id IS NOT NULL GROUP BY equipment_id")}
    return [{"id": i.id, "name": i.name, "kind": i.kind, "basic": i.basic, "owned": i.id in owned,
             "recipes": counts.get(i.id, 0)} for i in eq.VOCABULARY]


class KitchenRequest(Body):
    equipment_ids: list[str]


@api.put("/kitchen")
async def put_kitchen(body: KitchenRequest, core: CoreDep) -> dict[str, Any]:
    unknown = [i for i in body.equipment_ids if i not in eq.BY_ID]
    if unknown:
        raise HTTPException(400, f"Unknown equipment: {', '.join(unknown)}")
    owned = catalog.set_kitchen(core.conn, body.equipment_ids)
    history.record(core.conn, "kitchenUpdated", f"My kitchen updated ({len(owned)} items)")
    return {"equipmentIds": sorted(owned)}


# ------------------------------------------------------------------ indexers

@api.get("/indexer")
async def list_indexers(core: CoreDep) -> list[dict[str, Any]]:
    return [views.indexer(core, r) for r in core.indexer_rows()]


@api.get("/indexer/{indexer_id}")
async def get_indexer(indexer_id: int, core: CoreDep) -> dict[str, Any]:
    row = core.conn.execute("SELECT * FROM indexer WHERE id = ?", (indexer_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Indexer not found")
    return views.indexer(core, row)


class IndexerUpdate(Body):
    enabled: bool | None = None
    rate_limit_seconds: float | None = Field(None, ge=0, le=3600)


@api.put("/indexer/{indexer_id}")
async def update_indexer(indexer_id: int, body: IndexerUpdate, core: CoreDep) -> dict[str, Any]:
    row = core.conn.execute("SELECT * FROM indexer WHERE id = ?", (indexer_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Indexer not found")
    fields = body.model_dump(exclude_unset=True)
    if "enabled" in fields:
        core.conn.execute("UPDATE indexer SET enabled = ? WHERE id = ?", (int(bool(fields["enabled"])), indexer_id))
    if "rate_limit_seconds" in fields:
        value = fields["rate_limit_seconds"] or None  # 0/None = the definition's default
        core.conn.execute("UPDATE indexer SET rate_limit_seconds = ? WHERE id = ?", (value, indexer_id))
    history.record(core.conn, "indexerUpdated", f"{row['name']} settings changed", indexer_id=indexer_id, data=fields)
    return await get_indexer(indexer_id, core)


@api.post("/indexer/{indexer_id}/test")
async def test_indexer(indexer_id: int, core: CoreDep) -> dict[str, Any]:
    indexer = core.indexer(indexer_id)
    if indexer is None:
        raise HTTPException(404, "Indexer not found")
    try:
        policy = await core.fetcher.robots_for(indexer.definition.base_url)
        if policy.mode == "disallow_all":
            return {"ok": False, "message": f"robots.txt does not allow Ladlarr on this site ({policy.reason})"}
        if indexer.definition.search.strategy == "catalog" and indexer.catalog_count() == 0:
            await indexer.sync_catalog()
        found = await indexer.search("chicken", 1, 5)
    except (Blocked, FetchError) as exc:
        return {"ok": False, "message": str(exc)}
    return {"ok": bool(found), "message": f"Search works: {len(found)} recipe links for \"chicken\"" if found else
            "The search returned no recipe links", "sample": [c.url for c in found[:3]]}


@api.post("/indexer/{indexer_id}/sync")
async def sync_indexer(indexer_id: int, core: CoreDep) -> dict[str, Any]:
    indexer = core.indexer(indexer_id)
    if indexer is None:
        raise HTTPException(404, "Indexer not found")
    if indexer.definition.catalog is None:
        raise HTTPException(400, f"{indexer.name} searches the site directly and has no catalogue to sync")
    try:
        result = await indexer.sync_catalog(force=True)
    except (Blocked, FetchError) as exc:
        core.conn.execute("UPDATE indexer SET last_error = ? WHERE id = ?", (str(exc), indexer_id))
        raise HTTPException(502, str(exc)) from exc
    if not result["skipped"]:  # a sync already running did the work
        history.record(core.conn, "indexerSynced", f"{indexer.name}: catalogue refreshed ({result['total']} recipe links)",
                       indexer_id=indexer_id, data=result)
    return result


# ------------------------------------------------------------------ hosts

@api.get("/host/schema")
async def host_schema() -> list[dict[str, Any]]:
    return [{"kind": k, "name": c.display_name, "capabilities": sorted(c.capabilities),
             "fields": [f.as_dict() for f in c.settings_schema]} for k, c in HOSTS.items()]


@api.get("/host")
async def list_hosts(core: CoreDep) -> list[dict[str, Any]]:
    return [views.host(r) for r in core.conn.execute("SELECT * FROM host ORDER BY name COLLATE NOCASE")]


class HostBody(Body):
    kind: str
    name: str = Field(min_length=1, max_length=80)
    enabled: bool = True
    settings: dict[str, Any] = Field(default_factory=dict)


def _host_settings(core: CoreDep, body: HostBody, host_id: int | None) -> dict[str, Any]:
    cls = HOSTS.get(body.kind)
    if cls is None:
        raise HTTPException(400, f"Unknown host type {body.kind!r}")
    settings = dict(body.settings)
    if host_id is not None:  # keep stored secrets the UI only ever saw masked
        row = core.conn.execute("SELECT settings FROM host WHERE id = ?", (host_id,)).fetchone()
        old = db.jload(row["settings"], {}) if row else {}
        for f in cls.settings_schema:
            if f.type == "password" and settings.get(f.name) == views.MASK:
                settings[f.name] = old.get(f.name)
    try:
        return cls.validate_settings(settings)
    except HostError as exc:
        raise HTTPException(400, str(exc)) from exc


@api.post("/host", status_code=201)
async def create_host(body: HostBody, core: CoreDep) -> dict[str, Any]:
    settings = _host_settings(core, body, None)
    host_id = core.conn.execute(
        "INSERT INTO host(kind, name, enabled, settings, added_at) VALUES (?, ?, ?, ?, ?) RETURNING id",
        (body.kind, body.name.strip(), int(body.enabled), db.jdump(settings), db.now()),
    ).fetchone()[0]
    history.record(core.conn, "hostAdded", f"Host {body.name} added", host_id=host_id)
    return views.host(core.conn.execute("SELECT * FROM host WHERE id = ?", (host_id,)).fetchone())


@api.put("/host/{host_id}")
async def update_host(host_id: int, body: HostBody, core: CoreDep) -> dict[str, Any]:
    if not core.conn.execute("SELECT 1 FROM host WHERE id = ?", (host_id,)).fetchone():
        raise HTTPException(404, "Host not found")
    settings = _host_settings(core, body, host_id)
    core.conn.execute("UPDATE host SET kind = ?, name = ?, enabled = ?, settings = ? WHERE id = ?",
                      (body.kind, body.name.strip(), int(body.enabled), db.jdump(settings), host_id))
    history.record(core.conn, "hostUpdated", f"Host {body.name} updated", host_id=host_id)
    return views.host(core.conn.execute("SELECT * FROM host WHERE id = ?", (host_id,)).fetchone())


@api.delete("/host/{host_id}")
async def delete_host(host_id: int, core: CoreDep) -> dict[str, bool]:
    row = core.conn.execute("SELECT name FROM host WHERE id = ?", (host_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Host not found")
    core.conn.execute("DELETE FROM host WHERE id = ?", (host_id,))
    history.record(core.conn, "hostDeleted", f"Host {row['name']} deleted (its send history went with it)")
    return {"ok": True}


class HostTestBody(HostBody):
    id: int | None = None


@api.post("/host/test")
async def test_host(body: HostTestBody, core: CoreDep) -> dict[str, Any]:
    settings = _host_settings(core, body, body.id)
    host = HOSTS[body.kind](settings, core.host_client)
    try:
        details = await host.test()
    except HostError as exc:
        return {"ok": False, "message": str(exc)}
    return {"ok": True, "message": f"Connected to {HOSTS[body.kind].display_name} {details.get('version') or ''} "
                                   f"as {details.get('user')}".strip(), "details": details}


# ------------------------------------------------------------------ history

@api.get("/history")
async def get_history(core: CoreDep, page: int = 1, pageSize: int = 50, eventType: str | None = None,
                      level: str | None = None) -> dict[str, Any]:
    return history.page(core.conn, page=max(page, 1), page_size=min(max(pageSize, 1), 500), event_type=eventType, level=level)
