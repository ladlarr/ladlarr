"""Shared FastAPI dependencies.

Every dependency here is ``async def`` on purpose. FastAPI runs a plain
``def`` dependency in a worker thread, and the app shares one SQLite
connection, so a sync dependency would read the database from another thread
while the event loop is using it. That intermittently returned None for the
API key under concurrent requests.
"""
from __future__ import annotations

import hmac
from typing import Annotated

from fastapi import Depends, HTTPException, Request

from .. import auth, db
from ..core import Core


async def get_core(request: Request) -> Core:
    return request.app.state.core


CoreDep = Annotated[Core, Depends(get_core)]


def session_user(request: Request, core: Core) -> int | None:
    secret = db.get_config(core.conn, "session_secret")
    user_id = auth.read_session(secret, request.cookies.get(auth.SESSION_COOKIE))
    if user_id is None:
        return None
    exists = core.conn.execute("SELECT 1 FROM user WHERE id = ?", (user_id,)).fetchone()
    return user_id if exists else None


def api_key_ok(request: Request, core: Core) -> bool:
    supplied = request.headers.get("X-Api-Key") or request.query_params.get("apikey")
    return bool(supplied) and hmac.compare_digest(supplied, core.api_key)


async def require_auth(request: Request, core: CoreDep) -> None:
    if api_key_ok(request, core):
        return
    if core.settings.auth_method == "external":
        return  # a reverse proxy in front of Ladlarr has authenticated the user
    if session_user(request, core) is not None:
        return
    raise HTTPException(401, "Unauthorized")


Authed = Depends(require_auth)
