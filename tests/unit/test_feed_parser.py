"""RSS 2.0 and Atom parsing without DTDs (issue #49, ADR 0039)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from uirasu.sources.feed_parser import FeedError, FeedItem, parse_feed

pytestmark = pytest.mark.unit

RSS = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:pepper="https://deals.example/ns">
  <channel>
    <title>Promos</title>
    <item>
      <title>SSD Kingston NV2 1TB por R$ 299,90</title>
      <link>https://www.kabum.com.br/produto/900001/ssd</link>
      <guid isPermaLink="false">promo-1</guid>
      <pubDate>Tue, 01 Dec 2026 12:00:00 -0300</pubDate>
      <pepper:merchant name="KaBuM!" price="R$ 299,90"/>
    </item>
    <item>
      <title>  Mouse   Logitech
        G203 </title>
      <link> https://www.kabum.com.br/produto/900002/mouse </link>
      <price>R$ 99,90</price>
    </item>
  </channel>
</rss>"""

ATOM = b"""<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>Deals</title>
  <entry>
    <title type="html">&lt;b&gt;Fone&lt;/b&gt; JBL Tune 520BT R$ 149,90</title>
    <link rel="self" href="https://deals.example/self/1"/>
    <link rel="alternate" href="https://www.amazon.com.br/dp/B0JBL52000"/>
    <id>urn:deal:1</id>
    <published>2026-12-01T12:00:00Z</published>
    <updated>2026-12-01T13:00:00Z</updated>
  </entry>
  <entry>
    <title>Teclado Redragon</title>
    <link href="https://www.kabum.com.br/produto/900003/teclado"/>
    <id>urn:deal:2</id>
    <updated>2026-12-01T09:30:00-03:00</updated>
  </entry>
</feed>"""


def test_rss_items_in_feed_order() -> None:
    first, second = parse_feed(RSS)
    assert first == FeedItem(
        id="promo-1",
        title="SSD Kingston NV2 1TB por R$ 299,90",
        link="https://www.kabum.com.br/produto/900001/ssd",
        published=datetime(2026, 12, 1, 15, 0, tzinfo=UTC),
        price_text=None,
    )
    assert second.id == "https://www.kabum.com.br/produto/900002/mouse"  # no guid: the link
    assert second.title == "Mouse Logitech G203"
    assert second.link == "https://www.kabum.com.br/produto/900002/mouse"
    assert second.published is None


@pytest.mark.parametrize(
    ("price_field", "expected"),
    [("merchant@price", ("R$ 299,90", None)), ("price", (None, "R$ 99,90"))],
)
def test_the_price_field_is_matched_by_local_name(
    price_field: str, expected: tuple[str | None, str | None]
) -> None:
    items = parse_feed(RSS, price_field=price_field)
    assert tuple(item.price_text for item in items) == expected


def test_atom_entries_take_the_alternate_link_and_the_published_time() -> None:
    first, second = parse_feed(ATOM)
    assert first == FeedItem(
        id="urn:deal:1",
        title="Fone JBL Tune 520BT R$ 149,90",  # an HTML title is read as its text
        link="https://www.amazon.com.br/dp/B0JBL52000",
        published=datetime(2026, 12, 1, 12, 0, tzinfo=UTC),
        price_text=None,
    )
    assert second.link == "https://www.kabum.com.br/produto/900003/teclado"  # no rel: alternate
    assert second.published == datetime(2026, 12, 1, 12, 30, tzinfo=UTC)  # updated, in UTC


def test_an_item_without_id_or_link_keeps_them_empty() -> None:
    body = b"<rss><channel><item><title>Sem link</title></item></channel></rss>"
    (item,) = parse_feed(body)
    assert (item.id, item.link, item.title) == (None, None, "Sem link")


@pytest.mark.parametrize(
    "date",
    ["not a date", "Tue, 01 Dec 2026 12:00:00 +9999", ""],
)
def test_an_unreadable_rss_date_is_unknown(date: str) -> None:
    body = f"<rss><channel><item><title>x</title><pubDate>{date}</pubDate></item></channel></rss>"
    (item,) = parse_feed(body.encode())
    assert item.published is None


def test_an_rss_date_without_zone_is_utc() -> None:
    body = (
        b"<rss><channel><item><pubDate>Tue, 01 Dec 2026 12:00:00 -0000</pubDate>"
        b"</item></channel></rss>"
    )
    (item,) = parse_feed(body)
    assert item.published == datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    assert item.title == ""


@pytest.mark.parametrize("date", ["yesterday", "2026-12-01T12:00:00"])
def test_atom_dates_are_unknown_or_utc(date: str) -> None:
    body = (
        '<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>x</title>'
        f"<updated>{date}</updated></entry></feed>"
    ).encode()
    (item,) = parse_feed(body)
    expected = None if date == "yesterday" else datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    assert item.published == expected


class TestNoDtd:
    """ADR 0039: any DTD or entity declaration is refused before a tree is built."""

    @pytest.mark.parametrize(
        "body",
        [
            b'<?xml version="1.0"?><!DOCTYPE rss><rss><channel/></rss>',
            b'<!DOCTYPE rss [<!ENTITY deal "R$ 1,00">]><rss><channel><item>'
            b"<title>&deal;</title></item></channel></rss>",
            b'<!DOCTYPE rss [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
            b"<rss><channel><item><title>&xxe;</title></item></channel></rss>",
            b'<!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;&lol;&lol;&lol;">'
            b'<!ENTITY lol3 "&lol2;&lol2;&lol2;&lol2;&lol2;">]><rss>&lol3;</rss>',
            '<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE rss><rss/>'.encode("utf-16"),
        ],
        ids=["doctype", "internal-entity", "external-entity", "entity-expansion", "utf-16"],
    )
    def test_a_dtd_is_refused(self, body: bytes) -> None:
        with pytest.raises(FeedError, match="DTD"):
            parse_feed(body)

    def test_a_utf_16_feed_without_dtd_is_read(self) -> None:
        body = (
            '<?xml version="1.0" encoding="UTF-16"?>'
            "<rss><channel><item><title>Fone</title></item></channel></rss>"
        )
        (item,) = parse_feed(body.encode("utf-16"))
        assert item.title == "Fone"


@pytest.mark.parametrize(
    ("body", "message"),
    [
        (b'<?xml version="1.0" encoding="shift_jis"?><rss><channel/></rss>', "encoding"),
        (b'<?xml version="1.0" encoding="x-bad"?><rss><channel/></rss>', "encoding"),
        (b"<rss><channel><item>", "well-formed"),
        (b"<rss><channel><title>&nbsp;</title></channel></rss>", "well-formed"),
        (b"<html><body/></html>", "RSS 2.0 or Atom"),
        (
            b'<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"/>',
            "RSS 2.0 or Atom",
        ),
        (b"<rss version='2.0'/>", "channel"),
    ],
)
def test_broken_or_unknown_feeds_are_errors(body: bytes, message: str) -> None:
    with pytest.raises(FeedError, match=message):
        parse_feed(body)


@pytest.mark.parametrize("price_field", ["", "a@b@c", "@price", "merchant@", "a b", 7])
def test_the_price_field_must_be_a_name_or_name_at_attribute(price_field: object) -> None:
    with pytest.raises(ValueError, match="price_field"):
        parse_feed(RSS, price_field=price_field)  # type: ignore[arg-type]


def test_an_empty_price_field_is_no_price() -> None:
    body = b"<rss><channel><item><title>x</title><price> </price></item></channel></rss>"
    (item,) = parse_feed(body, price_field="price")
    assert item.price_text is None
