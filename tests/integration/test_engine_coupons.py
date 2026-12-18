"""The engine with Coupons: read from a post's text, published once per validity, ended by the
source or by the clock (ADR 0070, ADR 0071, #192)."""

from __future__ import annotations

import asyncio
import io
from datetime import UTC, datetime, timedelta

import pytest

from uirasu.adapters.memory_coupon_repository import InMemoryCouponRepository
from uirasu.adapters.memory_offer_repository import InMemoryOfferRepository
from uirasu.adapters.terminal_publisher import TerminalPublisher
from uirasu.app.engine import Engine
from uirasu.config.loader import RoutingRuleConfig, load_config
from uirasu.demo import DEFAULT_CONFIG
from uirasu.domain.great_deal import SourceComment
from uirasu.ports.source import NewComments, PostText

pytestmark = pytest.mark.integration

T0 = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
BASE = load_config(DEFAULT_CONFIG)
COUPON_RULE = RoutingRuleConfig(
    market="BR", niche="*", classification="coupon", destinations=("public-general",)
)
CONFIG = BASE.model_copy(update={"routing_rules": (*BASE.routing_rules, COUPON_RULE)})
MELI = (
    "🔥 Cupom Mercado Livre\n\n💸 R$ 30 OFF acima de R$ 299\n🎟️ Cupom: AOPLFFKWFJIOQWFN\n\n"
    "✅ Resgate aqui\nhttps://meli.la/abc"
)
SHOPEE = (
    "Cupom Shopee\n\nR$ 20 OFF em R$ 60: 4L3GR14S3MF1M\n\nResgate aqui\nhttps://s.shopee.com.br/x"
)


class Clock:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        return self.now


def engine(config=CONFIG) -> tuple[Engine, io.StringIO, Clock]:
    out = io.StringIO()
    clock = Clock()
    eng = Engine(
        config,
        {"terminal": TerminalPublisher(out)},
        InMemoryOfferRepository(),
        coupons=InMemoryCouponRepository(),
        clock=clock,
    )
    return eng, out, clock


def text(post_id: str, body: str, at: datetime = T0, source: str = "example") -> PostText:
    return PostText(source, post_id, at, body)


def run(*coroutines: object) -> None:
    async def all_of() -> None:
        for coroutine in coroutines:
            await coroutine  # type: ignore[misc]

    asyncio.run(all_of())


def test_a_coupon_goes_out_with_its_facts_and_the_store_page_never_the_post_link() -> None:
    eng, out, _ = engine()
    run(eng.handle(text("1", MELI)))
    shown = out.getvalue()
    assert "== publish terminal-1 -> public-general [coupon] ==" in shown
    assert "Cupom Mercado Livre | R$ 30 OFF" in shown
    assert "Cupom: AOPLFFKWFJIOQWFN" in shown
    assert "https://www.mercadolivre.com.br/cupons" in shown
    assert "meli.la" not in shown
    assert "Resgate aqui" not in shown  # nothing of the channel's text


def test_a_store_without_a_coupon_page_goes_out_with_the_code_only() -> None:
    eng, out, _ = engine()
    run(eng.handle(text("1", SHOPEE)))
    shown = out.getvalue()
    assert "Cupom: 4L3GR14S3MF1M" in shown
    assert "http" not in shown


@pytest.mark.parametrize(
    "body",
    [
        "🎁 SORTEIO no nosso Discord! Entre: https://discord.gg/x",
        "Entre no nosso grupo VIP: https://t.me/+x",
        "Bom dia, pessoal! Hoje tem live às 20h.",
    ],
)
def test_channel_announcements_are_never_published(body: str) -> None:
    eng, out, _ = engine()
    run(eng.handle(text("1", body)))
    assert out.getvalue() == ""


def test_the_same_code_from_another_channel_inside_its_validity_is_not_repeated() -> None:
    eng, out, _ = engine()
    run(
        eng.handle(text("1", MELI)),
        eng.handle(text("7", MELI, T0 + timedelta(hours=3), source="example")),
    )
    assert out.getvalue().count("== publish") == 1
    assert any("already published" in note for note in eng.notes)


