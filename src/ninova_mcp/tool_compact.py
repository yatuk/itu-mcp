"""Shorten tool and parameter descriptions for the published tool list.

Every client loads the whole ``tools/list`` payload into its context, so the
published descriptions keep only the leading sentences. Write tools keep the
sentences that carry a safety rule (preview, confirm, never send).
"""

from __future__ import annotations

import re
from typing import Any

DESCRIPTION_LIMIT = 500
WRITE_DESCRIPTION_LIMIT = 700
PARAM_LIMIT = 400
_SAFETY = re.compile(
    r"confirm|preview|never|only (?:after|when|if)|explicit|onay|önizleme|asla",
    re.IGNORECASE,
)
# A sentence that sends the model to another tool keeps tool selection right.
_ROUTING = re.compile(r"\binstead\b|\buse [a-z]+_[a-z_]+|\byerine\b", re.IGNORECASE)
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-ZÇĞİÖŞÜ'\"(])")


def _sentences(text: str) -> list[str]:
    return [part.strip() for part in _SENTENCE_END.split(" ".join(text.split())) if part.strip()]


def _cut(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0].rstrip(",;:-(")
    return cut + "..."


def shorten_description(text: str | None, *, write: bool = False) -> str | None:
    """Keep the leading sentences, routing hints, and safety sentences for write tools."""
    if not text:
        return text
    sentences = _sentences(text)
    kept: list[str] = []
    for index, sentence in enumerate(sentences):
        if index == 0 or (index == 1 and len(kept[0]) < 90):
            kept.append(sentence)
        elif _ROUTING.search(sentence) or (write and _SAFETY.search(sentence)):
            kept.append(sentence)
    out = " ".join(kept)
    return _cut(out, WRITE_DESCRIPTION_LIMIT if write else DESCRIPTION_LIMIT)


def shorten_parameter_descriptions(node: Any) -> None:
    """Shorten every ``description`` inside a JSON schema, in place."""
    if isinstance(node, dict):
        for key, value in list(node.items()):
            if key == "description" and isinstance(value, str):
                node[key] = _cut(" ".join(value.split()), PARAM_LIMIT)
            else:
                shorten_parameter_descriptions(value)
    elif isinstance(node, list):
        for item in node:
            shorten_parameter_descriptions(item)


def strip_schema_titles(node: Any) -> None:
    """Drop the auto-generated ``title`` of a schema and of its properties, in place."""
    if isinstance(node, dict):
        if isinstance(node.get("title"), str):
            del node["title"]
        properties = node.get("properties")
        if isinstance(properties, dict):
            for schema in properties.values():
                strip_schema_titles(schema)
        for key in ("items", "anyOf", "oneOf", "allOf", "$defs"):
            child = node.get(key)
            if isinstance(child, dict) and key == "$defs":
                for schema in child.values():
                    strip_schema_titles(schema)
            elif child is not None:
                strip_schema_titles(child)
    elif isinstance(node, list):
        for item in node:
            strip_schema_titles(item)
