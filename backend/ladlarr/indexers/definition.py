"""Indexer definitions: one small YAML file per site.

See docs/adding-an-indexer.md for the format. Definitions ship in
``indexers/definitions/`` and users can drop their own into
``<data dir>/definitions/``; a user file with the same id wins.
"""
from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator

from ..models import KNOWN_FIELDS

log = logging.getLogger("ladlarr.indexers")

BUILTIN_DIR = Path(__file__).parent / "definitions"


def _check_regex(value: str | None) -> str | None:
    if value is not None:
        re.compile(value)
    return value


class SearchConfig(BaseModel):
    # wordpress: the site's /wp-json search (only if robots.txt allows it)
    # catalog: match the query against recipe names from the sitemap
    strategy: Literal["wordpress", "catalog"]
    per_page: int = Field(20, ge=1, le=50)
    post_type: str = "posts"
    # Only links matching this are treated as recipes.
    url_pattern: str | None = None

    @field_validator("url_pattern")
    @classmethod
    def _regex(cls, value: str | None) -> str | None:
        return _check_regex(value)


class CatalogConfig(BaseModel):
    sitemaps: list[str] = Field(min_length=1)
    url_pattern: str
    # Named group "slug" pulls the recipe name out of the URL.
    slug_pattern: str = r"/(?P<slug>[^/]+?)/?$"
    refresh_hours: float = Field(24, ge=1)
    max_sitemaps: int = Field(200, ge=1, le=2000)

    @field_validator("url_pattern")
    @classmethod
    def _regex(cls, value: str) -> str:
        return _check_regex(value)

    @field_validator("slug_pattern")
    @classmethod
    def _has_slug(cls, value: str) -> str:
        if "slug" not in re.compile(value).groupindex:
            raise ValueError("slug_pattern needs a named group (?P<slug>...)")
        return value


class IndexerDefinition(BaseModel):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]*$")
    name: str
    description: str = ""
    base_url: str = Field(pattern=r"^https?://[^/]+$")
    language: str = "en"
    # Seconds between requests to this site. Users may raise it, not lower it.
    rate_limit_seconds: float = Field(2.0, ge=1.0)
    search: SearchConfig
    catalog: CatalogConfig | None = None
    # Name of a Python enricher in ladlarr.indexers.extractors, for site
    # data that is not in the JSON-LD.
    enricher: str | None = None
    # Fields the site supplies for most recipes...
    fields: list[str] = Field(default_factory=list)
    # ...and fields it supplies for only some (the UI says so).
    partial_fields: list[str] = Field(default_factory=list)
    extras: dict[str, str] = Field(default_factory=dict)  # extras.<key> -> label
    notes: str = ""

    @field_validator("fields", "partial_fields")
    @classmethod
    def _known_fields(cls, values: list[str]) -> list[str]:
        for value in values:
            if value not in KNOWN_FIELDS and not value.startswith("extras."):
                raise ValueError(f"unknown field {value!r}; known: {', '.join(KNOWN_FIELDS)} or extras.<name>")
        return values

    @model_validator(mode="after")
    def _consistent(self) -> "IndexerDefinition":
        if self.search.strategy == "catalog" and self.catalog is None:
            raise ValueError("search.strategy 'catalog' needs a catalog: section")
        if set(self.fields) & set(self.partial_fields):
            raise ValueError("a field cannot be in both fields and partial_fields")
        for value in [*self.fields, *self.partial_fields]:
            if value.startswith("extras.") and value[7:] not in self.extras:
                raise ValueError(f"{value} is declared but has no label under extras:")
        return self

    def field_label(self, key: str) -> str:
        if key.startswith("extras."):
            return self.extras.get(key[7:], key[7:])
        return KNOWN_FIELDS.get(key, key)


def load_file(path: Path) -> IndexerDefinition:
    with path.open(encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    definition = IndexerDefinition.model_validate(data)
    if definition.id != path.stem:
        raise ValueError(f"{path.name}: id {definition.id!r} must match the file name")
    return definition


def load_all(extra_dirs: list[Path] | None = None) -> dict[str, IndexerDefinition]:
    found: dict[str, IndexerDefinition] = {}
    for directory in [BUILTIN_DIR, *(extra_dirs or [])]:
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob("*.yml")):
            try:
                found[path.stem] = load_file(path)
            except Exception as exc:  # a broken user file must not take the app down
                log.error("Skipping indexer definition %s: %s", path, exc)
    return found