def test_without_a_written_validity_it_may_go_out_again_after_a_day() -> None:
    eng, out, clock = engine()
    run(eng.handle(text("1", MELI)))
    clock.now = T0 + timedelta(hours=25)
    run(eng.handle(text("2", MELI, T0 + timedelta(hours=25))))
    assert out.getvalue().count("== publish") == 2


def test_the_clock_ends_an_expired_coupon_and_only_once() -> None:
    eng, out, clock = engine()
    run(eng.handle(text("1", SHOPEE + "\n\nVálido até 15/12")))  # 23:59 São Paulo = 02:59 UTC
    clock.now = T0 + timedelta(hours=14)
    assert asyncio.run(eng.expire_coupons(clock.now)) == 0  # still valid
    clock.now = T0 + timedelta(hours=15)
    assert asyncio.run(eng.expire_coupons(clock.now)) == 1
    assert asyncio.run(eng.expire_coupons(clock.now)) == 0
    shown = out.getvalue()
    assert "== edit terminal-1 -> public-general ==" in shown
    assert "Encerrado: o cupom acabou ou venceu." in shown


def test_an_edited_post_that_says_it_ended_ends_the_coupon() -> None:
    eng, out, _ = engine()
    run(
        eng.handle(text("1", MELI)),
        eng.handle(text("1", "❌ ESGOTADO\n\n" + MELI)),
    )
    shown = out.getvalue()
    assert shown.count("== publish") == 1  # the edit is not a new coupon
    assert "Encerrado: o cupom acabou ou venceu." in shown


def test_an_edited_post_whose_code_disappeared_ends_that_coupon() -> None:
    eng, out, _ = engine()
    two = "Cupons Mercado Livre\n\nR$ 30 OFF em R$ 299: AAA111\nR$ 50 OFF em R$ 499: BBB222"
    one = "Cupons Mercado Livre\n\nR$ 30 OFF em R$ 299: AAA111"
    run(eng.handle(text("1", two)), eng.handle(text("1", one)))
    shown = out.getvalue()
    assert shown.count("== publish") == 2
    assert shown.count("== edit") == 1
    assert "Cupom: BBB222" in shown.split("== edit")[1]


def test_a_comment_that_says_it_ended_ends_a_single_coupon_post() -> None:
    eng, out, _ = engine()
    comment = SourceComment(T0 + timedelta(minutes=5), "cupom esgotou já")
    run(eng.handle(text("1", MELI)), eng.handle(NewComments("example", "1", T0, (comment,))))
    assert "== edit" in out.getvalue()


def test_a_comment_on_a_post_with_several_coupons_ends_only_the_code_it_names() -> None:
    eng, out, _ = engine()
    two = "Cupons Mercado Livre\n\nR$ 30 OFF em R$ 299: AAA111\nR$ 50 OFF em R$ 499: BBB222"
    vague = SourceComment(T0 + timedelta(minutes=5), "acabou")
    named = SourceComment(T0 + timedelta(minutes=6), "o BBB222 esgotou")
    run(
        eng.handle(text("1", two)),
        eng.handle(NewComments("example", "1", T0, (vague,))),
    )
    assert "== edit" not in out.getvalue()
    run(eng.handle(NewComments("example", "1", T0, (named,))))
    edits = out.getvalue().split("== edit")[1:]
    assert len(edits) == 1
    assert "Cupom: BBB222" in edits[0]


def test_without_a_coupon_rule_nothing_goes_out() -> None:
    eng, out, _ = engine(BASE)
    run(eng.handle(text("1", MELI)))
    assert out.getvalue() == ""
    assert any("no destination" in note for note in eng.notes)


def test_a_comment_that_does_not_say_it_ended_changes_nothing() -> None:
    eng, out, _ = engine()
    comment = SourceComment(T0 + timedelta(minutes=5), "comprei, funcionou!")
    run(eng.handle(text("1", MELI)), eng.handle(NewComments("example", "1", T0, (comment,))))
    assert "== edit" not in out.getvalue()


