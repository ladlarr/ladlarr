"""Live search jobs.

A search asks each selected indexer for recipe links, then reads every
link not already in the catalogue — one at a time per site, at the site's
rate limit. Results stream: the UI polls the job and re-runs its filters
over whatever has been read so far.
"""
from __future__ import annotations

import asyncio
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from ..fetch import Blocked, FetchError
from ..indexers import NOT_MODIFIED, Indexer
from . import catalog, history

if TYPE_CHECKING:
    from ..core import Core

log = logging.getLogger("ladlarr.search")
JOB_TTL = 3600
MAX_JOBS = 50


@dataclass
class IndexerProgress:
    indexer_id: int
    name: str
    state: str = "queued"  # queued syncing searching fetching done error blocked
    candidates: int = 0
    fetched: int = 0
    cached: int = 0
    not_recipe: int = 0
    failed: int = 0
    blocked: int = 0
    message: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {"indexerId": self.indexer_id, "name": self.name, "state": self.state, "candidates": self.candidates,
                "fetched": self.fetched, "cached": self.cached, "notRecipe": self.not_recipe, "failed": self.failed,
                "blocked": self.blocked, "message": self.message}


@dataclass
class SearchJob:
    id: str
    query: str
    page: int
    indexer_ids: list[int]
    started: float = field(default_factory=time.time)
    finished: float | None = None
    progress: dict[int, IndexerProgress] = field(default_factory=dict)
    recipe_ids: set[int] = field(default_factory=set)
    task: asyncio.Task[Any] | None = None

    @property
    def status(self) -> str:
        return "completed" if self.finished else "running"

    def as_dict(self) -> dict[str, Any]:
        return {"id": self.id, "query": self.query, "page": self.page, "indexerIds": self.indexer_ids,
                "status": self.status, "started": self.started, "finished": self.finished,
                "found": len(self.recipe_ids), "indexers": [p.as_dict() for p in self.progress.values()]}


class SearchJobs:
    def __init__(self, core: "Core"):
        self.core = core
        self.jobs: dict[str, SearchJob] = {}

    def get(self, job_id: str) -> SearchJob | None:
        return self.jobs.get(job_id)

    def start(self, query: str, indexer_ids: list[int] | None = None, page: int = 1) -> SearchJob:
        self._prune()
        indexers = self.core.indexers(indexer_ids or None)
        job = SearchJob(id=uuid.uuid4().hex[:12], query=query.strip(), page=page, indexer_ids=[i.id for i in indexers])
        job.progress = {i.id: IndexerProgress(i.id, i.name) for i in indexers}
        self.jobs[job.id] = job
        job.task = self.core.spawn(self._run(job, indexers))
        return job

    def _prune(self) -> None:
        now = time.time()
        for job_id, job in list(self.jobs.items()):
            if job.finished and now - job.finished > JOB_TTL:
                del self.jobs[job_id]
        while len(self.jobs) >= MAX_JOBS:
            oldest = min(self.jobs.values(), key=lambda j: j.started)
            if oldest.task and not oldest.task.done():
                oldest.task.cancel()
            del self.jobs[oldest.id]

    async def _run(self, job: SearchJob, indexers: list[Indexer]) -> None:
        try:
            await asyncio.gather(*(self._run_one(job, i) for i in indexers))
        finally:
            job.finished = time.time()
            summary = ", ".join(f"{p.name} {p.fetched + p.cached}" for p in job.progress.values())
            history.record(self.core.conn, "searchCompleted",
                           f'Search "{job.query or "(newest)"}": {len(job.recipe_ids)} recipes ({summary})',
                           data={"query": job.query, "found": len(job.recipe_ids)})

    async def _run_one(self, job: SearchJob, indexer: Indexer) -> None:
        conn = self.core.conn
        p = job.progress[indexer.id]
        ttl = self.core.settings.recipe_ttl_days
        try:
            if indexer.needs_sync():
                p.state = "syncing"
                result = await indexer.sync_catalog()
                if not result["skipped"]:
                    history.record(conn, "indexerSynced",
                                   f"{indexer.name}: catalogue refreshed ({result['total']} recipe links, {result['added']} new)",
                                   indexer_id=indexer.id, data=result)
            p.state = "searching"
            candidates = await indexer.search(job.query, job.page)
            p.candidates = len(candidates)
            p.state = "fetching"
            for candidate in candidates:
                row = catalog.lookup(conn, candidate.url)
                if row is not None and catalog.is_fresh(row, ttl):
                    job.recipe_ids.add(row["id"])
                    p.cached += 1
                    continue
                try:
                    data = await indexer.fetch_recipe(candidate.url, conditional=row is not None)
                except Blocked as exc:
                    p.blocked += 1
                    history.record(conn, "robotsBlocked", f"{indexer.name}: {exc}", level="warning", indexer_id=indexer.id)
                    continue
                except FetchError as exc:
                    p.failed += 1
                    p.message = str(exc)
                    if exc.status in (429, 503):
                        break  # the site asked us to slow down; stop this search
                    continue
                if data is NOT_MODIFIED and row is not None:
                    catalog.touch(conn, row["id"])
                    job.recipe_ids.add(row["id"])
                    p.cached += 1
                    continue
                if data is None or data is NOT_MODIFIED:
                    p.not_recipe += 1
                    continue
                recipe_id = catalog.upsert(conn, indexer.id, data)
                catalog.add_alias(conn, candidate.url, recipe_id)
                job.recipe_ids.add(recipe_id)
                p.fetched += 1
            p.state = "done"
        except Blocked as exc:
            p.state, p.message = "blocked", str(exc)
            history.record(conn, "robotsBlocked", f"{indexer.name}: {exc}", level="warning", indexer_id=indexer.id)
        except asyncio.CancelledError:
            p.state, p.message = "error", "cancelled"
            raise
        except Exception as exc:
            log.exception("search on %s failed", indexer.name)
            p.state, p.message = "error", str(exc) or type(exc).__name__
            conn.execute("UPDATE indexer SET last_error = ? WHERE id = ?", (p.message, indexer.id))
            history.record(conn, "indexerError", f"{indexer.name}: search failed: {p.message}", level="error",
                           indexer_id=indexer.id)
