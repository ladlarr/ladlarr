import asyncio
from pathlib import Path

import pytest
from bs4 import BeautifulSoup
from pydantic import ValidationError

from ladlarr.indexers import parse_sitemap
from ladlarr.indexers.definition import BUILTIN_DIR, IndexerDefinition, load_all, load_file
from ladlarr.extract import extract
from ladlarr.indexers.extractors.hellofresh import enrich
from ladlarr.models import RecipeData

from conftest import indexer_id, recipe_page, wp_search

INDEX = """<?xml version="1.0"?><sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
<sitemap><loc>https://cat.test/sitemap-2026-12.xml</loc><lastmod>2026-12-19</lastmod></sitemap>
<sitemap><loc>https://cat.test/sitemap-2026-11.xml</loc><lastmod>2026-11-30</lastmod></sitemap>
</sitemapindex>"""
DEC = """<urlset><url><loc>https://cat.test/recipe/crispy-potatoes</loc><lastmod>2026-12-10</lastmod></url>
<url><loc>https://cat.test/recipe/syndicated-pie</loc></url>
<url><loc>https://cat.test/story/not-a-recipe</loc></url>
<url><loc><![CDATA[https://cat.test/recipe/beef-and-potato-stew]]></loc></url></urlset>"""
NOV = """<urlset><url><loc>https://cat.test/recipe/chicken-thighs</loc></url></urlset>"""


def test_parse_sitemap_handles_index_cdata_and_entities():
    assert parse_sitemap(INDEX) == (True, [("https://cat.test/sitemap-2026-12.xml", "2026-12-19"),
                                           ("https://cat.test/sitemap-2026-11.xml", "2026-11-30")])
    is_index, entries = parse_sitemap(DEC)
    assert not is_index and ("https://cat.test/recipe/beef-and-potato-stew", None) in entries
    assert parse_sitemap("<urlset><url><loc>https://x.test/a?b=1&amp;c=2</loc></url></urlset>")[1][0][0] == "https://x.test/a?b=1&c=2"


async def test_catalog_sync_filters_and_skips_unchanged_children(core, web):
    web.add("https://cat.test/sitemap.xml", INDEX)
    web.add("https://cat.test/sitemap-2026-12.xml", DEC)
    web.add("https://cat.test/sitemap-2026-11.xml", NOV)
    idx = core.indexer(indexer_id(core, "cattest"))
    result = await idx.sync_catalog()
    assert result["total"] == 3 and result["disallowed"] == 1        # robots-disallowed link never catalogued
    urls = {r["url"] for r in core.conn.execute("SELECT url FROM catalog_url")}
    assert "https://cat.test/story/not-a-recipe" not in urls and "https://cat.test/recipe/syndicated-pie" not in urls
    # second sync: children whose lastmod did not change are not fetched again
    before = web.count("https://cat.test/sitemap-2026-")
    await core.indexer(idx.id).sync_catalog()
    assert web.count("https://cat.test/sitemap-2026-") == before


async def test_concurrent_syncs_of_one_site_read_the_sitemaps_once(core, web):
    # A search, the scheduler and the Refresh button can all ask at once,
    # each through its own Indexer object.
    web.add("https://cat.test/sitemap.xml", INDEX)
    web.add("https://cat.test/sitemap-2026-12.xml", DEC)
    web.add("https://cat.test/sitemap-2026-11.xml", NOV)
    iid = indexer_id(core, "cattest")
    real_get = core.fetcher.get

    async def slow_get(*a, **kw):  # a real site takes time, so the syncs overlap
        await asyncio.sleep(0.01)
        return await real_get(*a, **kw)

    core.fetcher.get = slow_get
    indexers = [core.indexer(iid) for _ in range(3)]  # each holds the pre-sync row
    results = await asyncio.gather(*(i.sync_catalog() for i in indexers))
    assert sorted(r["skipped"] for r in results) == [0, 1, 1]
    assert web.count("https://cat.test/sitemap.xml") == 1
    assert web.count("https://cat.test/sitemap-2026-12.xml") == 1


async def test_catalog_search_matches_recipe_names(core, web):
    web.add("https://cat.test/sitemap.xml", INDEX)
    web.add("https://cat.test/sitemap-2026-12.xml", DEC)
    web.add("https://cat.test/sitemap-2026-11.xml", NOV)
    idx = core.indexer(indexer_id(core, "cattest"))
    found = await idx.search("potatoes")
    assert {c.url for c in found} == {"https://cat.test/recipe/crispy-potatoes", "https://cat.test/recipe/beef-and-potato-stew"}
    assert found[0].title in ("Crispy Potatoes", "Beef And Potato Stew")
    assert await idx.search("lasagna") == []


async def test_wordpress_search_filters_non_recipes_and_handles_last_page(core, web):
    web.add("https://wp.test/wp-json/wp/v2/posts?*", wp_search([
        {"link": "https://wp.test/recipes/soup", "title": {"rendered": "Soup &amp; Bread"}},
        {"link": "https://wp.test/essays/why-soup", "title": {"rendered": "Why soup"}},
    ]))
    idx = core.indexer(indexer_id(core, "wptest"))
    found = await idx.search("soup")
    assert [(c.url, c.title) for c in found] == [("https://wp.test/recipes/soup", "Soup & Bread")]
    sent = [r for r in web.requests if "/wp-json/" in str(r.url)][0]
    assert sent.url.params["search"] == "soup" and sent.url.params["per_page"] == "10"
    assert await idx.search("soup", page=2) == []


