"""Ingredient groups ("For the dough", "For the filling") from the page.

schema.org's ``recipeIngredient`` is a flat list, so the headings a site
puts in its ingredient list are lost in the JSON-LD. They are what lets a
part of a recipe carry its own ingredients, so they are read from the
page's markup for the recipe plugins and publishers that mark them up:

* WP Recipe Maker (most WordPress food sites)
* Tasty Recipes (WordPress)
* Condé Nast's recipe pages (Bon Appétit, Epicurious)
* King Arthur Baking

When the number of lines matches the JSON-LD list, the JSON-LD wording is
kept and only the grouping is taken from the page, so a grouped line reads
exactly like the same line in the flat list.
"""
from __future__ import annotations

import re
from typing import Callable

from bs4 import BeautifulSoup, Tag

from ..models import IngredientGroup
from .text import clean

_FOR_THE = re.compile(r"^\s*for\s+(?:the\s+)?", re.I)


def _text(el: Tag) -> str:
    return clean(el.get_text(" "))


def _group_name(text: str | None) -> str | None:
    text = clean(text).rstrip(":").strip()
    return text or None


def _wprm(soup: BeautifulSoup) -> list[IngredientGroup]:
    out = []
    for group in soup.select(".wprm-recipe-ingredient-group"):
        name = group.select_one(".wprm-recipe-group-name")
        items = [_text(li) for li in group.select("li.wprm-recipe-ingredient")]
        out.append(IngredientGroup(name=_group_name(_text(name)) if name else None, items=[i for i in items if i]))
    return out


def _tasty(soup: BeautifulSoup) -> list[IngredientGroup]:
    body = soup.select_one(".tasty-recipes-ingredients-body, .tasty-recipes-ingredients")
    if body is None:
        return []
    return _headed_lists(body, lambda el: el.name in ("h3", "h4", "h5", "p") and el.find("li") is None and not el.find_parent("li"))


def _conde_nast(soup: BeautifulSoup) -> list[IngredientGroup]:
    box = soup.find(attrs={"data-testid": "IngredientList"})
    if box is None:
        return []
    out: list[IngredientGroup] = []
    current: IngredientGroup | None = None
    amount = ""
    for el in box.find_all(True):
        classes = " ".join(el.get("class") or [])
        if el.name in ("h3", "h4"):
            current = IngredientGroup(name=_group_name(_text(el)))
            out.append(current)
        elif "Amount" in classes:
            amount = _text(el)
        elif "Description" in classes:
            if current is None:
                current = IngredientGroup()
                out.append(current)
            current.items.append(clean(f"{amount} {_text(el)}"))
            amount = ""
    return out


def _king_arthur(soup: BeautifulSoup) -> list[IngredientGroup]:
    out = []
    for section in soup.select(".ingredient-section"):
        head = section.find(["p", "h3", "h4"], recursive=False)
        items = [_text(li) for li in section.select("li")]
        out.append(IngredientGroup(name=_group_name(_text(head)) if head else None, items=[i for i in items if i]))
    return out


def _headed_lists(root: Tag, is_heading: Callable[[Tag], bool]) -> list[IngredientGroup]:
    out: list[IngredientGroup] = []
    current: IngredientGroup | None = None
    for el in root.find_all(True):
        if el.name == "li":
            if current is None:
                current = IngredientGroup()
                out.append(current)
            text = _text(el)
            if text:
                current.items.append(text)
        elif is_heading(el):
            name = _group_name(_text(el))
            if name:
                current = IngredientGroup(name=name)
                out.append(current)
    return out


READERS = (_wprm, _tasty, _conde_nast, _king_arthur)


def ingredient_groups(soup: BeautifulSoup, flat: list[str]) -> list[IngredientGroup]:
    """The page's named ingredient groups, or [] when it has none (an
    ungrouped list, or markup Ladlarr does not know)."""
    for reader in READERS:
        groups = [g for g in reader(soup) if g.items]
        if not any(g.name for g in groups):
            continue
        count = sum(len(g.items) for g in groups)
        if count == len(flat):
            # Same lines, same order: keep the JSON-LD's wording.
            it = iter(flat)
            groups = [IngredientGroup(name=g.name, items=[next(it) for _ in g.items]) for g in groups]
        return groups
    return []


def group_key(name: str | None) -> str:
    """'For the sweet cookie dough:' -> 'sweet cookie dough'."""
    return _FOR_THE.sub("", clean(name or "")).rstrip(":").strip().lower()
