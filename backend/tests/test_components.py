"""Components: parts of a recipe that can be made on their own.

Every page here is synthetic; the section names are the shapes real sites
use (verb headings, bare noun headings, inline "To make the crust:").
"""
import json
import sqlite3

import httpx
import pytest
from bs4 import BeautifulSoup

from ladlarr import db
from ladlarr.api import create_app
from ladlarr.extract import extract
from ladlarr.extract.components import (derive, describe_times, estimate, ingredient_terms, is_base_recipe,
                                        parse_heading, time_hints)
from ladlarr.extract.groups import ingredient_groups
from ladlarr.models import IngredientGroup, Instruction
from ladlarr.services import catalog, components

from conftest import add_host, indexer_id, wp_search


def steps(*sections):
    """steps(("Make the dough", ["Mix.", "Chill 1 hour."]), ...) -> Instructions."""
    return [Instruction(text=t, section=name) for name, texts in sections for t in texts]


# ---------------------------------------------------------------- headings

@pytest.mark.parametrize("text, kind, obj", [
    ("Make the sweet cookie dough", "make", "sweet cookie dough"),
    ("Prepare the base", "make", "base"),
    ("Build the sauce", "make", "sauce"),
    ("Roll the dough", "process", "dough"),
    ("Assemble the hamantaschen", "process", "hamantaschen"),
    ("Serve", "process", ""),
    ("Assemble and serve", "process", ""),
    ("Churn and freeze the ice cream", "process", "ice cream"),
    ("Strain and finish the base", "other", "base"),
    ("Toast the milk powder", "other", "milk powder"),
    ("Cookie Dough", "noun", "Cookie Dough"),
    ("Ganache", "noun", "Ganache"),
    ("Glaze and assembly", "noun", "Glaze"),
    ("Semifreddo and Assembly", "noun", "Semifreddo"),
    ("Glaze", "noun", "Glaze"),
    ("Glaze the cookies", "other", "cookies"),
    ("Cream cheese filling", "noun", "Cream cheese filling"),
    ("For the crust:", "noun", "crust"),
    ("Step 2: Make the filling", "make", "filling"),
])
def test_parse_heading(text, kind, obj):
    h = parse_heading(text)
    assert (h.kind, h.object) == (kind, obj)


# ---------------------------------------------------------------- deriving

def test_sections_become_parts_and_processes_do_not():
    parts = derive("Poppy Seed Pastries", ["2 cups flour", "1 stick butter", "1 cup poppy seeds", "1 egg yolk"], steps(
        ("Make the sweet cookie dough", ["Beat the butter, then add the flour.", "Refrigerate for at least 30 minutes."]),
        ("Make the poppy seed filling", ["Simmer the poppy seeds for 10 to 12 minutes."]),
        ("Make the glaze", ["Whisk the egg yolk."]),
        ("Roll the dough", ["Roll the dough to 1/8 inch and chill for 15 minutes."]),
        ("Assemble the pastries", ["Fill and fold."]),
        ("Bake the pastries", ["Bake for 20 minutes."]),
        ("Serve", ["Eat."]),
    ))
    assert [p.name for p in parts] == ["Sweet cookie dough", "Poppy seed filling", "Glaze"]
    dough = parts[0]
    # "Roll the dough" names an existing part, so its steps (and time) join it
    assert dough.headings == ["Make the sweet cookie dough", "Roll the dough"]
    assert dough.est_minutes == 45 and dough.time_source == "estimated"
    assert describe_times(dough.times) == "refrigerate at least 30 min · chill 15 min"
    # no groups on the page: ingredients are matched from the steps
    assert dough.ingredients_source == "detected"
    assert dough.ingredients == ["2 cups flour", "1 stick butter"]
    assert parts[1].ingredients == ["1 cup poppy seeds"] and parts[1].est_minutes == 12
    assert parts[2].ingredients == ["1 egg yolk"] and parts[2].est_minutes is None
    assert [p.key for p in parts] == ["sweet-cookie-dough", "poppy-seed-filling", "glaze"]


