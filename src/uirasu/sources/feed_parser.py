"""RSS 2.0 and Atom 1.0 parsing with the standard library, without DTDs (ADR 0039).

``parse_feed(body)`` returns the items of a feed, in the order the feed lists them, as
``FeedItem`` values: an id (RSS ``guid`` or Atom ``id``, else the link), the title as plain text
with its spaces collapsed, the link (RSS ``link``, Atom ``link`` with ``rel="alternate"`` or no
``rel``), the publication time in UTC (RSS ``pubDate``, Atom ``published`` or ``updated``), and
the text of the feed's price field when one is named (``price`` or ``merchant@price``, matched by
local name, so namespaces do not matter).

Before any tree is built, ``xml.parsers.expat`` reads the document once with handlers that refuse a
document type declaration and every entity declaration. That closes external entities (XXE) and
entity expansion ("billion laughs") whatever the document's encoding; deal feeds never need a DTD.
A document that is not well-formed, or that is neither RSS 2.0 nor Atom, raises ``FeedError``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from xml.etree import ElementTree
from xml.parsers import expat

__all__ = ["FeedError", "FeedItem", "check_price_field", "parse_feed"]

_ATOM = "{http://www.w3.org/2005/Atom}"
_NAME = re.compile(r"[A-Za-z_][\w.-]*")


class FeedError(ValueError):
    """The feed is not well-formed, declares a DTD, or is neither RSS 2.0 nor Atom."""


@dataclass(frozen=True, slots=True)
class FeedItem:
    """One RSS item or Atom entry."""

    id: str | None
    title: str
    link: str | None
    published: datetime | None
    price_text: str | None


def check_price_field(price_field: object) -> tuple[str, str | None]:
    """``price_field`` split into an element name and an optional attribute name."""
    if not isinstance(price_field, str):
        raise ValueError(
            f"price_field must be 'element' or 'element@attribute', got {price_field!r}."
        )
    element, at, attribute = price_field.partition("@")
    if not _NAME.fullmatch(element) or (at and not _NAME.fullmatch(attribute)):
        raise ValueError(
            f"price_field must be 'element' or 'element@attribute', got {price_field!r}."
        )
    return element, attribute if at else None


def _refuse(*_: object) -> None:
    raise FeedError("feeds must not declare a DTD or entities (ADR 0039).")


def _check_no_dtd(body: bytes) -> None:
    parser = expat.ParserCreate()
    parser.StartDoctypeDeclHandler = _refuse
    parser.EntityDeclHandler = _refuse
    try:
        parser.Parse(body, True)
    except FeedError:
        raise
    except expat.ExpatError as error:
        raise FeedError(f"the feed is not well-formed XML: {error}") from None
    except (ValueError, LookupError) as error:  # "shift_jis", an unknown name: expat cannot read it
        raise FeedError(f"the feed's encoding cannot be read: {error}") from None


def _local(tag: str) -> str:
    return tag.rpartition("}")[2]


def _collapse(text: str) -> str:
    return " ".join(text.split())


class _HtmlText(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def _text(element: ElementTree.Element | None) -> str:
    if element is None:
        return ""
    text = "".join(element.itertext())
    if element.get("type") == "html":
        reader = _HtmlText()
        reader.feed(text)
        reader.close()
        text = "".join(reader.parts)
    return _collapse(text)


def _utc(moment: datetime) -> datetime:
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)


def _rss_date(text: str) -> datetime | None:
    try:
        return _utc(parsedate_to_datetime(text))
    except (TypeError, ValueError, IndexError):
        return None


def _atom_date(text: str) -> datetime | None:
    try:
        return _utc(datetime.fromisoformat(text))
    except ValueError:
        return None


def _price(item: ElementTree.Element, field: tuple[str, str | None] | None) -> str | None:
    if field is None:
        return None
    element, attribute = field
    for child in item.iter():
        if child is item or _local(child.tag) != element:
            continue
        value = _text(child) if attribute is None else _collapse(child.get(attribute, ""))
        if value:
            return value
    return None


def _rss_items(
    root: ElementTree.Element, field: tuple[str, str | None] | None
) -> tuple[FeedItem, ...]:
    channel = root.find("channel")
    if channel is None:
        raise FeedError("an RSS feed needs a channel.")
    items = []
    for item in channel.findall("item"):
        link = _collapse(item.findtext("link", "")) or None
        guid = _collapse(item.findtext("guid", "")) or None
        date = _collapse(item.findtext("pubDate", ""))
        items.append(
            FeedItem(
                id=guid or link,
                title=_text(item.find("title")),
                link=link,
                published=_rss_date(date) if date else None,
                price_text=_price(item, field),
            )
        )
    return tuple(items)


def _atom_link(entry: ElementTree.Element) -> str | None:
    for link in entry.findall(f"{_ATOM}link"):
        if link.get("rel", "alternate") == "alternate":
            return _collapse(link.get("href", "")) or None
    return None


def _atom_items(
    root: ElementTree.Element, field: tuple[str, str | None] | None
) -> tuple[FeedItem, ...]:
    items = []
    for entry in root.findall(f"{_ATOM}entry"):
        link = _atom_link(entry)
        date = _collapse(entry.findtext(f"{_ATOM}published", "")) or _collapse(
            entry.findtext(f"{_ATOM}updated", "")
        )
        items.append(
            FeedItem(
                id=_collapse(entry.findtext(f"{_ATOM}id", "")) or link,
                title=_text(entry.find(f"{_ATOM}title")),
                link=link,
                published=_atom_date(date) if date else None,
                price_text=_price(entry, field),
            )
        )
    return tuple(items)


def parse_feed(body: bytes, *, price_field: str | None = None) -> tuple[FeedItem, ...]:
    """The items of an RSS 2.0 or Atom feed, in feed order; see the module docstring."""
    field = None if price_field is None else check_price_field(price_field)
    _check_no_dtd(body)
    root = ElementTree.fromstring(body)  # noqa: S314 - DTDs and entities refused above (ADR 0039)
    if root.tag == "rss":
        return _rss_items(root, field)
    if root.tag == f"{_ATOM}feed":
        return _atom_items(root, field)
    raise FeedError(f"the feed must be RSS 2.0 or Atom, its root is <{_local(root.tag)}>.")
