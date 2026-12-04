"""Strict argument validation for tool calls (C-18).

A deliberately small JSON-schema subset, written here instead of pulling in a
dependency: object / string / integer / array with the keywords used in
tools.py. Any keyword it does not understand makes validation FAIL, so a schema
change cannot silently weaken checking (fail closed).
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

SUPPORTED = {
    "object": {"type", "properties", "required", "additionalProperties"},
    "string": {"type", "minLength", "maxLength", "pattern", "enum"},
    "integer": {"type", "minimum", "maximum"},
    "array": {"type", "items", "minItems", "maxItems", "uniqueItems"},
}


class ValidationError(Exception):
    """Raised with a short, fixed reason. Never echoes the bad value back."""


def validate(schema: dict[str, Any], value: Any, path: str = "args") -> None:
    kind = schema.get("type")
    if kind not in SUPPORTED:
        raise ValidationError(f"{path}: unsupported schema type")
    unknown = set(schema) - SUPPORTED[kind]
    if unknown:
        raise ValidationError(f"{path}: unsupported schema keyword")

    if kind == "object":
        if not isinstance(value, dict):
            raise ValidationError(f"{path}: must be an object")
        props = schema.get("properties", {})
        if schema.get("additionalProperties", True) is not False:
            raise ValidationError(f"{path}: schemas must forbid extra fields")
        extra = set(value) - set(props)
        if extra:
            raise ValidationError(f"{path}: unexpected field(s) {sorted(extra)}")
        for req in schema.get("required", []):
            if req not in value:
                raise ValidationError(f"{path}.{req}: required")
        for key, sub in props.items():
            if key in value:
                validate(sub, value[key], f"{path}.{key}")

    elif kind == "string":
        if not isinstance(value, str):
            raise ValidationError(f"{path}: must be a string")
        if len(value) < schema.get("minLength", 0):
            raise ValidationError(f"{path}: too short")
        if len(value) > schema.get("maxLength", 10_000):
            raise ValidationError(f"{path}: too long")
        if "pattern" in schema and not re.fullmatch(schema["pattern"].strip("^$"), value):
            raise ValidationError(f"{path}: bad format")
        if "enum" in schema and value not in schema["enum"]:
            raise ValidationError(f"{path}: not an allowed value")

    elif kind == "integer":
        # bool is a subclass of int in Python; reject it explicitly.
        if not isinstance(value, int) or isinstance(value, bool):
            raise ValidationError(f"{path}: must be an integer")
        if value < schema.get("minimum", value) or value > schema.get("maximum", value):
            raise ValidationError(f"{path}: out of range")

    elif kind == "array":
        if not isinstance(value, list):
            raise ValidationError(f"{path}: must be an array")
        if len(value) < schema.get("minItems", 0) or len(value) > schema.get("maxItems", 1_000):
            raise ValidationError(f"{path}: wrong number of items")
        if schema.get("uniqueItems") and len(set(map(repr, value))) != len(value):
            raise ValidationError(f"{path}: duplicate items")
        for i, item in enumerate(value):
            validate(schema["items"], item, f"{path}[{i}]")


# Characters that are invisible or change text direction: used to hide
# instructions from humans who later read the note (seller, finance approver).
_HIDDEN = {"Cf", "Co", "Cs", "Cn"}


def strip_hidden(text: str) -> str:
    """Remove invisible / bidi-override characters but keep line breaks.

    Used for listing-edit proposals, which the seller reads and which may need
    paragraphs. Escaping for display is still the sink's job (C-08).
    """
    text = unicodedata.normalize("NFKC", text)
    return "".join(
        ch
        for ch in text
        if ch in "\n\t" or not (unicodedata.category(ch) == "Cc" or unicodedata.category(ch) in _HIDDEN)
    )