def test_the_dish_itself_is_not_a_part_unless_it_is_a_base():
    parts = derive("Brown Butter Chocolate Chunk Cookies", ["1 cup butter"], steps(
        ("Make the brown butter", ["Cook the butter until brown, about 5 minutes."]),
        ("Toast the milk powder", ["Toast for 5 to 10 minutes."]),
        ("Make the chocolate chunk cookies", ["Mix and bake."]),
    ))
    assert [p.name for p in parts] == ["Brown butter", "Toasted milk powder"]
    # ...but the cookie dough inside a cookie-dough ice cream is a part
    parts = derive("Cookie Dough Ice Cream", [], steps(("Prepare the cookie dough", ["Mix."]), ("Churn the ice cream", ["Churn."])))
    assert [p.name for p in parts] == ["Cookie dough"]


def test_noun_headings_and_site_ingredient_groups():
    groups = [IngredientGroup(name="Ganache", items=["½ cup chocolate", "½ cup cream"]),
              IngredientGroup(name="Cookie Dough", items=["4 Tbsp. butter", "1 cup flour"]),
              IngredientGroup(name="Semifreddo and Assembly", items=["2 cups cream"])]
    parts = derive("Frozen Cookie Dough Pie", ["½ cup chocolate", "½ cup cream", "4 Tbsp. butter", "1 cup flour", "2 cups cream"],
                   steps(("Ganache", ["Melt."]), ("Cookie Dough", ["Beat."]), ("Semifreddo and Assembly", ["Freeze 6 hours."])),
                   groups)
    assert [(p.name, p.ingredients_source, p.ingredients) for p in parts] == [
        ("Ganache", "site", ["½ cup chocolate", "½ cup cream"]),
        ("Cookie Dough", "site", ["4 Tbsp. butter", "1 cup flour"]),
        ("Semifreddo", "site", ["2 cups cream"]),
    ]


def test_group_names_match_sections_by_what_they_make():
    groups = [IngredientGroup(name="For the sweet dough", items=["flour"]),
              IngredientGroup(name="For the egg glaze", items=["1 yolk"])]
    parts = derive("Buns", ["flour", "1 yolk"], steps(("Make the glaze", ["Whisk."]), ("Make the sweet dough", ["Knead."])), groups)
    assert {p.name: p.ingredients for p in parts} == {"Glaze": ["1 yolk"], "Sweet dough": ["flour"]}


def test_whole_recipes_that_are_bases():
    assert is_base_recipe("Classic Double Pie Crust")
    assert is_base_recipe("Salted Caramel Sauce")
    assert is_base_recipe("Chicken Stock")
    assert is_base_recipe("Lemon Curd")
    assert not is_base_recipe("Spaghetti Bolognese")
    assert not is_base_recipe("Steak with Chimichurri")
    assert not is_base_recipe("Peanut Butter Cookies")
    assert not is_base_recipe("Frozen Cookie Dough Pie")
    assert not is_base_recipe("Sausage and Apple Pie in a Cheddar Crust")
    assert is_base_recipe("Brown Butter Pie Crust")
    parts = derive("Classic Pie Crust", ["2 cups flour", "1 cup butter"], [Instruction(text="Chill for 30 minutes or overnight.")],
                   total_minutes=45)
    assert len(parts) == 1 and parts[0].kind == "recipe" and parts[0].key == "recipe"
    # the site's own total is used for a whole recipe, not the step estimate
    assert (parts[0].est_minutes, parts[0].time_source) == (45, "site")
    assert parts[0].ingredients_source == "site" and parts[0].ingredients == ["2 cups flour", "1 cup butter"]
    # the main section of a base recipe is the base itself, not a part of it
    parts = derive("Almond Pie Crust", ["2 cups flour", "1 cup almonds"], [
        Instruction(text="To make the dough: Pulse the almonds and flour."), Instruction(text="Chill 1 hour."),
        Instruction(text="To make the topping: Mix the almonds."),
    ])
    assert [p.name for p in parts] == ["Almond Pie Crust", "Topping"]
    # a shop product page with no ingredients is not a base you can make
    assert derive("Store-Bought Cookie Dough", [], [Instruction(text="Bake 12 minutes.")]) == []