def test_a_publication_whose_destination_left_the_configuration_is_not_edited() -> None:
    coupons = InMemoryCouponRepository()
    out = io.StringIO()
    first = Engine(
        CONFIG, {"terminal": TerminalPublisher(out)}, InMemoryOfferRepository(), coupons=coupons
    )
    run(first.handle(text("1", SHOPEE)))
    gone = CONFIG.model_copy(
        update={
            "destinations": tuple(d for d in CONFIG.destinations if d.id != "public-general"),
            "routing_rules": tuple(
                r for r in CONFIG.routing_rules if "public-general" not in r.destinations
            ),
        }
    )
    later = Engine(
        gone, {"terminal": TerminalPublisher(out)}, InMemoryOfferRepository(), coupons=coupons
    )
    assert asyncio.run(later.expire_coupons(T0 + timedelta(days=2))) == 1
    assert any("destination public-general is gone" in note for note in later.notes)


def test_an_edited_post_that_says_one_code_ended_ends_only_that_one() -> None:
    eng, out, _ = engine()
    two = "Cupons Mercado Livre\n\nR$ 30 OFF em R$ 299: AAA111\nR$ 50 OFF em R$ 499: BBB222"
    edited = (
        "Cupons Mercado Livre\n\nR$ 30 OFF em R$ 299: AAA111 (esgotado)\n"
        "R$ 50 OFF em R$ 499: BBB222"
    )
    run(eng.handle(text("1", two)), eng.handle(text("1", edited)))
    edits = out.getvalue().split("== edit")[1:]
    assert len(edits) == 1
    assert "Cupom: AAA111" in edits[0]


def test_a_post_that_already_says_it_ended_is_not_published() -> None:
    eng, out, _ = engine()
    run(eng.handle(text("1", "❌ ESGOTADO\n\n" + MELI)))
    assert out.getvalue() == ""
    assert any("already ended" in note for note in eng.notes)


def test_a_coupon_whose_written_validity_already_passed_is_not_published() -> None:
    eng, out, clock = engine()
    clock.now = T0 + timedelta(days=10)  # the collector was late
    run(eng.handle(text("1", SHOPEE + "\n\nVálido até 16/12")))
    assert out.getvalue() == ""
    assert any("already expired" in note for note in eng.notes)


def test_a_failed_publication_does_not_block_the_coupon() -> None:
    class Down:
        async def publish(self, destination: object, message: object) -> str:
            raise ConnectionError("down")

        async def edit(self, publication_id: str, message: object) -> None:  # pragma: no cover
            raise AssertionError

    from uirasu.app.retry import RetryPolicy

    coupons = InMemoryCouponRepository()
    down = Engine(
        CONFIG,
        {"terminal": Down()},
        InMemoryOfferRepository(),
        coupons=coupons,
        retry=RetryPolicy(attempts=1),
    )
    with pytest.raises(ConnectionError):
        run(down.handle(text("1", MELI)))
    out = io.StringIO()
    up = Engine(
        CONFIG, {"terminal": TerminalPublisher(out)}, InMemoryOfferRepository(), coupons=coupons
    )
    run(up.handle(text("2", MELI, T0 + timedelta(minutes=5))))
    assert out.getvalue().count("== publish") == 1


def test_a_comment_naming_a_longer_code_does_not_end_a_shorter_one() -> None:
    eng, out, _ = engine()
    two = "Cupons Mercado Livre\n\nR$ 30 OFF em R$ 299: AAAA\nR$ 50 OFF em R$ 499: AAAAB"
    comment = SourceComment(T0 + timedelta(minutes=5), "o AAAAB esgotou")
    run(eng.handle(text("1", two)), eng.handle(NewComments("example", "1", T0, (comment,))))
    edits = out.getvalue().split("== edit")[1:]
    assert len(edits) == 1
    assert "Cupom: AAAAB" in edits[0]


def test_a_comment_naming_every_code_ends_them_all() -> None:
    eng, out, _ = engine()
    two = "Cupons Mercado Livre\n\nR$ 30 OFF em R$ 299: AAA111\nR$ 50 OFF em R$ 499: BBB222"
    comment = SourceComment(T0 + timedelta(minutes=5), "AAA111 e BBB222 esgotaram, expirou tudo")
    run(eng.handle(text("1", two)), eng.handle(NewComments("example", "1", T0, (comment,))))
    assert out.getvalue().count("== edit") == 2


