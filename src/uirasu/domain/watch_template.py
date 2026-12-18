"""Constrained message templates for Subscriber Watches (ADR 0077, issue #204).

A subscriber may replace the alert line of a watch ("Alerta: <name>") with their own text. A
template is plain text with allow-listed fields in braces, as in the alert catalog (ADR 0032):

- **Fields:** ``{product}`` (the Offer title), ``{price}`` (its price in the market format),
  ``{store}`` (the store name) and ``{ceiling}`` (the watch's price ceiling). Any other name is
  refused when the template is saved, and so is anything that is not a bare name: attribute or
  index access, conversions, format specs, positional fields and nested braces. ``{{`` and ``}}``
  write literal braces.
- **Recipients:** a template only changes what the alert says. Fields that would name a channel,
  a group, a contact or another subscriber are refused; the owner of the watch is always the only
  recipient.
- **Data, not code:** values are inserted in one pass and never parsed again, so an Offer title
  such as ``{price}`` or ``<b>`` appears literally. The result is plain text: the Publisher
  escapes it for its own markup, like every other part of an ``AlertMessage`` (ADR 0031).
- **Missing values:** a field with no value (an Offer without a known store, a watch without a
  ceiling) becomes empty text. Each line is then trimmed and its repeated spaces collapsed, and
  empty lines are dropped. A result with no text left falls back to the default alert line.
- **Lengths:** a template has at most ``MAX_TEMPLATE_LENGTH`` characters in ``MAX_TEMPLATE_LINES``
  lines; a value is cut to ``MAX_VALUE_LENGTH`` characters and the whole result to
  ``MAX_RENDERED_LENGTH``, both ending in ``…`` when cut. Control characters are refused in a
  template and replaced by spaces in values.

Pure and zero-I/O; standard library only (ADR 0013).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass, field

__all__ = [
    "MAX_RENDERED_LENGTH",
    "MAX_TEMPLATE_LENGTH",
    "MAX_TEMPLATE_LINES",
    "MAX_VALUE_LENGTH",
    "TEMPLATE_FIELDS",
    "TemplateError",
    "WatchTemplate",
]

TEMPLATE_FIELDS = ("product", "price", "store", "ceiling")
MAX_TEMPLATE_LENGTH = 280
MAX_TEMPLATE_LINES = 5
MAX_VALUE_LENGTH = 200
MAX_RENDERED_LENGTH = 600
_ELLIPSIS = "…"
_NAME = re.compile(r"[a-z_]+")
_SPACES = re.compile(r"[^\S\n]+")
_TARGET_NAMES = frozenset(
    {
        "channel",
        "chat",
        "chat_id",
        "contact",
        "destination",
        "destinations",
        "group",
        "owner",
        "recipient",
        "recipients",
        "user",
        "user_id",
    }
)


class TemplateError(ValueError):
    """A template that cannot be saved; the message says what to change."""


_JOINER = "\u200d"  # joins emoji sequences; every other format character is refused


def _is_control(char: str) -> bool:
    return char != _JOINER and unicodedata.category(char) in {"Cc", "Cf", "Cs", "Co", "Cn"}


def _parse(text: str) -> tuple[str | tuple[str], ...]:
    """Literal text segments and ``(field,)`` tuples, in order."""
    segments: list[str | tuple[str]] = []
    literal: list[str] = []
    index = 0
    while index < len(text):
        char = text[index]
        if char == "}":
            if text.startswith("}}", index):
                literal.append("}")
                index += 2
                continue
            raise TemplateError("a '}' must close a field; write '}}' for a literal brace.")
        if char != "{":
            literal.append(char)
            index += 1
            continue
        if text.startswith("{{", index):
            literal.append("{")
            index += 2
            continue
        end = text.find("}", index + 1)
        if end == -1:
            raise TemplateError("a '{' is never closed; write '{{' for a literal brace.")
        name = text[index + 1 : end]
        if not _NAME.fullmatch(name):
            raise TemplateError(
                f"{{{name}}} is not allowed: use a plain field such as {{price}}, "
                "without expressions, formats or nested braces."
            )
        if name in _TARGET_NAMES:
            raise TemplateError(
                "a template cannot choose a recipient: alerts go only to the watch owner."
            )
        if name not in TEMPLATE_FIELDS:
            raise TemplateError(
                f"unknown field {{{name}}}; allowed: "
                + ", ".join(f"{{{allowed}}}" for allowed in TEMPLATE_FIELDS)
                + "."
            )
        if literal:
            segments.append("".join(literal))
            literal = []
        segments.append((name,))
        index = end + 1
    if literal:
        segments.append("".join(literal))
    return tuple(segments)


def _cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + _ELLIPSIS


def _clean_value(value: str | None) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise TypeError(f"template values must be text or None, got {type(value).__name__}.")
    flat = "".join(" " if _is_control(char) or char == "\n" else char for char in value)
    return _cut(" ".join(flat.split()), MAX_VALUE_LENGTH)


@dataclass(frozen=True, slots=True)
class WatchTemplate:
    """A validated subscriber template; ``render`` fills it with an alert's values."""

    text: str
    _segments: tuple[str | tuple[str], ...] = field(
        default=(), init=False, repr=False, compare=False
    )

    def __post_init__(self) -> None:
        text = self.text
        if not isinstance(text, str) or not text.strip():
            raise TemplateError("a template needs some text.")
        text = text.replace("\r\n", "\n")
        if len(text) > MAX_TEMPLATE_LENGTH:
            raise TemplateError(f"a template has at most {MAX_TEMPLATE_LENGTH} characters.")
        if text.count("\n") >= MAX_TEMPLATE_LINES:
            raise TemplateError(f"a template has at most {MAX_TEMPLATE_LINES} lines.")
        if any(_is_control(char) for char in text if char != "\n"):
            raise TemplateError("a template cannot contain control or invisible characters.")
        object.__setattr__(self, "text", text)
        object.__setattr__(self, "_segments", _parse(text))

    @property
    def fields(self) -> frozenset[str]:
        """The allow-listed fields this template uses."""
        return frozenset(segment[0] for segment in self._segments if isinstance(segment, tuple))

    def render(self, values: Mapping[str, str | None]) -> str:
        """The plain text for ``values`` (missing fields are empty); ``""`` when nothing is left."""
        if not isinstance(values, Mapping):
            raise TypeError("values must be a mapping of field names to texts.")
        unknown = set(values) - set(TEMPLATE_FIELDS)
        if unknown:
            raise ValueError(f"unknown template values: {', '.join(sorted(unknown))}.")
        cleaned = {name: _clean_value(values.get(name)) for name in TEMPLATE_FIELDS}
        raw = "".join(
            cleaned[segment[0]] if isinstance(segment, tuple) else segment
            for segment in self._segments
        )
        lines = (_SPACES.sub(" ", line).strip() for line in raw.split("\n"))
        return _cut("\n".join(line for line in lines if line), MAX_RENDERED_LENGTH)
