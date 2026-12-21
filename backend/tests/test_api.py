import asyncio
import sqlite3

import httpx
import pytest

from ladlarr.api import create_app
from ladlarr.config import Settings

from conftest import add_host, indexer_id, recipe_page, wp_search

PROSE = "SECRET-PAGE-PROSE-that-must-never-be-stored"


@pytest.fixture
async def client(core):
    app = create_app(core.settings, core, run_scheduler=False)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://ladlarr.test") as c:
        c.headers["X-Api-Key"] = core.api_key
        yield c


def seed_sites(web):
    web.add("https://wp.test/wp-json/wp/v2/posts?*", wp_search([
        {"link": "https://wp.test/recipes/fryer-wings", "title": {"rendered": "Fryer wings"}},
        {"link": "https://wp.test/recipes/slow-ragu", "title": {"rendered": "Slow ragu"}},
        {"link": "https://wp.test/recipes/mystery-stew", "title": {"rendered": "Mystery stew"}},
        {"link": "https://wp.test/recipes/not-a-recipe", "title": {"rendered": "News"}},
    ]))
    web.add("https://wp.test/recipes/fryer-wings", recipe_page(
        "Air Fryer Chicken Wings", totalTime="PT25M", prepTime="PT5M", recipeCuisine="American", prose=PROSE,
        steps=["Toss the wings with salt.", "Cook in the air fryer for 20 minutes."], image="https://cdn.test/w.jpg"))
    web.add("https://wp.test/recipes/slow-ragu", recipe_page(
        "Slow Chicken Ragu", totalTime="PT3H", recipeCuisine="Italian", steps=["Braise in a Dutch oven for 3 hours."]))
    web.add("https://wp.test/recipes/mystery-stew", recipe_page("Chicken Mystery Stew"))   # no times listed
    web.add("https://wp.test/recipes/not-a-recipe", "<html><body>Just news</body></html>")
    web.add("https://cat.test/sitemap.xml", "<urlset><url><loc>https://cat.test/recipe/chicken-pot-pie</loc></url></urlset>")
    web.add("https://cat.test/recipe/chicken-pot-pie", recipe_page(
        "Chicken Pot Pie", totalTime="PT1H", tool=["Pie dish"], steps=["Roll the pastry with a rolling pin."]))


async def run_search(client, query="chicken", **kw):
    job = (await client.post("/api/v1/search", json={"query": query, **kw})).json()
    for _ in range(200):
        state = (await client.get(f"/api/v1/search/{job['id']}")).json()
        if state["status"] == "completed":
            return job["id"], state
        await asyncio.sleep(0.01)
    raise AssertionError("search did not finish")


# ---------------------------------------------------------------- auth

async def test_ping_is_public_and_api_needs_auth(core):
    app = create_app(core.settings, core, run_scheduler=False)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        assert (await c.get("/ping")).json() == {"status": "OK"}
        assert (await c.get("/api/v1/system/status")).status_code == 401
        assert (await c.get("/api/v1/system/status", headers={"X-Api-Key": "wrong"})).status_code == 401
        assert (await c.get("/api/v1/system/status", headers={"X-Api-Key": core.api_key})).status_code == 200
        assert (await c.get(f"/api/v1/system/status?apikey={core.api_key}")).status_code == 200


