"""Page -> RecipeData. The page itself is discarded by the caller."""
from __future__ import annotations

from typing import Callable

from bs4 import BeautifulSoup

from ..models import RecipeData
from . import equipment, fallback, jsonld
from .groups import ingredient_groups

# A site-specific hook: (soup, recipe) -> recipe, or None when the page turns
# out not to be a recipe you could cook (a ready-made meal, a shop add-on).
Enricher = Callable[[BeautifulSoup, RecipeData], "RecipeData | None"]


def extract(html: str, url: str, *, site_name: str, enrich: Enricher | None = None) -> RecipeData | None:
    soup = BeautifulSoup(html, "html.parser")
    canonical = jsonld.canonical_url(soup, url)
    node = jsonld.find_recipe(soup)
    data = jsonld.normalize(node, canonical) if node else fallback.scrape(html, canonical)
    if data is None:
        return None
    # JSON-LD flattens "For the dough" / "For the filling"; the page keeps them.
    data.ingredient_groups = [] if data.paywalled else ingredient_groups(soup, data.ingredients)
    if enrich is not None:
        data = enrich(soup, data)
        if data is None:
            return None
    data.equipment = equipment.combine(
        data.equipment_listed, data.title, [step.text for step in data.instructions], site_name
    )
    return data
