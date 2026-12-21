from ladlarr.models import EquipmentHit, RecipeData
from ladlarr.services import catalog
from ladlarr.services.catalog import RecipeFilters, url_key

from conftest import add_host, indexer_id


def store(core, title, **kw):
    hits = kw.pop("equipment", [])
    data = RecipeData(url=kw.pop("url", f"https://wp.test/recipes/{title.lower().replace(' ', '-')}"), title=title,
                      equipment=hits, **kw)
    return catalog.upsert(core.conn, indexer_id(core, "wptest"), data)


def titles(core, **filters):
    rows, total = catalog.query(core.conn, RecipeFilters(**filters))
    assert total == len(rows)
    return sorted(r["title"] for r in rows)


def det(eid, name=None, optional=False, group=None):
    return EquipmentHit(name=name or eid, equipment_id=eid, source="detected", optional=optional, alt_group=group)


def test_url_key_normalises():
    assert url_key("http://WWW.x.com/a/?utm_source=f&b=1#c") == url_key("https://www.x.com/a?b=1")
    assert url_key("https://x.com/a/") == url_key("https://x.com/a")


def test_same_recipe_is_stored_once(core):
    a = store(core, "Soup", url="https://wp.test/recipes/soup/?utm_campaign=x")
    b = store(core, "Soup v2", url="https://wp.test/recipes/soup")
    assert a == b and core.conn.execute("SELECT COUNT(*) FROM recipe").fetchone()[0] == 1


def test_alias_lookup(core):
    rid = store(core, "Soup", url="https://wp.test/recipes/soup")
    catalog.add_alias(core.conn, "https://wp.test/?p=123", rid)
    assert catalog.lookup(core.conn, "https://wp.test/?p=123")["id"] == rid


def test_time_filters_hide_unknown_unless_asked(core):
    store(core, "Quick", total_minutes=20, prep_minutes=5)
    store(core, "Slow", total_minutes=180, prep_minutes=30)
    store(core, "Unknown")
    assert titles(core, max_total=30) == ["Quick"]
    assert titles(core, max_total=30, include_unknown_time=True) == ["Quick", "Unknown"]
    assert titles(core, max_prep=10) == ["Quick"]
    assert titles(core) == ["Quick", "Slow", "Unknown"]


def test_equipment_require_and_exclude(core):
    store(core, "Fried", equipment=[det("air_fryer")])
    store(core, "Either", equipment=[det("food_processor", group=1), det("blender", group=1)])
    store(core, "Optional mixer", equipment=[det("stand_mixer", optional=True)])
    store(core, "Plain")
    assert titles(core, equipment=["air_fryer"]) == ["Fried"]
    assert titles(core, exclude_equipment=["air_fryer"]) == ["Either", "Optional mixer", "Plain"]
    # an alternative or an optional mention is not a requirement
    assert titles(core, exclude_equipment=["food_processor", "stand_mixer"]) == ["Either", "Fried", "Optional mixer", "Plain"]


def test_kitchen_hide(core):
    store(core, "Fried", equipment=[det("air_fryer")])
    store(core, "Either", equipment=[det("food_processor", group=1), det("blender", group=1)])
    store(core, "Listed unknown", equipment=[EquipmentHit(name="Spider", source="listed")])
    store(core, "Sheet pan", equipment=[det("sheet_pan")])          # basic: owned by default
    catalog.set_kitchen(core.conn, ["sheet_pan", "blender"])
    assert titles(core, kitchen="hide") == ["Either", "Listed unknown", "Sheet pan"]
    catalog.set_kitchen(core.conn, ["sheet_pan"])
    assert titles(core, kitchen="hide") == ["Listed unknown", "Sheet pan"]


def test_list_filters(core):
    store(core, "A", cuisine=["Thai"], diet=["Vegan", "Gluten-free"], rating=4.7, rating_count=30, servings=4)
    store(core, "B", cuisine=["Italian"], diet=["Vegan"], rating=3.9, rating_count=200, servings=8)
    assert titles(core, cuisine=["thai", "mexican"]) == ["A"]
    assert titles(core, diet=["vegan", "gluten-free"]) == ["A"]
    assert titles(core, min_rating=4.5) == ["A"]
    assert titles(core, min_reviews=100) == ["B"]
    assert titles(core, min_servings=6) == ["B"]


def test_full_text_search_covers_ingredients(core):
    store(core, "Green curry", ingredients=["coconut milk", "basil"])
    store(core, "Pasta", ingredients=["tomatoes"])
    assert titles(core, query="coconut") == ["Green curry"]
    assert titles(core, query="tomato") == ["Pasta"]


