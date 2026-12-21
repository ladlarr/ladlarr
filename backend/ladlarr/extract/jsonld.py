"""schema.org Recipe JSON-LD -> RecipeData.

Every value is read from what the site published. Where a property is
missing the field stays empty: total time is never computed from prep +
cook (a site's total often includes resting or marinating), and a bare
number with no unit is not assumed to be minutes.
"""
from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from ..models import Instruction, RecipeData
from .durations import iso_minutes, unreadable_text
from .text import as_list, clean, clean_or_none, first_int, str_list

DIETS = {
    "DiabeticDiet": "Diabetic",
    "GlutenFreeDiet": "Gluten-free",
    "HalalDiet": "Halal",
    "HinduDiet": "Hindu",
    "KosherDiet": "Kosher",
    "LowCalorieDiet": "Low-calorie",
    "LowFatDiet": "Low-fat",
    "LowLactoseDiet": "Low-lactose",
    "LowSaltDiet": "Low-salt",
    "VeganDiet": "Vegan",
    "VegetarianDiet": "Vegetarian",
}

# Paywalled text that is removed before anything is stored.
PAYWALLED_KEYS = ("recipeIngredient", "ingredients", "recipeInstructions", "articleBody", "text")


def _types(node: dict[str, Any]) -> list[str]:
    return [str(t).split(":")[-1].split("/")[-1] for t in as_list(node.get("@type"))]


def _load(raw: str) -> Any:
    raw = raw.strip()
    if raw.startswith("<!--"):
        raw = raw.strip("<!->").strip()
    try:
        return json.loads(raw)
    except ValueError:
        # Unescaped control characters inside strings are the common breakage.
        try:
            return json.loads(re.sub(r"[\x00-\x1f]", " ", raw))
        except ValueError:
            return None


def find_recipe(soup: BeautifulSoup) -> dict[str, Any] | None:
    """The page's Recipe node, with ``{"@id": ...}`` references (author,
    image, publisher) replaced by the nodes they point at — WordPress SEO
    plugins put the author's name on a Person node elsewhere in the graph."""
    for script in soup.find_all("script", attrs={"type": re.compile(r"ld\+json", re.I)}):
        data = _load(script.string or script.get_text() or "")
        by_id: dict[str, dict[str, Any]] = {}
        recipe: dict[str, Any] | None = None
        stack: list[Any] = [data]
        while stack:
            node = stack.pop(0)
            if isinstance(node, list):
                stack.extend(node)
            elif isinstance(node, dict):
                if isinstance(node.get("@id"), str) and len(node) > 1:
                    by_id.setdefault(node["@id"], node)
                if recipe is None and "Recipe" in _types(node):
                    recipe = node
                for value in node.values():
                    if isinstance(value, (list, dict)):
                        stack.append(value)
        if recipe is not None:
            return _resolve(recipe, by_id)
    return None


def _resolve(node: dict[str, Any], by_id: dict[str, dict[str, Any]]) -> dict[str, Any]:
    def deref(value: Any) -> Any:
        if isinstance(value, dict) and set(value) <= {"@id", "@type"} and value.get("@id") in by_id:
            return by_id[value["@id"]]
        if isinstance(value, list):
            return [deref(v) for v in value]
        return value

    return {k: deref(v) if k in ("author", "image", "publisher", "video") else v for k, v in node.items()}


def canonical_url(soup: BeautifulSoup, fetched_url: str) -> str:
    link = soup.find("link", rel=lambda v: v and "canonical" in (v if isinstance(v, list) else [v]))
    href = link.get("href") if link else None
    if href:
        absolute = urljoin(fetched_url, href)
        if urlsplit(absolute).netloc.lower() == urlsplit(fetched_url).netloc.lower():
            return absolute
    return fetched_url


def _image(value: Any, base: str) -> str | None:
    for item in as_list(value):
        if isinstance(item, dict):
            item = item.get("url") or item.get("contentUrl") or item.get("@id")
        if isinstance(item, str) and item.strip():
            return urljoin(base, item.strip())
    return None


def _author(value: Any) -> str | None:
    names = []
    for item in as_list(value):
        name = item.get("name") if isinstance(item, dict) else item
        name = clean(name)
        if name and name not in names:
            names.append(name)
    return ", ".join(names) or None


