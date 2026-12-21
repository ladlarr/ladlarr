"""Shared fixtures: a fake web of synthetic recipe sites, and a fake Mealie.

No test here touches the network. Site pages are generated, never copied
from real sites.
"""
from __future__ import annotations

import json
import re
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs

import httpx
import pytest

from ladlarr.config import Settings
from ladlarr.core import Core
from ladlarr.indexers.definition import load_file

DEFS = Path(__file__).parent / "definitions"


def recipe_page(name: str, *, steps: list[str] | None = None, prose: str = "", **ld: Any) -> str:
    node = {"@context": "https://schema.org", "@type": "Recipe", "name": name,
            "recipeIngredient": ld.pop("ingredients", ["1 cup flour", "2 eggs"]),
            "recipeInstructions": [{"@type": "HowToStep", "text": s} for s in (steps or ["Mix.", "Bake."])], **ld}
    return (f'<html><head><title>{name}</title><script type="application/ld+json">{json.dumps(node)}</script></head>'
            f"<body><article><h1>{name}</h1><p>{prose}</p></article></body></html>")


class FakeWeb:
    """URL -> response. Values may be a string (200 text/html), a tuple
    (status, body, headers) or a callable(request) -> httpx.Response."""

    def __init__(self) -> None:
        self.routes: dict[str, Any] = {}
        self.requests: list[httpx.Request] = []

    def add(self, url: str, value: Any) -> None:
        self.routes[url] = value

    def count(self, prefix: str) -> int:
        return sum(1 for r in self.requests if str(r.url).startswith(prefix))

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = str(request.url)
        value = self.routes.get(url)
        if value is None:
            # match ignoring the query string (search endpoints)
            value = self.routes.get(url.split("?")[0] + "?*")
        if value is None:
            return httpx.Response(404, text="not found")
        if callable(value):
            return value(request)
        if isinstance(value, tuple):
            status, body, headers = value
            return httpx.Response(status, text=body, headers=headers)
        ctype = "application/xml" if url.endswith(".xml") else "text/html; charset=utf-8"
        if url.endswith("robots.txt"):
            ctype = "text/plain"
        return httpx.Response(200, text=value, headers={"content-type": ctype})


class FakeMealie:
    """Just enough of Mealie 3.x, including its traps."""

    TOKEN = "good-token"

    def __init__(self) -> None:
        self.recipes: dict[str, dict[str, Any]] = {}
        self.organizers: dict[str, list[dict[str, Any]]] = {"tags": [], "categories": [], "tools": []}
        self.calls: list[tuple[str, str]] = []
        self.images: dict[str, bytes] = {}
        self.fail_create: str | None = None

    def _slug(self, name: str) -> str:
        base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
        slug, n = base, 1
        while slug in self.recipes:
            n += 1
            slug = f"{base}-{n}"
        return slug

    def _new(self, name: str, org_url: str | None, ld: dict[str, Any] | None = None) -> str:
        slug = self._slug(name)
        self.recipes[slug] = {"slug": slug, "name": name, "orgURL": org_url, "description": None,
                              "image": "img" if ld and ld.get("image") else None, "totalTime": None,
                              "prepTime": None, "performTime": None, "cookTime": None, "tags": [], "tools": [],
                              "recipeCategory": [], "notes": [],
                              "recipeIngredient": [{"note": i} for i in (ld or {}).get("recipeIngredient", [])]}
        return slug

    def handler(self, request: httpx.Request) -> httpx.Response:
        path, method = request.url.path, request.method
        self.calls.append((method, path))
        if request.headers.get("authorization") != f"Bearer {self.TOKEN}":
            return httpx.Response(401, json={"detail": "Not authenticated"})
        body = json.loads(request.content) if request.content and request.headers.get("content-type", "").startswith("application/json") else None
        if path == "/api/app/about":
            return httpx.Response(200, json={"version": "v3.33.0"})
        if path == "/api/users/self":
            return httpx.Response(200, json={"username": "tester", "groupSlug": "home", "householdSlug": "family"})
        if path == "/api/recipes" and method == "GET":
            wanted = re.findall(r'orgURL = "([^"]+)"', request.url.params.get("queryFilter", ""))
            items = [r for r in self.recipes.values() if r["orgURL"] in wanted]
            return httpx.Response(200, json={"items": items[:1], "total": len(items)})
        if path == "/api/recipes" and method == "POST":
            return httpx.Response(201, json=self._new(body["name"], None))
        if path == "/api/recipes/create/html-or-json":
            if self.fail_create:
                return httpx.Response(500, json={"detail": {"message": self.fail_create}})
            ld = json.loads(body["data"])
            if "schema.org" not in str(ld.get("@context", "")):  # real Mealie: no context, no recipe
                return httpx.Response(400, json={"detail": {"message": "BAD_RECIPE_DATA"}})
            return httpx.Response(201, json=self._new(ld["name"], body.get("url"), ld))
        m = re.fullmatch(r"/api/recipes/([^/]+)", path)
        if m and method == "GET":
            return httpx.Response(200, json=self.recipes[m.group(1)])
        if m and method == "PATCH":
            for key in ("tags", "tools", "recipeCategory"):
                for item in body.get(key, []):
                    if "groupId" not in item:  # the real Mealie's misleading error
                        return httpx.Response(400, json={"detail": {"message": "Recipe already exists"}})
            self.recipes[m.group(1)].update(body)
            return httpx.Response(200, json=self.recipes[m.group(1)])
        m = re.fullmatch(r"/api/recipes/([^/]+)/image", path)
        if m and method == "PUT":
            self.images[m.group(1)] = request.content
            self.recipes[m.group(1)]["image"] = "uploaded"
            return httpx.Response(200, json={"image": "1"})
        m = re.fullmatch(r"/api/organizers/(tags|categories|tools)", path)
        if m and method == "GET":
            search = request.url.params.get("search", "").lower()
            return httpx.Response(200, json={"items": [o for o in self.organizers[m.group(1)] if search in o["name"].lower()]})
        if m and method == "POST":
            item = {"id": f"{m.group(1)}-{len(self.organizers[m.group(1)]) + 1}", "name": body["name"],
                    "slug": body["name"].lower().replace(" ", "-"), "groupId": "group-1"}
            self.organizers[m.group(1)].append(item)
            return httpx.Response(201, json=item)
        return httpx.Response(404, json={"detail": "unknown fake route"})


