"""recipe-scrapers, for pages with no usable JSON-LD.

recipe-scrapers also reads microdata and RDFa (through extruct) and has
hand-written scrapers for many sites, so it catches pages the JSON-LD
reader cannot. Used only when JSON-LD is missing.
"""
from __future__ import annotations

import logging
from typing import Any, Callable

from ..models import Instruction, RecipeData
from .text import clean, clean_or_none, first_int, str_list

log = logging.getLogger("ladlarr.extract")


def _try(fn: Callable[[], Any]) -> Any:
    try:
        value = fn()
    except Exception:  # recipe-scrapers raises many types for "not provided"
        return None
    return value if value not in ("", [], {}) else None


def scrape(html: str, url: str) -> RecipeData | None:
    try:
        from recipe_scrapers import scrape_html
    except ImportError:  # pragma: no cover
        return None
    try:
        scraper = scrape_html(html, org_url=url, supported_only=False)
    except Exception as exc:
        log.debug("recipe-scrapers could not read %s: %s", url, exc)
        return None

    title = clean(_try(scraper.title))
    ingredients = [clean(i) for i in (_try(scraper.ingredients) or []) if clean(i)]
    steps = [clean(s) for s in (_try(scraper.instructions_list) or []) if clean(s)]
    if not title or not (ingredients or steps):
        return None

    def minutes(name: str) -> int | None:
        value = _try(getattr(scraper, name))
        return int(value) if isinstance(value, (int, float)) and value > 0 else None

    yields = clean_or_none(_try(scraper.yields))
    rating = _try(scraper.ratings)
    rating_count = _try(scraper.ratings_count) if hasattr(scraper, "ratings_count") else None
    data = RecipeData(
        url=url,
        title=title,
        description=clean_or_none(_try(scraper.description)),
        author=clean_or_none(_try(scraper.author)),
        image_url=_try(scraper.image),
        prep_minutes=minutes("prep_time"),
        cook_minutes=minutes("cook_time"),
        total_minutes=minutes("total_time"),
        yield_text=yields,
        servings=first_int(yields) if yields and "serving" in yields.lower() else None,
        cuisine=str_list(_try(scraper.cuisine)),
        category=str_list(_try(scraper.category)),
        keywords=str_list(_try(scraper.keywords)),
        nutrition={k: clean(v) for k, v in (_try(scraper.nutrients) or {}).items() if clean(v)} or None,
        rating=float(rating) if isinstance(rating, (int, float)) and rating > 0 else None,
        rating_count=int(rating_count) if isinstance(rating_count, (int, float)) else None,
        ingredients=ingredients,
        instructions=[Instruction(text=s) for s in steps],
        equipment_listed=[clean(e) for e in (_try(scraper.equipment) or []) if clean(e)],
        source="scraper",
    )
    data.jsonld = to_jsonld(data)
    return data


def to_jsonld(data: RecipeData) -> dict[str, Any]:
    """A schema.org Recipe built from scraped fields, so hosts that import
    JSON-LD can take a scraped recipe the same way."""
    def iso(minutes: int | None) -> str | None:
        return f"PT{minutes}M" if minutes else None

    ld: dict[str, Any] = {
        "@context": "https://schema.org",
        "@type": "Recipe",
        "name": data.title,
        "url": data.url,
        "description": data.description,
        "image": data.image_url,
        "author": {"@type": "Person", "name": data.author} if data.author else None,
        "prepTime": iso(data.prep_minutes),
        "cookTime": iso(data.cook_minutes),
        "totalTime": iso(data.total_minutes),
        "recipeYield": data.yield_text,
        "recipeCuisine": data.cuisine or None,
        "recipeCategory": data.category or None,
        "keywords": ", ".join(data.keywords) or None,
        "recipeIngredient": data.ingredients or None,
        "recipeInstructions": [{"@type": "HowToStep", "text": s.text} for s in data.instructions] or None,
        "tool": data.equipment_listed or None,
    }
    if data.nutrition:
        ld["nutrition"] = {"@type": "NutritionInformation", **data.nutrition}
    return {k: v for k, v in ld.items() if v is not None}
