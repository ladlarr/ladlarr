"""The recipe shape every indexer produces and every host consumes."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

# Field keys an indexer may declare in its definition's ``fields`` list. The
# search UI offers a filter only when a selected indexer declares the field.
# Site-specific fields are declared as ``extras.<name>``.
KNOWN_FIELDS: dict[str, str] = {
    "prep_time": "Prep time",
    "cook_time": "Cook time",
    "total_time": "Total time",
    "yield": "Yield / servings",
    "cuisine": "Cuisine",
    "category": "Category",
    "diet": "Diet",
    "keywords": "Keywords",
    "nutrition": "Nutrition",
    "rating": "Rating and review count",
    "author": "Author",
    "image": "Photo",
    "published": "Published date",
    "equipment_listed": "Equipment (listed by the site)",
}


class Instruction(BaseModel):
    text: str
    section: str | None = None


class EquipmentHit(BaseModel):
    name: str
    equipment_id: str | None = None
    source: Literal["listed", "detected"]
    optional: bool = False
    alt_group: int | None = None
    # The sentence a detected item was matched in, or "listed by <site>".
    evidence: str | None = None


class IngredientGroup(BaseModel):
    """One heading of a site's ingredient list ("For the ragù") and the
    lines under it. JSON-LD flattens these, so they are read from the page."""
    name: str | None = None
    items: list[str] = Field(default_factory=list)


class TimeHint(BaseModel):
    """A duration found in a step: ("simmer", "2–3 hr", 180)."""
    verb: str | None = None
    text: str
    # What this hint adds to the estimate; None when it is not counted
    # ("refrigerate for up to 3 days" is storage, not making time).
    minutes: int | None = None


class Component(BaseModel):
    """A part of a recipe you could make on its own: the ragù in a
    lasagna, the cookie dough in a pie — or a whole recipe that is itself
    a base (a pie crust, a stock)."""
    key: str
    name: str
    kind: Literal["section", "recipe"]
    headings: list[str] = Field(default_factory=list)
    steps: list[str] = Field(default_factory=list)
    ingredients: list[str] = Field(default_factory=list)
    # site: the page's own ingredient group; detected: matched from the
    # steps by Ladlarr; none: nothing could be matched.
    ingredients_source: Literal["site", "detected", "none"] = "none"
    times: list[TimeHint] = Field(default_factory=list)
    est_minutes: int | None = None
    # site: the recipe's published total (whole-recipe components only);
    # estimated: the sum of the step times.
    time_source: Literal["site", "estimated"] | None = None
    equipment: list[EquipmentHit] = Field(default_factory=list)


class RecipeData(BaseModel):
    url: str
    title: str
    description: str | None = None
    author: str | None = None
    image_url: str | None = None
    prep_minutes: int | None = None
    cook_minutes: int | None = None
    total_minutes: int | None = None
    # The site's wording for a time it published but not as a readable
    # duration, e.g. {"total": "2 hours (plus 6 hours for chilling)"}.
    time_text: dict[str, str] = Field(default_factory=dict)
    yield_text: str | None = None
    servings: int | None = None
    cuisine: list[str] = Field(default_factory=list)
    category: list[str] = Field(default_factory=list)
    diet: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    nutrition: dict[str, str] | None = None
    rating: float | None = None
    rating_count: int | None = None
    ingredients: list[str] = Field(default_factory=list)
    # None: the page was not read for groups (stored before they existed).
    ingredient_groups: list[IngredientGroup] | None = None
    instructions: list[Instruction] = Field(default_factory=list)
    equipment_listed: list[str] = Field(default_factory=list)
    equipment: list[EquipmentHit] = Field(default_factory=list)
    extras: dict[str, Any] = Field(default_factory=dict)
    published_at: str | None = None
    paywalled: bool = False
    source: Literal["jsonld", "scraper"] = "jsonld"
    # The schema.org Recipe object as published (minus any paywalled text).
    # Hosts that can import schema.org directly (Mealie) are given this.
    jsonld: dict[str, Any] | None = None