def test_inline_sections_are_inferred():
    parts = derive("Apple Pie", ["2 cups flour", "1 cup butter", "4 apples"], [
        Instruction(text="Preheat the oven."),
        Instruction(text="To make the crust: Mix the flour and butter."),
        Instruction(text="Refrigerate for 30 minutes."),
        Instruction(text="To prepare the filling: Slice the apples."),
        Instruction(text="Spread the apples over the crust."),
        Instruction(text="Bake the pie for 45 minutes."),
        Instruction(text="Cool the pie for 1 hour."),
    ])
    assert [(p.name, len(p.steps), p.est_minutes) for p in parts] == [("Crust", 2, 30), ("Filling", 2, None)]


# ---------------------------------------------------------------- times

def test_time_hints():
    hints = time_hints([
        "Simmer for 2 to 3 hours, stirring every 15 minutes.",
        "Refrigerate for at least 1 hour or up to 3 days.",
        "Let rest 30 minutes.",
        "Chill the dough 2 hours or overnight.",
        "Proof overnight.",
        "Beat for 30 seconds.",
        "The sauce keeps, covered, for 5 days.",
    ])
    assert describe_times(hints) == ("simmer 2–3 hr · refrigerate at least 1 hr · refrigerate up to 3 days · rest 30 min · "
                                     "chill 2 hr or overnight · proof overnight · beat 30 sec · 5 days")
    assert [h.minutes for h in hints] == [180, 60, None, 30, 120, 480, None, None]
    assert estimate(hints) == 180 + 60 + 30 + 120 + 480
    # an alternative "overnight" after a stated time is shown, not added
    alt = time_hints(["Rest at least 30 minutes, or preferably overnight."])
    assert [(h.text, h.minutes) for h in alt] == [("at least 30 min", 30), ("overnight", None)]
    assert estimate([]) is None


def test_ingredient_terms():
    assert ingredient_terms("1 cup (125 g) all-purpose flour, sifted") == ["all-purpose flour", "flour"]
    assert ingredient_terms("4 Tbsp. unsalted butter, room temperature") == ["butter"]
    assert ingredient_terms("2 large eggs") == ["eggs"]


# ---------------------------------------------------------------- groups

def wprm(groups):
    body = "".join(
        f'<div class="wprm-recipe-ingredient-group"><h4 class="wprm-recipe-group-name">{name}</h4><ul>'
        + "".join(f'<li class="wprm-recipe-ingredient">{i}</li>' for i in items) + "</ul></div>"
        for name, items in groups)
    return BeautifulSoup(f"<div class='wprm-recipe'>{body}</div>", "html.parser")


def test_groups_wprm_keep_the_jsonld_wording():
    soup = wprm([("For the dough", ["1 c flour", "2 eggs"]), ("For the filling", ["1 c jam"])])
    flat = ["1 cup flour", "2 large eggs", "1 cup jam"]
    assert ingredient_groups(soup, flat) == [IngredientGroup(name="For the dough", items=["1 cup flour", "2 large eggs"]),
                                             IngredientGroup(name="For the filling", items=["1 cup jam"])]
    # when the counts disagree the page's own lines are kept
    assert ingredient_groups(soup, ["flour"])[0].items == ["1 c flour", "2 eggs"]
    # an ungrouped list is not a grouping
    assert ingredient_groups(wprm([("", ["flour"])]), ["flour"]) == []


