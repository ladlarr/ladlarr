"""Site-specific enrichers, referenced by name from a definition's ``enricher:``."""
from __future__ import annotations

from ...extract import Enricher
from . import hellofresh

ENRICHERS: dict[str, Enricher] = {
    "hellofresh": hellofresh.enrich,
}