def test_hide_sent(core):
    a = store(core, "A")
    store(core, "B")
    host = add_host(core)
    core.conn.execute("INSERT INTO import(recipe_id, host_id, status, created_at, updated_at) VALUES (?, ?, 'sent', 'x', 'x')", (a, host))
    assert titles(core, hide_sent=True) == ["B"]


def test_paging_and_sort(core):
    for i, t in enumerate([40, 10, 30]):
        store(core, f"R{i}", total_minutes=t)
    rows, total = catalog.query(core.conn, RecipeFilters(sort="total_time", page=1, page_size=2))
    assert total == 3 and [r["total_minutes"] for r in rows] == [10, 30]


def test_relevance_puts_title_matches_first(core):
    # The site returned all three for "chicken thighs" (WordPress matches body
    # text); the one that only mentions chicken thighs in passing ranks last.
    ribs = store(core, "Grilled Beef Short Ribs", description="Pairs well with chicken thighs, too.")
    thighs = store(core, "Braised Chicken Thighs", description="Weeknight braise.")
    other = store(core, "Lemon Chicken", ingredients=["4 chicken thighs"])
    rows, _ = catalog.query(core.conn, RecipeFilters(query="chicken thighs"), only_ids={ribs, thighs, other})
    assert [r["title"] for r in rows] == ["Braised Chicken Thighs", "Lemon Chicken", "Grilled Beef Short Ribs"]
    # A recipe the site returned whose own text does not match is not shown,
    # and is counted so the page can say so.
    unrelated = store(core, "Green Bean Salad")
    rows, total = catalog.query(core.conn, RecipeFilters(query="chicken thighs"), only_ids={ribs, unrelated})
    assert "Green Bean Salad" not in [r["title"] for r in rows] and total == 3
    assert catalog.hidden_site_results(core.conn, "chicken thighs", {ribs, unrelated}) == {"WP Test Kitchen": 1}


def test_site_results_must_mention_the_search_in_the_recipe_itself(core):
    # Leite's WordPress search returned these for "cookie dough": it matches the
    # whole page, while the meatball recipe's only "dough" is in "sourdough".
    meatballs = store(core, "Lemony Chicken Piccata Meatballs", ingredients=["1 pound ground chicken"],
                      instructions=[{"text": "Serve the meatballs over thick slices of grilled sourdough bread."}])
    shortbread = store(core, "Scottish Shortbread", description="A buttery cookie.",
                       instructions=[{"text": "Press the dough into the pan."}])           # match via the steps
    rows, _ = catalog.query(core.conn, RecipeFilters(query="cookie dough"), only_ids={meatballs, shortbread})
    assert [r["title"] for r in rows] == ["Scottish Shortbread"]
    assert catalog.hidden_site_results(core.conn, "cookie dough", {meatballs, shortbread}) == {"WP Test Kitchen": 1}
    # editing a recipe keeps the index in step; a freshness touch does not need to
    core.conn.execute("UPDATE recipe SET instructions = ? WHERE id = ?", ('[{"text": "Roll the cookie dough."}]', meatballs))
    catalog.touch(core.conn, shortbread)
    rows, _ = catalog.query(core.conn, RecipeFilters(query="cookie dough"), only_ids={meatballs, shortbread})
    assert {r["title"] for r in rows} == {"Scottish Shortbread", "Lemony Chicken Piccata Meatballs"}


def test_equipment_is_rederived_when_detection_changes(core):
    from ladlarr import db
    from ladlarr.core import Core
    from ladlarr.extract import equipment

    rid = store(core, "Lemon Pasta", instructions=[{"text": "Grate zest into a large pot (like a Dutch oven)."}],
                equipment=[det("dutch_oven", "Dutch oven"),   # what an older detector stored
                           EquipmentHit(name="Large Pan", equipment_id="skillet", source="listed")])
    db.set_config(core.conn, "equipment_detection_version", equipment.DETECTION_VERSION - 1)
    Core(core.settings, conn=core.conn, site_client=core.site_client, host_client=core.host_client,
         definitions=core.definitions)                     # startup notices the old version
    hits = {h.equipment_id: h for h in catalog.equipment_for(core.conn, rid)}
    assert hits["skillet"].source == "listed" and hits["skillet"].name == "Large Pan"   # the site's list survives
    assert hits["dutch_oven"].optional and not hits["stockpot"].optional          # re-detected with today's rules
    assert db.get_config(core.conn, "equipment_detection_version") == equipment.DETECTION_VERSION