def test_groups_conde_nast_and_king_arthur_markup():
    cn = BeautifulSoup('<div data-testid="IngredientList"><h2>Ingredients</h2><div><h3>Ganache</h3>'
                       '<p class="Amount-x">½</p><div class="Description-x">cup chocolate</div>'
                       '<h3>Dough</h3><p class="Amount-x">1</p><div class="Description-x">cup flour</div></div></div>', "html.parser")
    assert ingredient_groups(cn, []) == [IngredientGroup(name="Ganache", items=["½ cup chocolate"]),
                                         IngredientGroup(name="Dough", items=["1 cup flour"])]
    ka = BeautifulSoup('<div class="ingredient-section"><p>Crust</p><ul><li>2 cups flour</li></ul></div>'
                       '<div class="ingredient-section"><p>Topping (optional)</p><ul><li>milk</li></ul></div>', "html.parser")
    assert [g.name for g in ingredient_groups(ka, [])] == ["Crust", "Topping (optional)"]


def test_extract_reads_groups_from_the_page():
    ld = {"@context": "https://schema.org", "@type": "Recipe", "name": "Jam Bars", "recipeIngredient": ["1 cup flour", "1 cup jam"],
          "recipeInstructions": [{"@type": "HowToSection", "name": "Make the dough", "itemListElement": [{"@type": "HowToStep", "text": "Mix the flour."}]},
                                 {"@type": "HowToSection", "name": "Make the filling", "itemListElement": [{"@type": "HowToStep", "text": "Stir the jam."}]}]}
    html = (f'<html><head><script type="application/ld+json">{json.dumps(ld)}</script></head><body>'
            + str(wprm([("For the dough", ["1 c flour"]), ("For the filling", ["1 c jam"])])) + "</body></html>")
    data = extract(html, "https://x.test/r", site_name="X")
    assert [g.name for g in data.ingredient_groups] == ["For the dough", "For the filling"]
    # a page with no groups is recorded as read ([]), not unknown (None)
    plain = extract(html.split("<body>")[0] + "</html>", "https://x.test/r", site_name="X")
    assert plain.ingredient_groups == []


# ---------------------------------------------------------------- the index, through the API

def sectioned_page(name, groups=True, **ld):
    node = {"@context": "https://schema.org", "@type": "Recipe", "name": name, "image": "https://cdn.test/p.jpg",
            "recipeIngredient": ["1 cup flour", "1/2 cup butter", "1 pound beef", "1 can tomatoes"],
            "recipeInstructions": [
                {"@type": "HowToSection", "name": "Make the ragù", "itemListElement": [
                    {"@type": "HowToStep", "text": "Brown the beef in a Dutch oven."},
                    {"@type": "HowToStep", "text": "Add the tomatoes and simmer for 2 to 3 hours."}]},
                {"@type": "HowToSection", "name": "Make the pasta dough", "itemListElement": [
                    {"@type": "HowToStep", "text": "Rub the butter into the flour with a pastry cutter."},
                    {"@type": "HowToStep", "text": "Rest for 30 minutes."}]},
                {"@type": "HowToSection", "name": "Assemble and bake", "itemListElement": [
                    {"@type": "HowToStep", "text": "Layer and bake for 45 minutes."}]}], **ld}
    body = str(wprm([("For the pasta dough", ["1 c flour", "1/2 c butter"]), ("For the ragù", ["1 lb beef", "1 can tomatoes"])])) if groups else ""
    return f'<html><head><script type="application/ld+json">{json.dumps(node)}</script></head><body>{body}</body></html>'


@pytest.fixture
async def client(core):
    app = create_app(core.settings, core, run_scheduler=False)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://ladlarr.test") as c:
        c.headers["X-Api-Key"] = core.api_key
        yield c


async def search(client, query):
    import asyncio

    job = (await client.post("/api/v1/search", json={"query": query})).json()
    for _ in range(200):
        if (await client.get(f"/api/v1/search/{job['id']}")).json()["status"] == "completed":
            return
        await asyncio.sleep(0.01)
    raise AssertionError("search did not finish")


