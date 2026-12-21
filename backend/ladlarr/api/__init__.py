"""The FastAPI application: REST API + the built web UI."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from .. import __version__
from ..config import Settings
from ..core import Core
from .routes import api, public

log = logging.getLogger("ladlarr")
STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


def create_app(settings: Settings, core: Core | None = None, *, run_scheduler: bool = True) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.core = core or Core(settings)
        if run_scheduler:
            app.state.core.spawn(app.state.core.scheduler())
        log.info("Ladlarr %s ready (auth: %s)", __version__, settings.auth_method)
        try:
            yield
        finally:
            await app.state.core.close()

    app = FastAPI(title="Ladlarr", version=__version__, lifespan=lifespan, docs_url="/api/docs",
                  openapi_url="/api/v1/openapi.json", redoc_url=None)
    if core is not None:  # tests construct the app with a ready core
        app.state.core = core

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
        return JSONResponse({"message": exc.detail}, status_code=exc.status_code, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        problems = [f"{'.'.join(str(p) for p in e['loc'][1:])}: {e['msg']}" for e in exc.errors()]
        return JSONResponse({"message": "Invalid request", "errors": problems}, status_code=400)

    app.include_router(public)
    app.include_router(api)

    if (STATIC_DIR / "index.html").exists():
        app.mount("/assets", StaticFiles(directory=STATIC_DIR / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        async def spa(path: str) -> FileResponse:
            if path.startswith("api/"):
                raise HTTPException(404, "Not found")
            candidate = (STATIC_DIR / path).resolve()
            if path and candidate.is_file() and STATIC_DIR in candidate.parents:
                return FileResponse(candidate)
            return FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": "no-cache"})
    else:
        # Running from a source checkout without building the UI.
        log.warning("web UI not built (%s missing); the API still works", STATIC_DIR / "index.html")

        @app.get("/", include_in_schema=False)
        async def no_ui() -> PlainTextResponse:
            return PlainTextResponse(
                "Ladlarr is running, but its web UI has not been built.\n"
                "Run `npm ci && npm run build` in frontend/ and restart. The API is at /api/docs.\n",
                status_code=503,
            )

    return app
