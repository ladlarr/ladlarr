"""ISO 8601 durations (schema.org prepTime/cookTime/totalTime) to minutes."""
from __future__ import annotations

import re
from typing import Any

_ISO = re.compile(
    r"^P(?:(?P<d>\d+(?:\.\d+)?)D)?"
    r"(?:T(?:(?P<h>\d+(?:\.\d+)?)H)?(?:(?P<m>\d+(?:\.\d+)?)M)?(?:(?P<s>\d+(?:\.\d+)?)S)?)?$",
    re.IGNORECASE,
)


_TEXT = re.compile(
    r"^\s*(?:(?P<h>\d+)\s*(?:hours?|hrs?|h)\b)?\s*(?:,|and)?\s*(?:(?P<m>\d+)\s*(?:minutes?|mins?|m)\b)?\s*\.?\s*$",
    re.IGNORECASE,
)


def iso_minutes(value: Any) -> int | None:
    """Minutes for a duration, or None if it is missing or not readable.

    Reads ISO 8601 (``PT1H30M``) and plain English durations with units
    (``1 hour 45 minutes``), which some sites publish instead. Anything
    else — a bare number (unit unknown), a range, or a duration with extra
    conditions such as "2 hours (plus 6 hours chilling)" — is None: Ladlarr
    never guesses a field. See :func:`unreadable_text` for keeping that text.
    """
    if value is None or isinstance(value, (bool, int, float)):
        return None
    raw = str(value).strip()
    text_match = _TEXT.match(raw)
    if text_match and (text_match.group("h") or text_match.group("m")):
        return int(text_match.group("h") or 0) * 60 + int(text_match.group("m") or 0)
    text = raw.replace(" ", "")
    if text.upper() in ("", "P", "PT"):
        return None
    match = _ISO.match(text)
    if not match:
        return None
    days, hours, minutes, seconds = (float(match.group(k) or 0) for k in "dhms")
    total = days * 1440 + hours * 60 + minutes + seconds / 60
    return int(round(total))


def unreadable_text(value: Any) -> str | None:
    """The site's own wording for a time Ladlarr could not read as a
    duration, so the UI can show it instead of a blank."""
    if not isinstance(value, str) or not value.strip() or iso_minutes(value) is not None:
        return None
    if _ISO.match(value.strip().replace(" ", "")):
        return None
    return value.strip()


def human(minutes: int | None) -> str | None:
    """70 -> '1 hour 10 minutes' (the shape Mealie's own importer writes)."""
    if minutes is None or minutes <= 0:
        return None
    hours, mins = divmod(int(minutes), 60)
    parts = []
    if hours:
        parts.append(f"{hours} hour{'s' if hours != 1 else ''}")
    if mins:
        parts.append(f"{mins} minute{'s' if mins != 1 else ''}")
    return " ".join(parts)
