import json

from bs4 import BeautifulSoup

from ladlarr.extract import extract
from ladlarr.extract.durations import human, iso_minutes
from ladlarr.extract.jsonld import find_recipe, normalize


def page(ld, extra=""):
    return f'<html><head><script type="application/ld+json">{json.dumps(ld)}</script>{extra}</head><body></body></html>'


def test_iso_minutes():
    assert iso_minutes("PT1H30M") == 90
    assert iso_minutes("PT155M") == 155
    assert iso_minutes("P0DT0H25M") == 25
    assert iso_minutes("PT0.5H") == 30
    assert iso_minutes("pt20m") == 20
    assert iso_minutes("PT30S") == 0 + 1 - 1 or iso_minutes("PT30S") == 0  # rounds to 0 or 1, never None
    # never guess: a bare number has no unit, junk is junk
    assert iso_minutes(30) is None
    assert iso_minutes("30") is None
    # plain English with units is stated data, not a guess
    assert iso_minutes("30 minutes") == 30
    assert iso_minutes("1 hour 45 minutes") == 105
    assert iso_minutes("2 hours") == 120
    # extra conditions or ranges are not read
    assert iso_minutes("2 hours (plus 6 hours for chilling and 2 hours for resting)") is None
    assert iso_minutes("30-40 minutes") is None
    assert iso_minutes("PT") is None
    assert iso_minutes(None) is None


def test_human():
    assert human(70) == "1 hour 10 minutes"
    assert human(60) == "1 hour"
    assert human(5) == "5 minutes"
    assert human(None) is None and human(0) is None


GRAPH = {
    "@context": "https://schema.org",
    "@graph": [
        {"@type": "WebPage", "name": "ignored"},
        {
            "@type": ["Recipe", "NewsArticle"],
            "name": "Crispy &amp; Cheesy Potatoes",
            "description": "<p>Very good.</p>",
            "author": [{"@type": "Person", "name": "Ada"}, {"name": "Grace"}],
            "image": [{"url": "/img/a.jpg"}, "https://cdn.example/b.jpg"],
            "prepTime": "PT20M",
            "cookTime": "PT0M",
            "totalTime": "PT0M",
            "recipeYield": ["4", "4 servings"],
            "recipeCuisine": "Italian, American",
            "recipeCategory": ["Side Dish", "side dish"],
            "suitableForDiet": ["https://schema.org/VegetarianDiet", "GlutenFreeDiet"],
            "keywords": "potato, cheese",
            "nutrition": {"@type": "NutritionInformation", "calories": "300 kcal", "fatContent": ""},
            "aggregateRating": {"ratingValue": "4.8", "ratingCount": "120"},
            "recipeIngredient": ["1 kg potatoes", " ", "100 g cheese"],
            "recipeInstructions": [
                {"@type": "HowToSection", "name": "Prep", "itemListElement": [
                    {"@type": "HowToStep", "text": "Slice the potatoes on a mandoline."}]},
                {"@type": "HowToStep", "text": "Bake in a <b>baking dish</b>."},
            ],
            "tool": [{"@type": "HowToTool", "name": "Mandoline"}, "Oven mitts"],
        },
    ],
}


def test_normalize_reads_every_field_and_guesses_none():
    node = find_recipe(BeautifulSoup(page(GRAPH), "html.parser"))
    r = normalize(node, "https://example.com/potatoes")
    assert r.title == "Crispy & Cheesy Potatoes"
    assert r.description == "Very good."
    assert r.author == "Ada, Grace"
    assert r.image_url == "https://example.com/img/a.jpg"
    assert r.prep_minutes == 20
    assert r.cook_minutes == 0            # a real "no cooking" value is kept
    assert r.total_minutes is None        # 0 total is a template default, not data
    assert r.yield_text == "4 servings" and r.servings == 4
    assert r.cuisine == ["Italian", "American"]
    assert r.category == ["Side Dish"]
    assert r.diet == ["Vegetarian", "Gluten-free"]
    assert r.nutrition == {"calories": "300 kcal"}
    assert (r.rating, r.rating_count) == (4.8, 120)
    assert r.ingredients == ["1 kg potatoes", "100 g cheese"]
    assert [(s.section, s.text) for s in r.instructions] == [
        ("Prep", "Slice the potatoes on a mandoline."), (None, "Bake in a baking dish.")]
    assert r.equipment_listed == ["Mandoline", "Oven mitts"]
    assert not r.paywalled