async def test_forms_setup_login_logout_and_throttle(core):
    app = create_app(core.settings, core, run_scheduler=False)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        assert (await c.get("/api/v1/auth/status")).json()["setupRequired"] is True
        assert (await c.post("/api/v1/auth/setup", json={"username": "cook", "password": "short"})).status_code == 400
        assert (await c.post("/api/v1/auth/setup", json={"username": "cook", "password": "long enough"})).status_code == 200
        assert (await c.get("/api/v1/system/status")).status_code == 200            # session cookie
        assert (await c.post("/api/v1/auth/setup", json={"username": "x", "password": "long enough"})).status_code == 409
        await c.post("/api/v1/auth/logout")
        c.cookies.clear()
        assert (await c.get("/api/v1/system/status")).status_code == 401
        assert (await c.post("/api/v1/auth/login", json={"username": "cook", "password": "nope"})).status_code == 401
        assert (await c.post("/api/v1/auth/login", json={"username": "cook", "password": "long enough"})).status_code == 200
        assert (await c.get("/api/v1/auth/status")).json() == {"method": "forms", "setupRequired": False,
                                                               "authenticated": True, "username": "cook"}
        c.cookies.clear()
        codes = [(await c.post("/api/v1/auth/login", json={"username": "cook", "password": "bad"})).status_code for _ in range(7)]
        assert codes[:5] == [401] * 5 and codes[-1] == 429


async def test_external_auth_trusts_the_proxy(tmp_path, core):
    from dataclasses import replace
    core.settings = replace(core.settings, auth_method="external")
    app = create_app(core.settings, core, run_scheduler=False)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        assert (await c.get("/api/v1/system/status")).status_code == 200


# ---------------------------------------------------------------- search

async def test_search_streams_filters_and_never_stores_the_page(client, core, web):
    seed_sites(web)
    job_id, state = await run_search(client)
    by_site = {p["name"]: p for p in state["indexers"]}
    assert by_site["WP Test Kitchen"]["fetched"] == 3 and by_site["WP Test Kitchen"]["notRecipe"] == 1
    assert by_site["Catalog Test Kitchen"]["fetched"] == 1
    assert {r["title"] for r in state["records"]} == {"Air Fryer Chicken Wings", "Slow Chicken Ragu",
                                                       "Chicken Mystery Stew", "Chicken Pot Pie"}

    quick = (await client.get(f"/api/v1/search/{job_id}?maxTotal=30")).json()["records"]
    assert [r["title"] for r in quick] == ["Air Fryer Chicken Wings"]
    with_unknown = (await client.get(f"/api/v1/search/{job_id}?maxTotal=30&includeUnknownTime=true")).json()["records"]
    assert {r["title"] for r in with_unknown} == {"Air Fryer Chicken Wings", "Chicken Mystery Stew"}

    wings = quick[0]
    assert wings["equipment"][0]["source"] == "detected" and wings["equipment"][0]["equipmentId"] == "air_fryer"
    assert wings["equipment"][0]["evidence"].startswith("Recipe title")
    assert wings["missingEquipment"] == ["Air fryer"]                 # not in a new kitchen
    assert wings["siteFields"] == {"supported": ["prep_time", "total_time", "yield", "cuisine", "diet", "rating", "author"],
                                   "partial": ["cook_time"]}
    pie = next(r for r in state["records"] if r["title"] == "Chicken Pot Pie")
    assert {(e["name"], e["source"]) for e in pie["equipment"]} == {("Pie dish", "listed"), ("Rolling pin", "detected")}

    # Store links and structured data only — never a copy of the page.
    dump = "\n".join(sqlite3.connect(core.settings.db_path).iterdump())
    assert "Air Fryer Chicken Wings" in dump and PROSE not in dump and "<article>" not in dump


async def test_repeat_search_reads_nothing_twice(client, core, web):
    seed_sites(web)
    await run_search(client)
    pages_before = web.count("https://wp.test/recipes/")
    _, state = await run_search(client)
    assert web.count("https://wp.test/recipes/") == pages_before + 1       # only the non-recipe page is re-checked
    assert {p["name"]: p["cached"] for p in state["indexers"]} == {"WP Test Kitchen": 3, "Catalog Test Kitchen": 1}


