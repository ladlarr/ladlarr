"""``ladlarr check-indexer``: does a definition's ``fields`` list tell the truth?

Samples real recipes from the site (politely, through the normal fetcher)
and compares which fields were actually present with what the definition
declares. Run it before contributing a definition.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field

from ..fetch import Blocked, FetchError
from ..models import RecipeData
from . import NOT_MODIFIED, Indexer

# A declared field must appear in at least this share of sampled recipes.
DECLARED_MIN = 0.5
# A partial field must appear at least sometimes.
PARTIAL_MIN = 0.1
# An undeclared field seen this often is worth declaring.
SUGGEST_MIN = 0.8


def present(data: RecipeData) -> set[str]:
    have = set()
    checks = {
        "prep_time": data.prep_minutes is not None,
        "cook_time": data.cook_minutes is not None,
        "total_time": data.total_minutes is not None,
        "yield": bool(data.yield_text),
        "cuisine": bool(data.cuisine),
        "category": bool(data.category),
        "diet": bool(data.diet),
        "keywords": bool(data.keywords),
        "nutrition": bool(data.nutrition),
        "rating": data.rating is not None,
        "author": bool(data.author),
        "image": bool(data.image_url),
        "published": bool(data.published_at),
        "equipment_listed": bool(data.equipment_listed),
    }
    have.update(k for k, ok in checks.items() if ok)
    have.update(f"extras.{k}" for k, v in data.extras.items() if v not in (None, "", [], {}))
    return have


@dataclass
class CheckReport:
    indexer: str
    sampled: list[str] = field(default_factory=list)
    recipes: int = 0
    not_recipe: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)
    paywalled: int = 0
    detected_equipment: int = 0

    def share(self, key: str) -> float:
        return self.counts.get(key, 0) / self.recipes if self.recipes else 0.0

    def problems(self, declared: list[str], partial: list[str]) -> tuple[list[str], list[str]]:
        failing = [k for k in declared if self.share(k) < DECLARED_MIN]
        failing += [k for k in partial if self.share(k) < PARTIAL_MIN]
        suggest = [k for k, n in self.counts.items()
                   if k not in declared and (self.share(k) >= SUGGEST_MIN or (k not in partial and self.share(k) >= PARTIAL_MIN))]
        return failing, sorted(suggest)


async def check(indexer: Indexer, sample: int = 8, query: str = "") -> CheckReport:
    report = CheckReport(indexer=indexer.definition.id)
    if indexer.definition.search.strategy == "catalog":
        if indexer.needs_sync():
            await indexer.sync_catalog()
        rows = indexer.conn.execute("SELECT url FROM catalog_url WHERE indexer_id = ?", (indexer.id,)).fetchall()
        urls = [r["url"] for r in random.sample(rows, min(sample, len(rows)))] if not query else [
            c.url for c in indexer.search_catalog(query, 1, sample)]
    else:
        urls = [c.url for c in await indexer.search(query or "chicken", 1, sample)]
    report.sampled = urls
    for url in urls:
        try:
            data = await indexer.fetch_recipe(url)
        except (Blocked, FetchError) as exc:
            report.errors.append(f"{url}: {exc}")
            continue
        if data is None or data is NOT_MODIFIED:
            report.not_recipe.append(url)
            continue
        report.recipes += 1
        report.paywalled += int(data.paywalled)
        report.detected_equipment += int(any(h.source == "detected" for h in data.equipment))
        for key in present(data):
            report.counts[key] = report.counts.get(key, 0) + 1
    return report
