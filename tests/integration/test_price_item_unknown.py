"""A price read from a list of products, when its item was not recognized (ADR 0120).

Only the personal alert says it. Every other message, record and count stays as it was, and no
alert is lost. All data is invented.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from test_unchecked_post import CHECKED_URL, OUTLETS, T0, World

from uirasu.domain.great_deal import SourceComment
from uirasu.domain.offer import RawOffer
from uirasu.domain.unchecked_offer import offers_several_products
from uirasu.ports.publisher import AlertMessage
from uirasu.ports.source import NewComments, SourcePost

pytestmark = pytest.mark.integration

PHRASE = "Post com vários produtos: confira o preço deste"
# The lowest price is the one of the cable; each link comes on the line after its product.
LIST = """Cupom de 15% em itens de informática

Cabo Acme Fio 2m - R$ 45
https://loja.example/a1

SSD Acme Nimbus 1TB - R$ 268
https://loja.example/b2"""
READERS = ("ana", "bia")


def listed(*, unknown: bool, post_id: str = "42") -> SourcePost:
    """What a Source reads from ``LIST``: the name of one item and the price of another."""
    more: dict[str, Any] = {"price_item_unknown": True} if unknown else {}
    raw = RawOffer("SSD Acme Nimbus 1TB", "45,00", "example", T0, url=CHECKED_URL, **more)
    return SourcePost("example", post_id, T0, raw)


def told(world: World) -> dict[str, list[AlertMessage]]:
    return {name: world.recorder.of(name) for name in (*OUTLETS[:3], *READERS)}


@pytest.fixture
def worlds(tmp_path: Path) -> Iterator[tuple[World, World]]:
    made = []
    for name in ("marked", "plain"):
        (tmp_path / name).mkdir()
        made.append(World(tmp_path / name))
    yield made[0], made[1]
    for world in made:
        world.connection.close()
        world.store.close()


def test_the_alert_of_a_list_goes_out_and_asks_to_check_the_price(
    worlds: tuple[World, World],
) -> None:
    assert offers_several_products(LIST)
    marked, plain = worlds
    marked.now = plain.now = T0 + timedelta(days=1)  # old enough for another warning
    marked.handle(listed(unknown=True))
    plain.handle(listed(unknown=False))
    for reader in READERS:
        (now,), (before,) = marked.recorder.of(reader), plain.recorder.of(reader)
        assert now.price == "R$ 45,00"
        assert now.warnings == (PHRASE, *before.warnings)
        assert (now.title, now.link, now.details, now.action) == (
            before.title,
            before.link,
            before.details,
            before.action,
        )
        assert before.warnings
        assert PHRASE not in before.warnings


def test_everything_that_is_not_personal_stays_the_same(worlds: tuple[World, World]) -> None:
    comments = (SourceComment(T0, "comprei"), SourceComment(T0, "peguei"))
    for world, unknown in zip(worlds, (True, False), strict=True):
        world.handle(listed(unknown=unknown), NewComments("example", "42", T0, comments))
    marked, plain = worlds
    assert sorted(marked.reached) == sorted(plain.reached)  # nobody gets one more or one less
    for outlet in OUTLETS[:3]:
        assert told(marked)[outlet]
        assert told(marked)[outlet] == told(plain)[outlet]
    assert marked.model == plain.model == ["42"]
    shop = [
        re.sub(r"outbox-[0-9a-f]{32}", "id", w.outbox.read_text(encoding="utf-8")) for w in worlds
    ]
    assert shop[0] == shop[1]
    assert json.loads(shop[0].splitlines()[0])
    with_mark = "\n".join(marked.stored())
    assert with_mark.count('"price_item_unknown": true') == 1  # the post, and nothing else
    assert with_mark.replace(
        '"price_item_unknown": true', '"price_item_unknown": false'
    ) == "\n".join(plain.stored())


def test_an_alert_that_failed_still_says_it_after_a_restart(
    worlds: tuple[World, World],
) -> None:
    world, _ = worlds
    real = world.recorder.publish

    async def no_subscriber(destination: Any, message: AlertMessage) -> str:
        if destination.id in READERS:
            raise RuntimeError("the network is down")
        return await real(destination, message)

    world.recorder.publish = no_subscriber  # type: ignore[method-assign]
    world.handle(listed(unknown=True))
    assert not set(READERS) & set(world.reached)
    world.recorder.publish = real  # type: ignore[method-assign]
    world.restart()
    world.handle(listed(unknown=True))
    for reader in READERS:
        (message,) = world.recorder.of(reader)
        assert message.warnings[0] == PHRASE
