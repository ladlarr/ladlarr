"""Against a REAL Mealie. Opt in:

    LADLARR_TEST_MEALIE=docker pytest -m mealie     # starts and removes a throwaway container
    LADLARR_TEST_MEALIE_URL=http://127.0.0.1:19925 LADLARR_TEST_MEALIE_TOKEN=... pytest -m mealie

Uses Mealie's default first-run admin (changeme@example.com / MyPassword) on
a throwaway container. Never point the second form at a Mealie you care
about: it creates recipes.
"""
from __future__ import annotations

import os
import subprocess
import time
import uuid

import httpx
import pytest

from ladlarr.extract import extract
from ladlarr.hosts import MealieHost, PushOptions

from conftest import recipe_page

pytestmark = pytest.mark.mealie
IMAGE = os.environ.get("LADLARR_TEST_MEALIE_IMAGE", "ghcr.io/mealie-recipes/mealie:latest")


def _wait(url: str, timeout: float = 180) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if httpx.get(url + "/api/app/about", timeout=3).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(2)
    raise RuntimeError("Mealie did not start")


def _token(url: str) -> str:
    login = httpx.post(url + "/api/auth/token", data={"username": "changeme@example.com", "password": "MyPassword"}, timeout=30)
    login.raise_for_status()
    bearer = {"Authorization": "Bearer " + login.json()["access_token"]}
    made = httpx.post(url + "/api/users/api-tokens", json={"name": f"ladlarr-test-{uuid.uuid4().hex[:6]}"}, headers=bearer, timeout=30)
    made.raise_for_status()
    return made.json()["token"]


@pytest.fixture(scope="module")
def real_mealie():
    if os.environ.get("LADLARR_TEST_MEALIE_URL"):
        url = os.environ["LADLARR_TEST_MEALIE_URL"].rstrip("/")
        yield url, os.environ.get("LADLARR_TEST_MEALIE_TOKEN") or _token(url)
        return
    if os.environ.get("LADLARR_TEST_MEALIE") != "docker":
        pytest.skip("set LADLARR_TEST_MEALIE=docker (or LADLARR_TEST_MEALIE_URL) to run against a real Mealie")
    name = f"ladlarr-test-mealie-{uuid.uuid4().hex[:6]}"
    port = 29000 + int(uuid.uuid4().int % 900)
    subprocess.run(["docker", "run", "-d", "--rm", "--name", name, "-p", f"127.0.0.1:{port}:9000",
                    "-e", "ALLOW_SIGNUP=false", IMAGE], check=True, capture_output=True)
    url = f"http://127.0.0.1:{port}"
    try:
        _wait(url)
        yield url, _token(url)
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)


async def test_push_to_real_mealie_and_dedupe(real_mealie):
    url, token = real_mealie
    marker = uuid.uuid4().hex[:8]
    source = f"https://example.test/recipes/test-{marker}"
    html = recipe_page(f"Ladlarr Test Braise {marker}", totalTime="PT2H", prepTime="PT20M", cookTime="PT1H40M",
                       recipeYield="6 servings", recipeCuisine="French", recipeCategory="Main course",
                       suitableForDiet="https://schema.org/GlutenFreeDiet",
                       ingredients=["2 lb beef chuck", "1 onion, sliced", "2 cups red wine"],
                       steps=["Brown the beef in a Dutch oven.", "Add the wine and braise for 90 minutes.",
                              "Check it with an instant-read thermometer."],
                       tool=["Dutch oven"])
    data = extract(html, source, site_name="Example")
    async with httpx.AsyncClient() as client:
        host = MealieHost(MealieHost.validate_settings({"url": url, "api_token": token, "default_tags": ["Ladlarr test"]}), client)
        about = await host.test()
        assert about["version"].startswith("v")
        assert await host.find_by_source_url(source) is None
        ref = await host.push(data, PushOptions(site_name="Example"))

        full = (await client.get(f"{url}/api/recipes/{ref.remote_id}", headers={"Authorization": f"Bearer {token}"})).json()
        assert full["name"] == f"Ladlarr Test Braise {marker}"
        assert full["orgURL"] == source
        assert full["totalTime"] and full["prepTime"] and full["performTime"]          # what create-from-JSON drops
        assert len(full["recipeIngredient"]) == 3 and len(full["recipeInstructions"]) == 3
        assert {t["name"] for t in full["tools"]} == {"Dutch oven", "Thermometer"}
        assert {"Ladlarr test", "Example", "French", "Gluten-free"} <= {t["name"] for t in full["tags"]}
        assert "Main course" in {c["name"] for c in full["recipeCategory"]}
        assert any(n["title"] == "From Ladlarr" and "Thermometer" in n["text"] for n in full["notes"])

        # A second Ladlarr (empty database) still will not duplicate it.
        again = await host.find_by_source_url(source)
        assert again is not None and again.remote_id == ref.remote_id

        # A paywalled recipe becomes a link-only stub.
        paywalled = extract(recipe_page(f"Paywalled {marker}", isAccessibleForFree="False", totalTime="PT45M"),
                            source + "-paid", site_name="Example")
        stub = await host.push(paywalled, PushOptions(site_name="Example"))
        stub_full = (await client.get(f"{url}/api/recipes/{stub.remote_id}", headers={"Authorization": f"Bearer {token}"})).json()
        assert stub_full["orgURL"] == source + "-paid" and stub_full["totalTime"] and not stub_full["recipeIngredient"]


async def test_component_push_to_real_mealie(real_mealie):
    """A part goes in as its own recipe, beside the full recipe, never linked to it."""
    from ladlarr.extract.components import derive
    from ladlarr.services.imports import component_recipe

    url, token = real_mealie
    marker = uuid.uuid4().hex[:8]
    source = f"https://example.test/recipes/lasagna-{marker}"
    html = recipe_page(f"Ladlarr Test Lasagna {marker}", ingredients=["1 lb beef", "1 can tomatoes", "2 cups flour"],
                       steps=["Brown the beef.", "Simmer with the tomatoes for 2 to 3 hours.", "Layer and bake."])
    data = extract(html, source, site_name="Example")
    data.instructions[0].section = data.instructions[1].section = "Make the ragù"
    data.instructions[2].section = "Assemble and bake"
    part = derive(data.title, data.ingredients, data.instructions)[0]
    assert part.name == "Ragù"
    async with httpx.AsyncClient() as client:
        host = MealieHost(MealieHost.validate_settings({"url": url, "api_token": token}), client)
        whole = await host.push(data, PushOptions(site_name="Example"))
        recipe, options = component_recipe(data, part, "Example")
        assert await host.find_by_source_url(recipe.url) is None          # the full recipe is not mistaken for the part
        ref = await host.push(recipe, options)
        assert ref.remote_id != whole.remote_id
        full = (await client.get(f"{url}/api/recipes/{ref.remote_id}", headers={"Authorization": f"Bearer {token}"})).json()
        assert full["name"] == f"Ragù (from Ladlarr Test Lasagna {marker})"
        assert full["orgURL"] == source + "#ragu"
        assert len(full["recipeInstructions"]) == 2 and len(full["recipeIngredient"]) == 2
        assert "Component" in {t["name"] for t in full["tags"]}
        note = next(n["text"] for n in full["notes"] if n["title"] == "From Ladlarr")
        assert "Part of" in note and "simmer 2–3 hr" in note
        again = await host.find_by_source_url(recipe.url)
        assert again is not None and again.remote_id == ref.remote_id