async def test_fetch_recipe_uses_enricher_and_detection(core, web):
    web.add("https://wp.test/recipes/soup", recipe_page("Soup", totalTime="PT30M",
                                                         steps=["Blend in a food processor or blender until smooth."]))
    data = await core.indexer(indexer_id(core, "wptest")).fetch_recipe("https://wp.test/recipes/soup")
    assert data.total_minutes == 30
    assert {h.equipment_id for h in data.equipment} == {"food_processor", "blender"}


def test_builtin_definitions_are_valid():
    defs = load_all()
    assert {"hellofresh", "bonappetit", "leitesculinaria"} <= set(defs)
    for d in defs.values():
        assert d.fields, d.id
        if d.search.strategy == "catalog":
            assert d.catalog is not None


@pytest.mark.parametrize("bad, message", [
    ({"fields": ["prep_time", "smell"]}, "unknown field"),
    ({"search": {"strategy": "catalog"}}, "needs a catalog"),
    ({"fields": ["extras.spice"]}, "has no label"),
    ({"rate_limit_seconds": 0.2}, "greater than or equal to 1"),
    ({"partial_fields": ["prep_time"], "fields": ["prep_time"]}, "both"),
])
def test_bad_definitions_are_rejected(bad, message):
    base = {"id": "x", "name": "X", "base_url": "https://x.test", "search": {"strategy": "wordpress"}, "fields": ["total_time"]}
    with pytest.raises(ValidationError, match=message):
        IndexerDefinition.model_validate({**base, **bad})


def test_slug_pattern_needs_named_group():
    with pytest.raises(ValidationError, match="named group"):
        IndexerDefinition.model_validate({"id": "x", "name": "X", "base_url": "https://x.test",
                                          "search": {"strategy": "catalog"},
                                          "catalog": {"sitemaps": ["https://x.test/s.xml"], "url_pattern": "x", "slug_pattern": "/(.+)$"}})


def test_definition_id_must_match_file(tmp_path: Path):
    (tmp_path / "other.yml").write_text((BUILTIN_DIR / "hellofresh.yml").read_text())
    with pytest.raises(ValueError, match="must match the file name"):
        load_file(tmp_path / "other.yml")


def test_broken_user_definition_does_not_break_loading(tmp_path: Path):
    (tmp_path / "broken.yml").write_text("id: broken\nname: [unclosed\n")
    assert "hellofresh" in load_all([tmp_path]) and "broken" not in load_all([tmp_path])


def test_hellofresh_enricher_reads_page_data():
    blob = ('{"props":{"pageProps":{"ssrPayload":{"recipe":{"utensils":[{"name":"Large Pan"},{"name":"Zester"}],'
            '"allergens":[{"name":"Milk"}],"difficulty":2,"tags":[{"name":"Calorie Smart"}]}}}}}')
    soup = BeautifulSoup(f'<script id="__NEXT_DATA__" type="application/json">{blob}</script>', "html.parser")
    data = enrich(soup, RecipeData(url="https://hf.test/r", title="Curry", equipment_listed=["Large Pan"]))
    assert data.equipment_listed == ["Large Pan", "Zester"]
    assert data.extras == {"difficulty": 2, "allergens": ["Milk"], "tags": ["Calorie Smart"]}
    # no page data: unchanged
    same = enrich(BeautifulSoup("<html></html>", "html.parser"), RecipeData(url="u", title="t"))
    assert same.equipment_listed == [] and same.extras == {}


def test_hellofresh_enricher_drops_an_image_url_with_no_file():
    blob = '{"props":{"pageProps":{"ssrPayload":{"recipe":{"utensils":[],"allergens":[]}}}}}'
    soup = BeautifulSoup(f'<script id="__NEXT_DATA__" type="application/json">{blob}</script>', "html.parser")
    prefix = "https://img.hellofresh.com/f_auto,fl_lossy,h_640,q_auto,w_1200/"
    data = enrich(soup, RecipeData(url="u", title="t", image_url=prefix, jsonld={"@type": "Recipe", "image": prefix}))
    assert data.image_url is None and "image" not in data.jsonld
    real = prefix + "hellofresh_s3/image/abc.jpg"
    assert enrich(soup, RecipeData(url="u", title="t", image_url=real)).image_url == real


def test_hellofresh_enricher_drops_ready_to_eat_meals():
    # Heat-and-eat meals share the recipe sitemap but are not recipes.
    blob = '{"props":{"pageProps":{"ssrPayload":{"recipe":{"isReadyToEat":true,"utensils":[],"allergens":[]}}}}}'
    soup = BeautifulSoup(f'<script id="__NEXT_DATA__" type="application/json">{blob}</script>', "html.parser")
    assert enrich(soup, RecipeData(url="https://hf.test/r", title="Tandoori Chicken")) is None
    page = f'''<html><head><script type="application/ld+json">{{"@type":"Recipe","name":"Tandoori Chicken",
        "totalTime":"PT2M","recipeInstructions":[{{"@type":"HowToStep","text":"Refer to the back of the packaging."}}]}}
        </script><script id="__NEXT_DATA__" type="application/json">{blob}</script></head></html>'''
    assert extract(page, "https://hf.test/r", site_name="HF", enrich=enrich) is None


def test_hellofresh_enricher_drops_shop_listings_with_no_steps():
    blob = '{"props":{"pageProps":{"ssrPayload":{"recipe":{"steps":[],"utensils":[],"allergens":[]}}}}}'
    soup = BeautifulSoup(f'<script id="__NEXT_DATA__" type="application/json">{blob}</script>', "html.parser")
    assert enrich(soup, RecipeData(url="u", title="7 Days of Breakfast Bundle")) is None
