"""Indexers: how Ladlarr finds recipe links on a site and reads them.

An indexer is a definition (YAML) plus a row in the ``indexer`` table (the
user's enabled/rate-limit settings). Two search strategies exist:

* ``wordpress`` asks the site's own search API for links.
* ``catalog`` keeps the site's sitemap as a local list of recipe links and
  matches the query against the recipe names in those URLs. Used where
  robots.txt disallows the site's search.

Either way, a matching link is then fetched (politely, through
:class:`ladlarr.fetch.Fetcher`) and its structured data stored.
"""
from __future__ import annotations

import asyncio
import html
import json
import logging
import re
import sqlite3
import time
from dataclasses import dataclass
from urllib.parse import urlencode

from .. import db
from ..extract import extract
from ..extract.text import clean
from ..fetch import Fetcher, FetchError
from ..models import RecipeData
from .definition import IndexerDefinition
from .extractors import ENRICHERS

log = logging.getLogger("ladlarr.indexers")

_BLOCK = re.compile(r"<(url|sitemap)\b[^>]*>(.*?)</\1\s*>", re.S | re.I)
_LOC = re.compile(r"<loc>\s*(?:<!\[CDATA\[)?\s*(.*?)\s*(?:\]\]>)?\s*</loc>", re.S | re.I)
_LASTMOD = re.compile(r"<lastmod>\s*(.*?)\s*</lastmod>", re.S | re.I)
CHILD_RECHECK_DAYS = 7
NOT_MODIFIED = object()


@dataclass
class Candidate:
    url: str
    title: str | None = None
    published: str | None = None


def fts_query(text: str) -> str | None:
    """User text -> a safe FTS5 prefix query. Plurals are trimmed so
    "potatoes" finds "potato" (prefix matching covers the reverse)."""
    terms = []
    for token in re.findall(r"[^\W_]+", text.lower()):
        if len(token) > 4 and token.endswith("ies"):
            token = token[:-3]                      # berries -> berr*  (berry, berries)
        elif len(token) > 4 and (token.endswith("oes") or token.endswith(("ches", "shes", "xes", "zes", "sses"))):
            token = token[:-2]                      # potatoes -> potato*, peaches -> peach*
        elif len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
            token = token[:-1]                      # noodles -> noodle*
        terms.append(f'"{token}"*')
    return " ".join(terms) or None


def parse_sitemap(xml: str) -> tuple[bool, list[tuple[str, str | None]]]:
    """(is_index, [(loc, lastmod)]). Regex rather than an XML parser: a
    sitemap is untrusted input and only two tags matter."""
    entries = []
    is_index = bool(re.search(r"<sitemapindex\b", xml, re.I))
    for _, body in _BLOCK.findall(xml):
        loc = _LOC.search(body)
        if not loc:
            continue
        lastmod = _LASTMOD.search(body)
        entries.append((html.unescape(loc.group(1)).strip(), lastmod.group(1).strip() if lastmod else None))
    return is_index, entries


