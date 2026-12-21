"""Small text helpers shared by the extractors."""
from __future__ import annotations

import html
import re
from typing import Any, Iterable

_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")
_SPACE_BEFORE_PUNCT = re.compile(r"\s+([.,;:!?)])")


def clean(value: Any) -> str:
    """HTML-unescape, strip tags, collapse whitespace."""
    if value is None:
        return ""
    if not isinstance(value, str):
        value = str(value)
    text = html.unescape(html.unescape(value))  # some sites double-encode
    text = _TAG.sub(" ", text)
    text = _WS.sub(" ", text).strip()
    return _SPACE_BEFORE_PUNCT.sub(r"\1", text)


def clean_or_none(value: Any) -> str | None:
    text = clean(value)
    return text or None


def as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


_HAS_LETTER = re.compile(r"[^\W\d_]")


def str_list(value: Any, split_commas: bool = True) -> list[str]:
    """A schema.org text-or-list property as a de-duplicated list of labels.

    A value with no letter in it is a placeholder, not a label: HelloFresh
    publishes ``"recipeCuisine": "0"`` on recipes it never classified.
    """
    out: list[str] = []
    seen: set[str] = set()
    for item in as_list(value):
        if isinstance(item, dict):
            item = item.get("name") or item.get("@id") or ""
        parts: Iterable[str] = clean(item).split(",") if split_commas else [clean(item)]
        for part in parts:
            part = part.strip()
            key = part.lower()
            if part and _HAS_LETTER.search(part) and key not in seen:
                seen.add(key)
                out.append(part)
    return out


def first_int(text: str | None) -> int | None:
    if not text:
        return None
    match = re.search(r"\d+", text)
    return int(match.group()) if match else None
