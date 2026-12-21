"""Recipe hosts: where Ladlarr sends recipes."""
from __future__ import annotations

from .base import HostError, PushOptions, RecipeHost, RemoteRef, SettingField
from .mealie import MealieHost

HOSTS: dict[str, type[RecipeHost]] = {
    MealieHost.kind: MealieHost,
}

__all__ = ["HOSTS", "HostError", "PushOptions", "RecipeHost", "RemoteRef", "SettingField", "MealieHost"]