def test_concurrent_sources_publish_the_same_coupon_once(monkeypatch) -> None:
    other = CONFIG.sources[0].model_copy(update={"id": "other"})
    eng, out, _ = engine(CONFIG.model_copy(update={"sources": (*CONFIG.sources, other)}))
    publisher = eng.publishers["terminal"]
    publish = publisher.publish

    async def slow_publish(destination, message):
        await asyncio.sleep(0)
        return await publish(destination, message)

    monkeypatch.setattr(publisher, "publish", slow_publish)

    async def receive() -> None:
        await asyncio.gather(
            eng.handle(text("1", MELI)), eng.handle(text("2", MELI, source="other"))
        )

    asyncio.run(receive())
    assert out.getvalue().count("== publish") == 1
    assert len(eng.coupons.by_post("example", "1") + eng.coupons.by_post("other", "2")) == 1


def test_next_tick_retries_exhausted_edits_without_republishing(monkeypatch) -> None:
    from uirasu.app.retry import RetryPolicy

    eng, out, clock = engine()
    eng.retry = RetryPolicy(delays=())
    run(eng.handle(text("1", SHOPEE + "\n\nVálido até 15/12")))
    clock.now += timedelta(hours=15)
    publisher = eng.publishers["terminal"]
    edit = publisher.edit
    attempts = []

    async def flaky_edit(publication_id, message):
        attempts.append(publication_id)
        if len(attempts) <= 3:
            raise ConnectionError("offline")
        await asyncio.sleep(0)
        await edit(publication_id, message)

    monkeypatch.setattr(publisher, "edit", flaky_edit)
    with pytest.raises(ConnectionError):
        run(eng.expire_coupons(clock.now))
    assert attempts == ["terminal-1"] * 3
    assert "== edit" not in out.getvalue()

    async def retry_together() -> None:
        counts = await asyncio.gather(eng.expire_coupons(clock.now), eng.expire_coupons(clock.now))
        assert sorted(counts) == [0, 1]

    asyncio.run(retry_together())
    assert asyncio.run(eng.expire_coupons(clock.now)) == 0
    assert attempts == ["terminal-1"] * 4
    assert out.getvalue().count("== publish") == out.getvalue().count("== edit") == 1


def test_repeated_comments_about_an_ended_code_leave_its_sibling_live() -> None:
    eng, out, _ = engine()
    two = "Cupons Mercado Livre\n\nR$ 30 OFF em R$ 299: AAA111\nR$ 50 OFF em R$ 499: BBB222"
    named = SourceComment(T0, "BBB222 acabou")
    run(
        eng.handle(text("1", two)),
        eng.handle(NewComments("example", "1", T0, (named, named))),
        eng.handle(NewComments("example", "1", T0, (named, SourceComment(T0, "acabou")))),
    )
    assert out.getvalue().count("== edit") == 1
    assert "Cupom: BBB222" in out.getvalue().split("== edit")[1]
    assert [c.coupon.code for c in eng.coupons.by_post("example", "1") if not c.ended_at] == [
        "AAA111"
    ]


def test_one_coupon_whose_edit_keeps_failing_does_not_hold_back_the_others(monkeypatch) -> None:
    from uirasu.app.retry import RetryPolicy

    eng, out, clock = engine()
    eng.retry = RetryPolicy(attempts=1)
    run(
        eng.handle(text("1", SHOPEE + "\n\nVálido até 15/12")),
        eng.handle(text("2", MELI + "\n\nVálido até 15/12")),
    )
    clock.now += timedelta(hours=15)
    publisher = eng.publishers["terminal"]
    edit = publisher.edit

    async def first_is_offline(publication_id, message):
        if publication_id == "terminal-1":
            raise ConnectionError("offline")
        await edit(publication_id, message)

    monkeypatch.setattr(publisher, "edit", first_is_offline)
    with pytest.raises(ConnectionError):  # the tick still fails, so the runner logs it
        run(eng.expire_coupons(clock.now))
    assert out.getvalue().count("== edit terminal-2") == 1
    assert [c.ended_at is None for c in eng.coupons.by_post("example", "1")] == [True]
    assert [c.ended_at is None for c in eng.coupons.by_post("example", "2")] == [False]