class FakeTime:
    def __init__(self) -> None:
        self.now = 1000.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


@pytest.fixture
def web() -> FakeWeb:
    w = FakeWeb()
    w.add("https://wp.test/robots.txt", "User-agent: *\nDisallow: /private/\n")
    w.add("https://cat.test/robots.txt", "User-agent: *\nDisallow: */syndicated-\n")
    return w


@pytest.fixture
def mealie() -> FakeMealie:
    return FakeMealie()


@pytest.fixture
def fake_time() -> FakeTime:
    return FakeTime()


@pytest.fixture
async def core(tmp_path, web, mealie, fake_time) -> Core:
    settings = Settings(data_dir=tmp_path)
    definitions = {p.stem: load_file(p) for p in DEFS.glob("*.yml")}
    c = Core(settings, site_client=httpx.AsyncClient(transport=httpx.MockTransport(web.handler)),
             host_client=httpx.AsyncClient(transport=httpx.MockTransport(mealie.handler)), definitions=definitions)
    c.fetcher.clock, c.fetcher.sleep = fake_time.clock, fake_time.sleep
    yield c
    await c.close()


def indexer_id(core: Core, definition: str) -> int:
    return core.conn.execute("SELECT id FROM indexer WHERE definition = ?", (definition,)).fetchone()[0]


def add_host(core: Core, **settings: Any) -> int:
    from ladlarr import db

    base = {"url": "http://mealie.test", "api_token": FakeMealie.TOKEN, "default_tags": ["ladlarr"], "default_categories": [],
            "tag_site": True, "tag_cuisine": True, "tag_diet": True, "use_categories": True, "equipment_as_tools": True,
            "include_detected": True, **settings}
    return core.conn.execute("INSERT INTO host(kind, name, enabled, settings, added_at) VALUES ('mealie', 'Mealie', 1, ?, ?) RETURNING id",
                             (db.jdump(base), db.now())).fetchone()[0]


def wp_search(results: list[dict[str, Any]]) -> Callable[[httpx.Request], httpx.Response]:
    def respond(request: httpx.Request) -> httpx.Response:
        params = parse_qs(request.url.query.decode())
        page = int(params.get("page", ["1"])[0])
        if page > 1:
            return httpx.Response(400, json={"code": "rest_post_invalid_page_number"})
        return httpx.Response(200, json=results)
    return respond