class Indexer:
    def __init__(self, definition: IndexerDefinition, row: sqlite3.Row, fetcher: Fetcher, conn: sqlite3.Connection,
                 sync_lock: asyncio.Lock | None = None):
        self.definition = definition
        # Shared by every Indexer object for this site (Core hands out one per
        # id), so a search, the scheduler and the Refresh button never read
        # the same sitemaps at the same time.
        self.sync_lock = sync_lock or asyncio.Lock()
        self.id: int = row["id"]
        self.row = row
        self.fetcher = fetcher
        self.conn = conn
        self.enricher = ENRICHERS.get(definition.enricher) if definition.enricher else None
        if definition.enricher and self.enricher is None:
            log.warning("%s: enricher %r does not exist; ignoring", definition.id, definition.enricher)

    @property
    def name(self) -> str:
        return self.definition.name

    @property
    def rate(self) -> float:
        return max(self.definition.rate_limit_seconds, self.row["rate_limit_seconds"] or 0.0)

    # ------------------------------------------------------------ search

    async def search(self, query: str, page: int = 1, limit: int | None = None) -> list[Candidate]:
        limit = limit or self.definition.search.per_page
        if self.definition.search.strategy == "wordpress":
            return await self._search_wordpress(query, page, limit)
        if self.needs_sync():
            await self.sync_catalog()
        return self.search_catalog(query, page, limit)

    async def _search_wordpress(self, query: str, page: int, limit: int) -> list[Candidate]:
        cfg = self.definition.search
        params = {"per_page": limit, "page": page, "_fields": "link,title,date"}
        if query.strip():
            params["search"] = query.strip()
        url = f"{self.definition.base_url}/wp-json/wp/v2/{cfg.post_type}?{urlencode(params)}"
        try:
            result = await self.fetcher.get(url, rate_limit=self.rate, accept="application/json")
        except FetchError as exc:
            if exc.status == 400:  # WordPress answers 400 past the last page
                return []
            raise
        try:
            items = json.loads(result.text) if result else []
        except ValueError as exc:
            raise FetchError(url, "search did not return JSON") from exc
        pattern = re.compile(cfg.url_pattern) if cfg.url_pattern else None
        out = []
        for item in items if isinstance(items, list) else []:
            link = item.get("link") if isinstance(item, dict) else None
            if not link or (pattern and not pattern.search(link)):
                continue
            title = item.get("title")
            out.append(Candidate(link, clean(title.get("rendered") if isinstance(title, dict) else title) or None, item.get("date")))
        return out

    def search_catalog(self, query: str, page: int, limit: int) -> list[Candidate]:
        offset = (max(page, 1) - 1) * limit
        match = fts_query(query)
        if match:
            rows = self.conn.execute(
                "SELECT c.url, c.slug_text, c.lastmod FROM catalog_url_fts f JOIN catalog_url c ON c.id = f.rowid "
                "WHERE catalog_url_fts MATCH ? AND c.indexer_id = ? "
                "ORDER BY bm25(catalog_url_fts), c.lastmod DESC LIMIT ? OFFSET ?",
                (match, self.id, limit, offset),
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT url, slug_text, lastmod FROM catalog_url WHERE indexer_id = ? ORDER BY lastmod DESC LIMIT ? OFFSET ?",
                (self.id, limit, offset),
            ).fetchall()
        return [Candidate(r["url"], r["slug_text"].title(), r["lastmod"]) for r in rows]

    # ------------------------------------------------------------ catalog sync

    def needs_sync(self) -> bool:
        if self.definition.catalog is None:
            return False
        last = db.parse_time(self.row["last_sync_at"]) if self.row["last_sync_at"] else None
        if last is None:
            return True
        return time.time() - last.timestamp() > self.definition.catalog.refresh_hours * 3600

    def catalog_count(self) -> int:
        return self.conn.execute("SELECT COUNT(*) FROM catalog_url WHERE indexer_id = ?", (self.id,)).fetchone()[0]

    async def sync_catalog(self, force: bool = False) -> dict[str, int]:
        """Refresh the catalogue from the site's sitemaps.

        The result has ``skipped: 1`` when another caller finished a sync
        after this one decided to sync; callers then record nothing.
        """
        if self.definition.catalog is None:
            return {"sitemaps": 0, "added": 0, "disallowed": 0, "total": 0, "skipped": 1}
        known = self.row["last_sync_at"]
        async with self.sync_lock:
            # If the site was synced since this caller last looked (while it
            # waited for the lock, or after its row was read), that was the
            # sync it wanted.
            self.row = self.conn.execute("SELECT * FROM indexer WHERE id = ?", (self.id,)).fetchone()
            if self.row["last_sync_at"] != known and not self.needs_sync():
                return {"sitemaps": 0, "added": 0, "disallowed": 0, "total": self.catalog_count(), "skipped": 1}
            return await self._sync_catalog(force)

    async def _sync_catalog(self, force: bool) -> dict[str, int]:
        cfg = self.definition.catalog
        assert cfg is not None
        url_re = re.compile(cfg.url_pattern)
        slug_re = re.compile(cfg.slug_pattern)
        state = db.jload(self.row["state"], {}) or {}
        seen: dict[str, dict] = state.get("sitemaps", {})
        queue: list[tuple[str, str | None, bool]] = [(u, None, False) for u in cfg.sitemaps]
        fetched = added = disallowed = 0
        before = self.catalog_count()
        # Links robots.txt disallows (Bon Appétit's syndicated "epi-syn-"
        # pages) are never catalogued, so they can never be candidates.
        policy = await self.fetcher.robots_for(self.definition.base_url)
        while queue and fetched < cfg.max_sitemaps:
            sitemap, lastmod, is_child = queue.pop(0)
            prev = seen.get(sitemap)
            if prev and not force and is_child:
                if lastmod and prev.get("lastmod") == lastmod:
                    continue
                if not lastmod:
                    age = time.time() - db.parse_time(prev["fetched_at"]).timestamp()
                    if age < CHILD_RECHECK_DAYS * 86400:
                        continue
            page = await self.fetcher.get(sitemap, rate_limit=self.rate, accept="application/xml,text/xml;q=0.9,*/*;q=0.5",
                                          conditional=bool(prev) and not force)
            fetched += 1
            seen[sitemap] = {"lastmod": lastmod, "fetched_at": db.now()}
            if page is None:
                continue
            is_index, entries = parse_sitemap(page.text)
            if is_index:
                queue.extend((loc, mod, True) for loc, mod in entries)
                continue
            rows = []
            for loc, mod in entries:
                if not url_re.search(loc):
                    continue
                if not policy.allowed(loc):
                    disallowed += 1
                    continue
                slug = slug_re.search(loc)
                text = (slug.group("slug") if slug else loc).replace("-", " ").replace("_", " ").strip()
                rows.append((self.id, loc, text, mod, db.now()))
            with db.tx(self.conn):
                self.conn.executemany(
                    "INSERT INTO catalog_url(indexer_id, url, slug_text, lastmod, discovered_at) VALUES (?, ?, ?, ?, ?) "
                    "ON CONFLICT(indexer_id, url) DO UPDATE SET lastmod = excluded.lastmod "
                    "WHERE catalog_url.lastmod IS NOT excluded.lastmod",
                    rows,
                )
        added = self.catalog_count() - before
        state["sitemaps"] = seen
        self.conn.execute(
            "UPDATE indexer SET state = ?, last_sync_at = ?, last_error = NULL WHERE id = ?",
            (db.jdump(state), db.now(), self.id),
        )
        self.row = self.conn.execute("SELECT * FROM indexer WHERE id = ?", (self.id,)).fetchone()
        return {"sitemaps": fetched, "added": added, "disallowed": disallowed, "total": self.catalog_count(), "skipped": 0}

    # ------------------------------------------------------------ recipes

    async def fetch_recipe(self, url: str, *, conditional: bool = False) -> RecipeData | None | object:
        """The recipe at url; None if the page has no recipe; NOT_MODIFIED
        if a conditional request says our stored copy is current."""
        page = await self.fetcher.get(url, rate_limit=self.rate, conditional=conditional)
        if page is None:
            return NOT_MODIFIED
        return extract(page.text, page.url, site_name=self.definition.name, enrich=self.enricher)