def seed(web):
    web.add("https://wp.test/wp-json/wp/v2/posts?*", wp_search([
        {"link": "https://wp.test/recipes/lasagna", "title": {"rendered": "Lasagna"}},
        {"link": "https://wp.test/recipes/pie-crust", "title": {"rendered": "Pie crust"}},
    ]))
    web.add("https://wp.test/recipes/lasagna", sectioned_page("Weeknight Lasagna"))
    web.add("https://wp.test/recipes/pie-crust", (
        '<html><head><script type="application/ld+json">' + json.dumps({
            "@context": "https://schema.org", "@type": "Recipe", "name": "Flaky Pie Crust", "totalTime": "PT1H30M",
            "recipeIngredient": ["2 cups flour", "1 cup butter"],
            "recipeInstructions": [{"@type": "HowToStep", "text": "Pulse in a food processor, then chill 1 hour."}]})
        + "</script></head></html>"))


async def test_components_are_listed_filtered_and_detailed(client, core, web):
    seed(web)
    await search(client, "lasagna")
    page = (await client.get("/api/v1/component")).json()
    assert page["index"] == {"components": 3, "recipes": 2, "wholeRecipes": 1}
    names = {r["name"]: r for r in page["records"]}
    assert set(names) == {"Ragù", "Pasta dough", "Flaky Pie Crust"}
    ragu = names["Ragù"]
    assert ragu["recipe"]["title"] == "Weeknight Lasagna" and ragu["recipe"]["site"]["name"] == "WP Test Kitchen"
    assert ragu["estMinutes"] == 180 and ragu["timeSource"] == "estimated"
    assert [t["text"] for t in ragu["times"]] == ["2–3 hr"] and ragu["times"][0]["verb"] == "simmer"
    assert ragu["ingredientsSource"] == "site" and ragu["ingredientCount"] == 2
    assert {e["equipmentId"] for e in ragu["equipment"]} == {"dutch_oven"}
    assert names["Flaky Pie Crust"]["kind"] == "recipe" and names["Flaky Pie Crust"]["timeSource"] == "site"

    # search names, not steps: "dough" finds the pasta dough, "ragu" finds ragù (accents folded by FTS)
    assert [r["name"] for r in (await client.get("/api/v1/component?query=dough")).json()["records"]] == ["Pasta dough"]
    assert [r["name"] for r in (await client.get("/api/v1/component?query=ragu")).json()["records"]] == ["Ragù"]
    # time filter + sort
    quick = (await client.get("/api/v1/component?maxMinutes=60&sort=time")).json()["records"]
    assert [r["name"] for r in quick] == ["Pasta dough"]
    assert len((await client.get("/api/v1/component?maxMinutes=60&includeUnknownTime=true")).json()["records"]) == 1
    # kitchen: hide parts needing equipment you do not own
    await client.put("/api/v1/kitchen", json={"equipmentIds": []})
    hidden = (await client.get("/api/v1/component?kitchen=hide")).json()["records"]
    assert "Ragù" not in {r["name"] for r in hidden}
    assert (await client.get("/api/v1/component?kind=recipe")).json()["totalRecords"] == 1

    detail = (await client.get(f"/api/v1/component/{ragu['id']}")).json()
    assert detail["ingredients"] == ["1 pound beef", "1 can tomatoes"]
    assert detail["steps"][1].startswith("Add the tomatoes")
    recipe = (await client.get(f"/api/v1/recipe/{ragu['recipe']['id']}")).json()
    assert [c["name"] for c in recipe["components"]] == ["Ragù", "Pasta dough"]
    assert [g["name"] for g in recipe["ingredientGroups"]] == ["For the pasta dough", "For the ragù"]
    assert (await client.get("/api/v1/component/99999")).status_code == 404