async def test_kitchen_and_equipment_filters(client, web):
    seed_sites(web)
    job_id, _ = await run_search(client)
    hidden = (await client.get(f"/api/v1/search/{job_id}?kitchen=hide")).json()["records"]
    assert {r["title"] for r in hidden} == {"Chicken Mystery Stew"}
    owned = [e["id"] for e in (await client.get("/api/v1/equipment")).json() if e["owned"]] + ["air_fryer", "dutch_oven"]
    assert (await client.put("/api/v1/kitchen", json={"equipmentIds": owned})).status_code == 200
    hidden = (await client.get(f"/api/v1/search/{job_id}?kitchen=hide")).json()["records"]
    assert {r["title"] for r in hidden} == {"Chicken Mystery Stew", "Air Fryer Chicken Wings", "Slow Chicken Ragu"}
    only = (await client.get(f"/api/v1/search/{job_id}?equipment=dutch_oven")).json()["records"]
    assert [r["title"] for r in only] == ["Slow Chicken Ragu"]
    assert (await client.put("/api/v1/kitchen", json={"equipmentIds": ["laser"]})).status_code == 400


async def test_disabled_indexer_is_not_searched(client, core, web):
    seed_sites(web)
    cat = indexer_id(core, "cattest")
    assert (await client.put(f"/api/v1/indexer/{cat}", json={"enabled": False})).json()["enabled"] is False
    _, state = await run_search(client)
    assert [p["name"] for p in state["indexers"]] == ["WP Test Kitchen"]


async def test_recipe_detail_and_catalog_listing(client, web):
    seed_sites(web)
    _, state = await run_search(client)
    rid = next(r["id"] for r in state["records"] if r["title"] == "Slow Chicken Ragu")
    detail = (await client.get(f"/api/v1/recipe/{rid}")).json()
    assert detail["ingredients"] == ["1 cup flour", "2 eggs"] and detail["instructions"][0]["text"].startswith("Braise")
    listing = (await client.get("/api/v1/recipe?query=ragu")).json()
    assert listing["totalRecords"] == 1 and listing["records"][0]["id"] == rid
    assert (await client.get("/api/v1/recipe/99999")).status_code == 404


# ---------------------------------------------------------------- hosts & sending

async def test_host_crud_masks_the_token(client):
    body = {"kind": "mealie", "name": "Kitchen", "settings": {"url": "http://mealie.test", "apiToken": "x"}}
    assert (await client.post("/api/v1/host", json=body)).status_code == 400       # settings keys are snake_case
    body["settings"] = {"url": "http://mealie.test", "api_token": "good-token", "default_tags": ["ladlarr"]}
    created = (await client.post("/api/v1/host", json=body)).json()
    assert created["settings"]["api_token"] == "********"
    # saving the form back with the mask keeps the real token
    body["settings"]["api_token"] = "********"
    body["name"] = "Kitchen 2"
    await client.put(f"/api/v1/host/{created['id']}", json=body)
    test = (await client.post("/api/v1/host/test", json={**body, "id": created["id"]})).json()
    assert test == {"ok": True, "message": "Connected to Mealie v3.33.0 as tester",
                    "details": {"version": "v3.33.0", "user": "tester", "group": "home", "household": "family"}}
    bad = (await client.post("/api/v1/host/test", json={**body, "settings": {**body["settings"], "api_token": "wrong"}})).json()
    assert bad["ok"] is False and "rejected" in bad["message"]


async def test_send_once_then_never_again(client, core, web, mealie):
    seed_sites(web)
    _, state = await run_search(client)
    rid = next(r["id"] for r in state["records"] if r["title"] == "Air Fryer Chicken Wings")
    host_id = add_host(core)
    first = await client.post(f"/api/v1/recipe/{rid}/send", json={"hostId": host_id})
    assert first.status_code == 201 and first.json()["status"] == "sent"
    assert first.json()["remoteUrl"] == "http://mealie.test/g/home/r/air-fryer-chicken-wings"
    again = await client.post(f"/api/v1/recipe/{rid}/send", json={"hostId": host_id})
    assert again.status_code == 200 and again.json()["created"] is False
    assert mealie.calls.count(("POST", "/api/recipes/create/html-or-json")) == 1
    stored = mealie.recipes["air-fryer-chicken-wings"]
    assert stored["totalTime"] == "25 minutes" and {t["name"] for t in stored["tools"]} == {"Air fryer"}
    recipe = (await client.get(f"/api/v1/recipe/{rid}")).json()
    assert recipe["imports"][0]["status"] == "sent"
    unsent = (await client.get("/api/v1/recipe?hideSent=true")).json()["records"]
    assert rid not in {r["id"] for r in unsent} and len(unsent) == 3
    events = [e["eventType"] for e in (await client.get("/api/v1/history")).json()["records"]]
    assert "recipeSent" in events and "searchCompleted" in events


