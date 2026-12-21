"""The recipe-host interface. Mealie ships first; Tandoor and others plug in
by subclassing :class:`RecipeHost` and registering in ``hosts/__init__.py``."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, ClassVar, Literal

import httpx

from ..models import RecipeData


class HostError(Exception):
    pass


@dataclass(frozen=True)
class SettingField:
    """Describes one host setting so the UI can render the form."""
    name: str
    label: str
    type: Literal["url", "text", "password", "tags", "bool"]
    required: bool = False
    default: Any = None
    help: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {"name": self.name, "label": self.label, "type": self.type, "required": self.required,
                "default": self.default, "help": self.help}


@dataclass
class RemoteRef:
    remote_id: str
    url: str | None
    # True when the host already had this recipe and nothing was created.
    linked: bool = False
    notes: list[str] = field(default_factory=list)


@dataclass
class PushOptions:
    site_name: str
    # Fetches an image politely (through Ladlarr's fetcher) when a host
    # could not download it itself. Returns (bytes, content type) or None.
    load_image: Callable[[str], Awaitable[tuple[bytes, str] | None]] | None = None
    # Extra tags and note lines for this push (a component carries its own).
    tags: list[str] = field(default_factory=list)
    note_lines: list[str] = field(default_factory=list)


class RecipeHost(ABC):
    kind: ClassVar[str]
    display_name: ClassVar[str]
    # Which recipe fields this host has a native home for. Anything else is
    # passed as a tag or a note.
    capabilities: ClassVar[frozenset[str]] = frozenset()
    settings_schema: ClassVar[tuple[SettingField, ...]] = ()

    def __init__(self, settings: dict[str, Any], client: httpx.AsyncClient):
        self.settings = {f.name: settings.get(f.name, f.default) for f in self.settings_schema}
        self.client = client

    @classmethod
    def validate_settings(cls, settings: dict[str, Any]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for f in cls.settings_schema:
            value = settings.get(f.name, f.default)
            if f.type == "tags":
                value = [str(v).strip() for v in (value or []) if str(v).strip()]
            elif f.type == "bool":
                value = bool(value)
            elif value is not None:
                value = str(value).strip()
                if f.type == "url":
                    value = value.rstrip("/")
                    if value and not value.startswith(("http://", "https://")):
                        raise HostError(f"{f.label} must start with http:// or https://")
            if f.required and not value:
                raise HostError(f"{f.label} is required")
            out[f.name] = value
        return out

    @abstractmethod
    async def test(self) -> dict[str, Any]:
        """Check the connection and credentials. Returns details to show."""

    @abstractmethod
    async def find_by_source_url(self, url: str) -> RemoteRef | None:
        """The host's existing recipe imported from this URL, if any."""

    @abstractmethod
    async def push(self, recipe: RecipeData, options: PushOptions) -> RemoteRef:
        """Create the recipe on the host."""
