import httpx
import pytest

from ladlarr.hosts import HostError, MealieHost, PushOptions
from ladlarr.models import EquipmentHit, Instruction, RecipeData

from conftest import FakeMealie

SETTINGS = {"url": "http://mealie.test/", "api_token": FakeMealie.TOKEN, "default_tags": ["ladlarr"],
            "default_categories": ["Dinner"]}


def host(mealie, **extra):
    return MealieHost(MealieHost.validate_settings({**SETTINGS, **extra}), httpx.AsyncClient(transport=httpx.MockTransport(mealie.handler)))


def recipe(**kw):
    base = dict(url="https://wp.test/recipes/curry", title="Green Curry", total_minutes=70, prep_minutes=20, cook_minutes=50,
                cuisine=["Thai"], diet=["Vegan"], category=["Main"], ingredients=["1 can coconut milk"],
                instructions=[Instruction(text="Simmer in a wok.")],
                equipment=[EquipmentHit(name="Large Pan", equipment_id="skillet", source="listed"),
                           EquipmentHit(name="Wok", equipment_id="wok", source="detected", evidence="Simmer in a wok.")],
                extras={"allergens": ["Soy"]},
                jsonld={"@type": "Recipe", "name": "Green Curry", "recipeIngredient": ["1 can coconut milk"]})
    base.update(kw)
    return RecipeData(**base)


async def test_push_creates_then_fills_what_mealie_drops(mealie):
    ref = await host(mealie).push(recipe(), PushOptions(site_name="WP Test"))
    r = mealie.recipes[ref.remote_id]
    assert ref.url == "http://mealie.test/g/home/r/green-curry"
    assert r["orgURL"] == "https://wp.test/recipes/curry"
    assert (r["totalTime"], r["prepTime"], r["performTime"]) == ("1 hour 10 minutes", "20 minutes", "50 minutes")
    assert {t["name"] for t in r["tags"]} == {"ladlarr", "WP Test", "Thai", "Vegan"}
    assert {c["name"] for c in r["recipeCategory"]} == {"Dinner", "Main"}
    assert {t["name"] for t in r["tools"]} == {"Skillet / frying pan", "Wok"}   # vocabulary names, not the site's spelling
    assert all("groupId" in t for t in r["tags"] + r["tools"] + r["recipeCategory"])
    note = r["notes"][0]["text"]
    assert "Wok" in note and "detected" in note and "Allergens listed by WP Test: Soy" in note


async def test_detected_equipment_can_be_left_out(mealie):
    ref = await host(mealie, include_detected=False).push(recipe(), PushOptions(site_name="S"))
    assert {t["name"] for t in mealie.recipes[ref.remote_id]["tools"]} == {"Skillet / frying pan"}


async def test_organizers_are_reused_not_duplicated(mealie):
    h = host(mealie)
    await h.push(recipe(), PushOptions(site_name="S"))
    await h.push(recipe(url="https://wp.test/recipes/curry-2", title="Red Curry", jsonld={"@type": "Recipe", "name": "Red Curry"}),
                 PushOptions(site_name="S"))
    assert len([t for t in mealie.organizers["tags"] if t["name"] == "Thai"]) == 1


async def test_paywalled_recipe_becomes_a_link_only_entry(mealie):
    r = recipe(paywalled=True, ingredients=[], instructions=[], description="A braise.", jsonld=None)
    ref = await host(mealie).push(r, PushOptions(site_name="S"))
    stored = mealie.recipes[ref.remote_id]
    assert ("POST", "/api/recipes/create/html-or-json") not in mealie.calls
    assert stored["orgURL"] == r.url and r.url in stored["description"]
    assert ref.notes and "link-only" in ref.notes[0]


async def test_image_uploaded_when_mealie_has_none(mealie):
    async def load(url):
        return b"\x89PNG...", "image/png"
    ref = await host(mealie).push(recipe(image_url="https://cdn.test/a.png"), PushOptions(site_name="S", load_image=load))
    assert b"\x89PNG..." in mealie.images[ref.remote_id] and b'name="extension"' in mealie.images[ref.remote_id] and "Photo uploaded by Ladlarr." in ref.notes


async def test_find_by_source_url_tries_slash_variants(mealie):
    mealie._new("Old", "https://wp.test/recipes/curry/")
    found = await host(mealie).find_by_source_url("https://wp.test/recipes/curry")
    assert found and found.linked and found.remote_id == "old"


async def test_bad_token_is_reported_plainly(mealie):
    with pytest.raises(HostError, match="rejected the API token"):
        await host(mealie, api_token="nope").test()


def test_settings_validation():
    with pytest.raises(HostError, match="required"):
        MealieHost.validate_settings({"url": "http://m"})
    with pytest.raises(HostError, match="http"):
        MealieHost.validate_settings({"url": "mealie:9000", "api_token": "x"})
    assert MealieHost.validate_settings({"url": "http://m/", "api_token": "x", "default_tags": [" a ", ""]})["default_tags"] == ["a"]


async def test_recipe_from_a_graph_gets_a_context(mealie):
    # Yoast/WPRM sites nest the Recipe in an @graph whose @context sits on the
    # graph, so the extracted node has none; Mealie rejects that outright.
    from ladlarr.extract import extract
    page = ('<script type="application/ld+json">{"@context":"https://schema.org","@graph":['
            '{"@type":"WebPage","@id":"https://wp.test/r#page"},'
            '{"@type":"Recipe","name":"Graph Soup","recipeIngredient":["1 onion"],'
            '"recipeInstructions":[{"@type":"HowToStep","text":"Simmer."}]}]}</script>')
    data = extract(page, "https://wp.test/r", site_name="WP Test")
    assert "@context" not in data.jsonld
    ref = await host(mealie).push(data, PushOptions(site_name="WP Test"))
    assert mealie.recipes[ref.remote_id]["name"] == "Graph Soup"