async def test_concurrent_sends_create_one_recipe(client, core, web, mealie):
    seed_sites(web)
    _, state = await run_search(client)
    rid = state["records"][0]["id"]
    host_id = add_host(core)
    results = await asyncio.gather(*(client.post(f"/api/v1/recipe/{rid}/send", json={"hostId": host_id}) for _ in range(4)))
    assert sorted(r.status_code for r in results) == [200, 200, 200, 201]
    assert mealie.calls.count(("POST", "/api/recipes/create/html-or-json")) == 1


async def test_recipe_already_in_mealie_is_linked_not_duplicated(client, core, web, mealie):
    seed_sites(web)
    _, state = await run_search(client)
    ragu = next(r for r in state["records"] if r["title"] == "Slow Chicken Ragu")
    mealie._new("My ragu", ragu["url"])
    res = (await client.post(f"/api/v1/recipe/{ragu['id']}/send", json={"hostId": add_host(core)})).json()
    assert res["status"] == "linked" and res["remoteId"] == "my-ragu"
    assert ("POST", "/api/recipes/create/html-or-json") not in mealie.calls


async def test_failed_send_is_recorded_and_can_be_retried(client, core, web, mealie):
    seed_sites(web)
    _, state = await run_search(client)
    rid = state["records"][0]["id"]
    host_id = add_host(core)
    mealie.fail_create = "scraper exploded"
    res = await client.post(f"/api/v1/recipe/{rid}/send", json={"hostId": host_id})
    assert res.status_code == 400 and "scraper exploded" in res.json()["message"]
    assert (await client.get(f"/api/v1/recipe/{rid}")).json()["imports"][0]["status"] == "failed"
    errors = (await client.get("/api/v1/history?level=error")).json()["records"]
    assert errors and errors[0]["eventType"] == "sendFailed"
    mealie.fail_create = None
    assert (await client.post(f"/api/v1/recipe/{rid}/send", json={"hostId": host_id})).status_code == 201


async def test_send_to_unknown_host_or_recipe(client):
    assert (await client.post("/api/v1/recipe/1/send", json={"hostId": 42})).status_code == 404


async def test_indexer_listing_declares_fields(client):
    rows = (await client.get("/api/v1/indexer")).json()
    wp = next(r for r in rows if r["definition"] == "wptest")
    assert {"key": "cook_time", "label": "Cook time", "coverage": "some"} in wp["fields"]
    assert wp["effectiveRateLimitSeconds"] == 2
    updated = (await client.put(f"/api/v1/indexer/{wp['id']}", json={"rateLimitSeconds": 10})).json()
    assert updated["effectiveRateLimitSeconds"] == 10
    lowered = (await client.put(f"/api/v1/indexer/{wp['id']}", json={"rateLimitSeconds": 0.5})).json()
    assert lowered["effectiveRateLimitSeconds"] == 2           # users can raise it, never lower it


async def test_health_and_config(client, core):
    health = (await client.get("/api/v1/health")).json()
    assert any(h["source"] == "Hosts" for h in health)
    cfg = (await client.get("/api/v1/config/host")).json()
    assert cfg["apiKey"] == core.api_key and cfg["userAgent"].startswith("Ladlarr/")
    new = (await client.post("/api/v1/config/host/apikey/regenerate")).json()["apiKey"]
    assert new != cfg["apiKey"]
    assert (await client.get("/api/v1/health")).status_code == 401           # the old key stops working