def _instructions(value: Any) -> list[Instruction]:
    out: list[Instruction] = []

    def walk(node: Any, section: str | None) -> None:
        if node is None:
            return
        if isinstance(node, str):
            # A single string block: split on line breaks / numbered steps.
            for piece in re.split(r"\n+|<br\s*/?>|</p>|</li>", node):
                text = clean(piece)
                if text:
                    out.append(Instruction(text=text, section=section))
            return
        if isinstance(node, list):
            for item in node:
                walk(item, section)
            return
        if isinstance(node, dict):
            types = _types(node)
            if "HowToSection" in types:
                name = clean(node.get("name")) or section
                walk(node.get("itemListElement"), name)
                return
            if "ItemList" in types and node.get("itemListElement") is not None:
                walk(node.get("itemListElement"), section)
                return
            text = clean(node.get("text") or node.get("name") or node.get("description"))
            if text:
                out.append(Instruction(text=text, section=section))
            elif node.get("itemListElement") is not None:
                walk(node.get("itemListElement"), section)

    walk(value, None)
    return out


def _yield(value: Any) -> tuple[str | None, int | None]:
    texts = [clean(v) for v in as_list(value) if clean(v)]
    if not texts:
        return None, None
    # Sites often give ["4", "4 servings"]: show the most descriptive form.
    display = max(texts, key=len)
    servings = None
    for text in texts:
        if re.fullmatch(r"\d+", text) or re.search(r"\b(serv|people|portion|person)", text, re.I):
            servings = first_int(text)
            break
    return display, servings


def _rating(value: Any) -> tuple[float | None, int | None]:
    if not isinstance(value, dict):
        return None, None
    try:
        rating = float(str(value.get("ratingValue")).replace(",", "."))
    except (TypeError, ValueError):
        rating = None
    count = None
    for key in ("ratingCount", "reviewCount"):
        try:
            count = int(float(str(value.get(key))))
            break
        except (TypeError, ValueError):
            continue
    if rating is not None and count == 0:
        rating = None  # "0 reviews, 5 stars" is a template default
    return rating, count


def _nutrition(value: Any) -> dict[str, str] | None:
    if not isinstance(value, dict):
        return None
    out = {k: clean(v) for k, v in value.items() if not k.startswith("@") and clean(v)}
    return out or None


def _diet(value: Any) -> list[str]:
    out = []
    for item in as_list(value):
        name = item.get("@id") if isinstance(item, dict) else item
        key = str(name or "").rstrip("/").split("/")[-1].split(":")[-1]
        label = DIETS.get(key) or clean(key)
        if label and label not in out:
            out.append(label)
    return out


def is_paywalled(node: dict[str, Any]) -> bool:
    value = node.get("isAccessibleForFree")
    return value is False or str(value).strip().lower() == "false"


def normalize(node: dict[str, Any], url: str) -> RecipeData:
    paywalled = is_paywalled(node)
    yield_text, servings = _yield(node.get("recipeYield") or node.get("yield"))
    rating, rating_count = _rating(node.get("aggregateRating"))
    total = iso_minutes(node.get("totalTime"))
    tools = [name for name in (clean(t.get("name") if isinstance(t, dict) else t) for t in as_list(node.get("tool"))) if name]

    time_text = {name: text for name, key in (("prep", "prepTime"), ("cook", "cookTime"), ("total", "totalTime"))
                 if (text := unreadable_text(clean(node.get(key)) if isinstance(node.get(key), str) else None))}
    stored = {k: v for k, v in node.items() if not (paywalled and k in PAYWALLED_KEYS)}
    return RecipeData(
        url=url,
        title=clean(node.get("name")) or clean(node.get("headline")) or url,
        description=clean_or_none(node.get("description")),
        author=_author(node.get("author")),
        image_url=_image(node.get("image") or node.get("thumbnailUrl"), url),
        prep_minutes=iso_minutes(node.get("prepTime")),
        cook_minutes=iso_minutes(node.get("cookTime")),
        total_minutes=total if total else None,  # a total of 0 is a template default
        time_text=time_text,
        yield_text=yield_text,
        servings=servings,
        cuisine=str_list(node.get("recipeCuisine")),
        category=str_list(node.get("recipeCategory")),
        diet=_diet(node.get("suitableForDiet")),
        keywords=str_list(node.get("keywords")),
        nutrition=_nutrition(node.get("nutrition")),
        rating=rating,
        rating_count=rating_count,
        ingredients=[] if paywalled else [t for t in (clean(i) for i in as_list(node.get("recipeIngredient") or node.get("ingredients"))) if t],
        instructions=[] if paywalled else _instructions(node.get("recipeInstructions")),
        equipment_listed=tools,
        published_at=clean_or_none(node.get("datePublished")),
        paywalled=paywalled,
        source="jsonld",
        jsonld=stored,
    )