def test_total_not_computed_from_prep_plus_cook():
    r = normalize({"@type": "Recipe", "name": "x", "prepTime": "PT10M", "cookTime": "PT20M"}, "https://e.x/")
    assert r.total_minutes is None


def test_paywalled_text_is_not_stored():
    ld = {"@type": "Recipe", "name": "Tagine", "isAccessibleForFree": "False", "totalTime": "PT90M",
          "recipeIngredient": ["secret"], "recipeInstructions": [{"@type": "HowToStep", "text": "secret"}],
          "tool": [{"@type": "HowToTool", "name": "Dutch Ovens"}]}
    r = normalize(ld, "https://e.x/t")
    assert r.paywalled and r.ingredients == [] and r.instructions == []
    assert "recipeIngredient" not in r.jsonld and "recipeInstructions" not in r.jsonld
    assert r.total_minutes == 90 and r.equipment_listed == ["Dutch Ovens"]


def test_string_instructions_and_zero_review_rating():
    r = normalize({"@type": "Recipe", "name": "x", "recipeInstructions": "Mix.\nBake.",
                   "aggregateRating": {"ratingValue": 5, "reviewCount": 0}}, "https://e.x/")
    assert [s.text for s in r.instructions] == ["Mix.", "Bake."]
    assert r.rating is None and r.rating_count == 0


def test_extract_end_to_end_with_canonical_and_equipment():
    html = page(GRAPH, '<link rel="canonical" href="https://example.com/potatoes/">')
    r = extract(html, "https://example.com/potatoes?utm_source=x", site_name="Example")
    assert r.url == "https://example.com/potatoes/"
    by = {h.name: h for h in r.equipment}
    assert by["Mandoline"].source == "listed" and by["Mandoline"].equipment_id == "mandoline"
    assert by["Oven mitts"].equipment_id is None          # listed, not in the vocabulary
    assert by["Baking dish"].source == "detected"          # matched in the steps
    assert "Mandoline" in by and not any(h.source == "detected" and h.equipment_id == "mandoline" for h in r.equipment)


def test_extract_returns_none_without_recipe():
    assert extract("<html><body>hello</body></html>", "https://e.x/", site_name="E") is None


def test_canonical_on_other_host_is_ignored():
    html = page({"@type": "Recipe", "name": "x"}, '<link rel="canonical" href="https://evil.example/x">')
    assert extract(html, "https://good.example/x", site_name="G").url == "https://good.example/x"


def test_unreadable_time_text_is_kept_not_guessed():
    r = normalize({"@type": "Recipe", "name": "Rib roast", "cookTime": "50 minutes",
                   "totalTime": "2 hours (plus 6 hours for chilling and 2 hours for resting)"}, "https://e.x/")
    assert r.cook_minutes == 50 and r.total_minutes is None
    assert r.time_text == {"total": "2 hours (plus 6 hours for chilling and 2 hours for resting)"}


def test_author_reference_is_resolved_from_graph():
    ld = {"@graph": [
        {"@type": "Person", "@id": "https://s.x/#/person/1", "name": "David Leite"},
        {"@type": "Recipe", "name": "Soup", "author": {"@id": "https://s.x/#/person/1"},
         "image": {"@id": "https://s.x/#img"}},
        {"@type": "ImageObject", "@id": "https://s.x/#img", "url": "https://s.x/soup.jpg"},
    ]}
    r = normalize(find_recipe(BeautifulSoup(page(ld), "html.parser")), "https://s.x/soup")
    assert r.author == "David Leite" and r.image_url == "https://s.x/soup.jpg"


def test_placeholder_labels_are_dropped():
    from ladlarr.extract.text import str_list
    assert str_list("0") == [] and str_list(["Thai", "0", " - "]) == ["Thai"]
    assert str_list("Crème brûlée, 30-minute meals") == ["Crème brûlée", "30-minute meals"]
