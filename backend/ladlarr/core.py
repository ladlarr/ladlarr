"""The running application: database, fetcher, indexers, hosts, jobs."""
from __future__ import annotations

import asyncio
import logging
import secrets
import sqlite3
from typing import Any

import httpx

from . import db
from .config import Settings
from .extract import components as comp
from .extract import equipment as eq
from .fetch import Fetcher
from .hosts import HOSTS, RecipeHost
from .indexers import Indexer
from .indexers.definition import IndexerDefinition, load_all
from .services import history

log = logging.getLogger("ladlarr")


class Core:
    def __init__(self, settings: Settings, *, conn: sqlite3.Connection | None = None,
                 site_client: httpx.AsyncClient | None = None, host_client: httpx.AsyncClient | None = None,
                 definitions: dict[str, IndexerDefinition] | None = None):
        self.settings = settings
        self.conn = conn or db.connect(settings.db_path)
        self.site_client = site_client or httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=10.0), max_redirects=5)
        self.host_client = host_client or httpx.AsyncClient(timeout=60.0)
        self.fetcher = Fetcher(self.conn, self.site_client, settings.user_agent)
        self.definitions = definitions if definitions is not None else load_all([settings.custom_definitions_dir])
        self._send_locks: dict[tuple[Any, ...], asyncio.Lock] = {}
        self._sync_locks: dict[int, asyncio.Lock] = {}
        self._background: set[asyncio.Task[Any]] = set()
        self.bootstrap()
        from .services.search import SearchJobs  # circular: jobs need Core

        self.jobs = SearchJobs(self)

    # ------------------------------------------------------------ setup

    def bootstrap(self) -> None:
        conn = self.conn
        if not db.get_config(conn, "api_key"):
            db.set_config(conn, "api_key", secrets.token_hex(16))
        if not db.get_config(conn, "session_secret"):
            db.set_config(conn, "session_secret", secrets.token_hex(32))
        if not db.get_config(conn, "kitchen_seeded"):
            conn.executemany("INSERT OR IGNORE INTO kitchen(equipment_id) VALUES (?)", [(i,) for i in eq.BASIC_IDS])
            db.set_config(conn, "kitchen_seeded", True)
        if db.get_config(conn, "equipment_detection_version") != eq.DETECTION_VERSION:
            from .services import catalog

            count = catalog.rederive_equipment(conn)
            db.set_config(conn, "equipment_detection_version", eq.DETECTION_VERSION)
            if count:
                log.info("re-derived equipment for %d stored recipes (detection v%d)", count, eq.DETECTION_VERSION)
        if db.get_config(conn, "component_version") != comp.COMPONENT_VERSION:
            from .services import components

            count = components.rederive_all(conn)
            db.set_config(conn, "component_version", comp.COMPONENT_VERSION)
            if count:
                log.info("derived components for %d stored recipes (components v%d)", count, comp.COMPONENT_VERSION)
        # Every definition gets an indexer row, enabled, the first time it is seen.
        known = {r["definition"] for r in conn.execute("SELECT definition FROM indexer")}
        for definition in self.definitions.values():
            if definition.id not in known:
                conn.execute(
                    "INSERT INTO indexer(definition, name, enabled, added_at) VALUES (?, ?, 1, ?)",
                    (definition.id, definition.name, db.now()),
                )

    @property
    def api_key(self) -> str:
        return self.settings.api_key or db.get_config(self.conn, "api_key")

    # ------------------------------------------------------------ indexers

    def indexer_rows(self) -> list[sqlite3.Row]:
        return self.conn.execute("SELECT * FROM indexer ORDER BY name COLLATE NOCASE").fetchall()

    def indexer(self, indexer_id: int) -> Indexer | None:
        row = self.conn.execute("SELECT * FROM indexer WHERE id = ?", (indexer_id,)).fetchone()
        if row is None or row["definition"] not in self.definitions:
            return None
        return self._make_indexer(row)

    def _make_indexer(self, row: sqlite3.Row) -> Indexer:
        lock = self._sync_locks.setdefault(row["id"], asyncio.Lock())
        return Indexer(self.definitions[row["definition"]], row, self.fetcher, self.conn, sync_lock=lock)

    def indexers(self, ids: list[int] | None = None, *, enabled_only: bool = True) -> list[Indexer]:
        out = []
        for row in self.indexer_rows():
            if ids and row["id"] not in ids:
                continue
            if enabled_only and not row["enabled"]:
                continue
            if row["definition"] in self.definitions:
                out.append(self._make_indexer(row))
        return out

    def site_name(self, indexer_id: int | None, url: str) -> str:
        if indexer_id is not None:
            row = self.conn.execute("SELECT name FROM indexer WHERE id = ?", (indexer_id,)).fetchone()
            if row:
                return row["name"]
        return httpx.URL(url).host or url

    # ------------------------------------------------------------ hosts

    def host(self, host_id: int) -> tuple[sqlite3.Row, RecipeHost] | None:
        row = self.conn.execute("SELECT * FROM host WHERE id = ?", (host_id,)).fetchone()
        if row is None or row["kind"] not in HOSTS:
            return None
        return row, HOSTS[row["kind"]](db.jload(row["settings"], {}), self.host_client)

    def send_lock(self, recipe_id: int, host_id: int) -> asyncio.Lock:
        return self._send_locks.setdefault((recipe_id, host_id), asyncio.Lock())

    def lock(self, key: tuple[Any, ...]) -> asyncio.Lock:
        return self._send_locks.setdefault(key, asyncio.Lock())

    async def load_image(self, url: str) -> tuple[bytes, str] | None:
        page = await self.fetcher.get(url, rate_limit=2.0, accept="image/avif,image/webp,image/*;q=0.9")
        if page is None:
            return None
        ctype = page.headers.get("content-type", "image/jpeg")
        return (page.content, ctype) if ctype.startswith("image/") else None

    # ------------------------------------------------------------ background

    def spawn(self, coro: Any) -> asyncio.Task[Any]:
        task = asyncio.create_task(coro)
        self._background.add(task)
        task.add_done_callback(self._background.discard)
        return task

    async def sync_stale_catalogs(self) -> None:
        for indexer in self.indexers():
            if not indexer.needs_sync():
                continue
            try:
                result = await indexer.sync_catalog()
                if result["skipped"]:
                    continue
                history.record(self.conn, "indexerSynced",
                               f"{indexer.name}: catalogue refreshed ({result['total']} recipe links, {result['added']} new)",
                               indexer_id=indexer.id, data=result)
            except Exception as exc:  # keep going with the other sites
                log.warning("catalog sync for %s failed: %s", indexer.name, exc)
                self.conn.execute("UPDATE indexer SET last_error = ? WHERE id = ?", (str(exc), indexer.id))
                history.record(self.conn, "indexerError", f"{indexer.name}: catalogue refresh failed: {exc}",
                               level="warning", indexer_id=indexer.id)

    async def read_ingredient_groups(self) -> int:
        """Re-read, once, the stored recipes whose pages were read before
        Ladlarr kept ingredient groups ("For the dough"), so their parts get
        the site's own ingredient lists. Only recipes with named sections
        are re-read, one at a time at each site's rate limit. Returns the
        number re-read."""
        from .fetch import Blocked, FetchError
        from .indexers import NOT_MODIFIED
        from .services import catalog, components

        rows = components.needing_groups(self.conn)
        done = 0
        for row in rows:
            indexer = self.indexer(row["indexer_id"]) if row["indexer_id"] is not None else None
            if indexer is None or not indexer.row["enabled"]:
                continue
            try:
                data = await indexer.fetch_recipe(row["url"])
            except (Blocked, FetchError) as exc:
                log.info("could not re-read %s for ingredient groups: %s", row["url"], exc)
                if isinstance(exc, FetchError) and exc.status in (429, 503):
                    break
                continue
            if data is None or data is NOT_MODIFIED:
                # Not a recipe any more, or nothing new: mark it read so it is
                # not asked for again.
                self.conn.execute("UPDATE recipe SET ingredient_groups = '[]' WHERE id = ? AND ingredient_groups IS NULL",
                                  (row["id"],))
                continue
            catalog.upsert(self.conn, row["indexer_id"], data)
            done += 1
        if done:
            history.record(self.conn, "componentsRead",
                           f"Re-read {done} stored recipes for their ingredient groups, so their parts list the site's own ingredients",
                           data={"recipes": done})
        return done

    async def scheduler(self, interval: float = 1800.0) -> None:
        """Keeps sitemap catalogues fresh. Watchlists will hang off this too."""
        await asyncio.sleep(5)
        try:
            await self.read_ingredient_groups()
        except Exception:
            log.exception("re-reading recipes for ingredient groups failed")
        while True:
            try:
                await self.sync_stale_catalogs()
            except Exception:  # never let the loop die
                log.exception("scheduler pass failed")
            await asyncio.sleep(interval)

    async def close(self) -> None:
        for task in list(self._background):
            task.cancel()
        await self.site_client.aclose()
        await self.host_client.aclose()
