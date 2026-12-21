"""The only way Ladlarr talks to recipe sites.

Every request goes through :class:`Fetcher`, which:

* checks robots.txt first (cached for a day) and refuses disallowed URLs;
* keeps one request in flight per site and spaces requests by the site's
  rate limit (at least one second, more if robots.txt sets Crawl-delay);
* backs off when a site answers 429/503, honouring Retry-After;
* sends conditional requests (ETag / Last-Modified) for anything fetched
  before, and records only those validators — never the page body.
"""
from __future__ import annotations

import asyncio
import gzip
import logging
import sqlite3
import time
from dataclasses import dataclass, field
from email.utils import parsedate_to_datetime
from typing import Awaitable, Callable
from urllib.parse import urlsplit

import httpx

from . import db, robots

log = logging.getLogger("ladlarr.fetch")

MIN_INTERVAL = 1.0
ROBOTS_TTL = 24 * 3600
MAX_BYTES = 25 * 1024 * 1024
DEFAULT_BACKOFF = 120.0


class Blocked(Exception):
    """robots.txt does not allow this URL."""


class FetchError(Exception):
    def __init__(self, url: str, message: str, status: int | None = None):
        super().__init__(message)
        self.url = url
        self.status = status


@dataclass
class Page:
    url: str           # final URL after redirects
    status: int
    text: str
    content: bytes
    headers: httpx.Headers


@dataclass
class _HostState:
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    next_ok: float = 0.0
    backoff_until: float = 0.0
    robots: robots.RobotsPolicy | None = None
    robots_at: float = 0.0


