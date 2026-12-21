"""Settings that come from the environment.

Names follow the *arr v4 convention: ``LADLARR__SECTION__KEY``. Everything
else (hosts, indexers, the kitchen) is configured in the web UI and lives in
the database.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from . import PROJECT_URL, __version__

AUTH_METHODS = ("forms", "external")


def _env(key: str, default: str | None = None) -> str | None:
    value = os.environ.get(f"LADLARR__{key}")
    return value if value not in (None, "") else default


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    bind_address: str = "0.0.0.0"
    port: int = 5252
    # Overrides the generated key (handy for provisioning dashboards).
    api_key: str | None = None
    # forms: Ladlarr's own login. external: trust a reverse proxy in front
    # of it (Authelia, Authentik...). The API key is required either way.
    auth_method: str = "forms"
    # Optional contact appended to the User-Agent, e.g. an email address.
    contact: str | None = None
    log_level: str = "info"
    # Days before a cached recipe is re-checked with the site.
    recipe_ttl_days: int = 30

    @classmethod
    def from_env(cls) -> "Settings":
        method = (_env("AUTH__METHOD", "forms") or "forms").lower()
        if method not in AUTH_METHODS:
            raise ValueError(f"LADLARR__AUTH__METHOD must be one of {AUTH_METHODS}, got {method!r}")
        return cls(
            data_dir=Path(_env("DATA_DIR", "/config")),
            bind_address=_env("SERVER__BINDADDRESS", "0.0.0.0"),
            port=int(_env("SERVER__PORT", "5252")),
            api_key=_env("AUTH__APIKEY"),
            auth_method=method,
            contact=_env("FETCH__CONTACT"),
            log_level=(_env("LOG__LEVEL", "info") or "info").lower(),
            recipe_ttl_days=int(_env("FETCH__RECIPETTLDAYS", "30")),
        )

    @property
    def user_agent(self) -> str:
        ua = f"Ladlarr/{__version__} (+{PROJECT_URL})"
        return f"{ua}; {self.contact}" if self.contact else ua

    @property
    def db_path(self) -> Path:
        return self.data_dir / "ladlarr.db"

    @property
    def custom_definitions_dir(self) -> Path:
        return self.data_dir / "definitions"
