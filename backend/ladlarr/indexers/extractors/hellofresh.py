"""HelloFresh: utensils, difficulty, allergens and tags from the page data.

HelloFresh's JSON-LD has no ``tool``, but every recipe page carries a
Next.js data blob (``__NEXT_DATA__``) whose recipe object lists the
utensils the recipe needs. Those count as *listed* equipment.

The same sitemap also lists HelloFresh's ready-to-eat meals ("refer to the
back of the packaging", two minutes in the microwave). They carry
``isReadyToEat: true`` and are not recipes, so the enricher drops them. So
are shop listings in the same sitemap (bundles, "add-on" desserts, side
swaps), which have no steps at all.
"""
from __future__ import annotations

import json
from typing import Any
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from ...extract.text import clean
from ...models import RecipeData


def _recipe_object(soup: BeautifulSoup) -> dict[str, Any] | None:
    script = soup.find("script", id="__NEXT_DATA__")
    if script is None:
        return None
    try:
        data = json.loads(script.string or script.get_text() or "")
    except ValueError:
        return None
    try:
        recipe = data["props"]["pageProps"]["ssrPayload"]["recipe"]
        if isinstance(recipe, dict):
            return recipe
    except (KeyError, TypeError):
        pass
    # Layout changed: fall back to the first object that looks like a recipe.
    stack: list[Any] = [data]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            if isinstance(node.get("utensils"), list) and "allergens" in node:
                return node
            stack.extend(node.values())
        elif isinstance(node, list):
            stack.extend(node)
    return None


def _names(items: Any) -> list[str]:
    out = []
    for item in items if isinstance(items, list) else []:
        name = clean(item.get("name") if isinstance(item, dict) else item)
        if name and name not in out:
            out.append(name)
    return out


def enrich(soup: BeautifulSoup, data: RecipeData) -> RecipeData | None:
    recipe = _recipe_object(soup)
    if recipe is None:
        return data
    if recipe.get("isReadyToEat") is True:
        return None
    if recipe.get("steps") == []:
        return None
    # Variant recipes ("[UPGRADE ...]") publish the image CDN's transform
    # prefix with no file on the end; that URL serves a 2-byte HTML page.
    if data.image_url and urlsplit(data.image_url).path.endswith("/"):
        data.image_url = None
        if data.jsonld:
            data.jsonld.pop("image", None)
    utensils = _names(recipe.get("utensils"))
    data.equipment_listed = list(dict.fromkeys([*data.equipment_listed, *utensils]))
    try:
        difficulty = int(recipe.get("difficulty"))
        if 1 <= difficulty <= 3:
            data.extras["difficulty"] = difficulty
    except (TypeError, ValueError):
        pass
    allergens = _names(recipe.get("allergens"))
    if allergens:
        data.extras["allergens"] = allergens
    tags = _names(recipe.get("tags"))
    if tags:
        data.extras["tags"] = tags
    return data