async def test_send_a_component_as_its_own_recipe(client, core, web, mealie):
    seed(web)
    await search(client, "lasagna")
    host_id = add_host(core)
    parts = {r["name"]: r for r in (await client.get("/api/v1/component")).json()["records"]}
    ragu = parts["Ragù"]
    # the full recipe is already in Mealie: the part must not be "linked" to it
    rid = ragu["recipe"]["id"]
    assert (await client.post(f"/api/v1/recipe/{rid}/send", json={"hostId": host_id})).status_code == 201

    first = await client.post(f"/api/v1/component/{ragu['id']}/send", json={"hostId": host_id})
    assert first.status_code == 201 and first.json()["status"] == "sent"
    stored = mealie.recipes[first.json()["remoteId"]]
    assert stored["name"] == "Ragù (from Weeknight Lasagna)"
    assert stored["orgURL"] == "https://wp.test/recipes/lasagna#ragu"
    assert [i["note"] for i in stored["recipeIngredient"]] == ["1 pound beef", "1 can tomatoes"]
    assert "Component" in {t["name"] for t in stored["tags"]}
    note = stored["notes"][-1]["text"]
    assert 'Part of "Weeknight Lasagna"' in note and "simmer 2–3 hr" in note and "estimated by Ladlarr" in note

    again = await client.post(f"/api/v1/component/{ragu['id']}/send", json={"hostId": host_id})
    assert again.status_code == 200 and again.json()["created"] is False
    assert mealie.calls.count(("POST", "/api/recipes/create/html-or-json")) == 2   # recipe + one part
    listed = (await client.get(f"/api/v1/component/{ragu['id']}")).json()
    assert listed["imports"][0]["status"] == "sent"
    events = [e["eventType"] for e in (await client.get("/api/v1/history")).json()["records"]]
    assert "componentSent" in events

    # a whole-recipe part is sent as the recipe itself
    crust = parts["Flaky Pie Crust"]
    sent = await client.post(f"/api/v1/component/{crust['id']}/send", json={"hostId": host_id})
    assert sent.status_code == 201 and mealie.recipes[sent.json()["remoteId"]]["name"] == "Flaky Pie Crust"


async def test_rederiving_keeps_component_ids(core, web, client):
    seed(web)
    await search(client, "lasagna")
    before = {r["key"]: r["id"] for r in core.conn.execute("SELECT key, id FROM component")}
    components.rederive_all(core.conn)
    after = {r["key"]: r["id"] for r in core.conn.execute("SELECT key, id FROM component")}
    assert before == after


async def test_old_recipes_are_reread_once_for_their_groups(core, web, client):
    seed(web)
    await search(client, "lasagna")
    # simulate a recipe stored before groups were read
    core.conn.execute("UPDATE recipe SET ingredient_groups = NULL")
    components.rederive_all(core.conn)
    ragu = core.conn.execute("SELECT ingredients_source FROM component WHERE key = 'ragu'").fetchone()
    assert ragu["ingredients_source"] == "detected"
    assert [r["title"] for r in components.needing_groups(core.conn)] == ["Weeknight Lasagna"]   # the crust has no sections
    before = web.count("https://wp.test/recipes/")
    assert await core.read_ingredient_groups() == 1
    assert web.count("https://wp.test/recipes/") == before + 1
    ragu = core.conn.execute("SELECT ingredients_source FROM component WHERE key = 'ragu'").fetchone()
    assert ragu["ingredients_source"] == "site"
    assert await core.read_ingredient_groups() == 0          # never again
    assert web.count("https://wp.test/recipes/") == before + 1


def test_migration_from_v2_derives_components(tmp_path):
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    for script in db.MIGRATIONS[:2]:
        conn.executescript(script)
    conn.execute("PRAGMA user_version = 2")
    conn.execute(
        "INSERT INTO recipe(url, url_key, title, ingredients, instructions, source, fetched_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
        ("https://x.test/r", "https://x.test/r", "Pie", '["1 cup flour"]',
         json.dumps([{"text": "Mix the flour.", "section": "Make the crust"}, {"text": "Bake.", "section": "Bake the pie"}]),
         "jsonld", db.now(), db.now()))
    conn.commit()
    conn.close()
    conn = db.connect(path)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == len(db.MIGRATIONS)
    assert conn.execute("SELECT ingredient_groups FROM recipe").fetchone()[0] is None
    assert components.rederive_all(conn) == 1
    assert [r["name"] for r in conn.execute("SELECT name FROM component")] == ["Crust"]
    # the recipe still loads, with groups unknown
    assert catalog.load(conn, 1).ingredient_groups is None