class Fetcher:
    def __init__(
        self,
        conn: sqlite3.Connection,
        client: httpx.AsyncClient,
        user_agent: str,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        min_interval: float = MIN_INTERVAL,
    ):
        self.conn = conn
        self.client = client
        self.user_agent = user_agent
        self.clock = clock
        self.sleep = sleep
        self.min_interval = min_interval
        self._hosts: dict[str, _HostState] = {}

    # ------------------------------------------------------------ helpers

    def _state(self, host: str) -> _HostState:
        return self._hosts.setdefault(host, _HostState())

    @staticmethod
    def host_of(url: str) -> str:
        parts = urlsplit(url)
        return f"{parts.scheme}://{parts.netloc}".lower()

    async def _paced(self, host: str, interval: float, send: Callable[[], Awaitable[httpx.Response]]) -> httpx.Response:
        state = self._state(host)
        async with state.lock:
            wait = max(state.next_ok, state.backoff_until) - self.clock()
            if wait > 0:
                await self.sleep(wait)
            try:
                return await send()
            finally:
                state.next_ok = self.clock() + interval

    async def _send(self, url: str, headers: dict[str, str]) -> tuple[httpx.Response, bytes]:
        merged = {"User-Agent": self.user_agent, "Accept-Language": "en-US,en;q=0.8", **headers}
        try:
            async with self.client.stream("GET", url, headers=merged, follow_redirects=True) as resp:
                chunks: list[bytes] = []
                size = 0
                async for chunk in resp.aiter_bytes():
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise FetchError(url, f"response larger than {MAX_BYTES // (1024 * 1024)} MB")
                    chunks.append(chunk)
                return resp, b"".join(chunks)
        except httpx.HTTPError as exc:
            raise FetchError(url, f"{type(exc).__name__}: {exc}") from exc

    # ------------------------------------------------------------ robots

    async def robots_for(self, url: str) -> robots.RobotsPolicy:
        host = self.host_of(url)
        state = self._state(host)
        if state.robots is not None and self.clock() - state.robots_at < ROBOTS_TTL:
            return state.robots
        row = self.conn.execute("SELECT status, body, fetched_at FROM robots_cache WHERE host = ?", (host,)).fetchone()
        if row:
            age = time.time() - db.parse_time(row["fetched_at"]).timestamp()
            if age < ROBOTS_TTL:
                state.robots = robots.from_response(row["status"], row["body"])
                state.robots_at = self.clock() - age
                return state.robots
        status, body = 0, ""
        try:
            resp, content = await self._paced(host, self.min_interval, lambda: self._send_resp(host + "/robots.txt"))
            status = resp.status_code
            body = content.decode("utf-8", "replace") if status < 300 else ""
        except FetchError as exc:
            log.warning("robots.txt for %s unavailable: %s", host, exc)
        policy = robots.from_response(status, body)
        if status:  # only cache a real answer; a network error is retried next time
            self.conn.execute(
                "INSERT INTO robots_cache(host, status, body, fetched_at) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(host) DO UPDATE SET status=excluded.status, body=excluded.body, fetched_at=excluded.fetched_at",
                (host, status, body, db.now()),
            )
            state.robots, state.robots_at = policy, self.clock()
        return policy

    async def _send_resp(self, url: str):  # returns (response, content); typed loosely for _paced
        return await self._send(url, {"Accept": "text/plain,*/*;q=0.5"})

    async def allowed(self, url: str) -> bool:
        return (await self.robots_for(url)).allowed(url)

    # ------------------------------------------------------------ fetching

    async def get(
        self,
        url: str,
        *,
        rate_limit: float,
        accept: str = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        conditional: bool = False,
    ) -> Page | None:
        """Fetch a URL politely. Returns None when a conditional request
        comes back 304 Not Modified."""
        policy = await self.robots_for(url)
        if not policy.allowed(url):
            raise Blocked(f"robots.txt disallows {url}" + (f" ({policy.reason})" if policy.reason else ""))
        host = self.host_of(url)
        interval = max(rate_limit, policy.crawl_delay or 0.0, self.min_interval)
        headers = {"Accept": accept}
        if conditional:
            row = self.conn.execute("SELECT etag, last_modified FROM fetch_log WHERE url = ?", (url,)).fetchone()
            if row and row["etag"]:
                headers["If-None-Match"] = row["etag"]
            if row and row["last_modified"]:
                headers["If-Modified-Since"] = row["last_modified"]

        resp, content = await self._paced(host, interval, lambda: self._send(url, headers))
        status = resp.status_code
        if status in (429, 503):
            retry = _retry_after(resp.headers.get("Retry-After"))
            self._state(host).backoff_until = self.clock() + retry
            self._log(url, status, None, None, f"rate limited; backing off {int(retry)}s")
            raise FetchError(url, f"{status} from site; backing off for {int(retry)}s", status)
        if status == 304:
            self._log(url, status, resp.headers.get("ETag"), resp.headers.get("Last-Modified"), None, keep_validators=True)
            return None
        if status >= 400:
            self._log(url, status, None, None, f"HTTP {status}")
            raise FetchError(url, f"HTTP {status}", status)
        if content[:2] == b"\x1f\x8b":
            try:
                content = gzip.decompress(content)
            except OSError:
                pass
        self._log(url, status, resp.headers.get("ETag"), resp.headers.get("Last-Modified"), None)
        encoding = resp.encoding or "utf-8"
        return Page(url=str(resp.url), status=status, text=content.decode(encoding, "replace"), content=content, headers=resp.headers)

    def _log(self, url: str, status: int, etag: str | None, last_modified: str | None, error: str | None, keep_validators: bool = False) -> None:
        if keep_validators:
            self.conn.execute(
                "UPDATE fetch_log SET status = ?, fetched_at = ?, error = NULL WHERE url = ?", (status, db.now(), url)
            )
            return
        self.conn.execute(
            "INSERT INTO fetch_log(url, status, etag, last_modified, fetched_at, error) VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(url) DO UPDATE SET status=excluded.status, etag=excluded.etag, "
            "last_modified=excluded.last_modified, fetched_at=excluded.fetched_at, error=excluded.error",
            (url, status, etag, last_modified, db.now(), error),
        )


def _retry_after(value: str | None) -> float:
    if not value:
        return DEFAULT_BACKOFF
    try:
        return max(1.0, float(value))
    except ValueError:
        pass
    try:
        return max(1.0, parsedate_to_datetime(value).timestamp() - time.time())
    except (TypeError, ValueError):
        return DEFAULT_BACKOFF
