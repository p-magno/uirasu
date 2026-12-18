"""Synthetic campaigns and editable family selections."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from itertools import count

import pytest
from uirasu.adapters.memory_watch_chat_sessions import MemoryWatchChatSessions
from uirasu.ports.watch_chat import ButtonTap, ChatText, PrivateChat

from uirasu.adapters.sqlite_subscriber_watches import SqliteSubscriberWatchStore
from uirasu.app.evidence_watch_chat import EvidenceWatchChat
from uirasu.app.subscriber_watches import SubscriberWatches
from uirasu.app.watch_suggestions import Alias, Publication, refresh, suggest
from uirasu.domain.money import MARKET_BR, MARKET_US, Money
from uirasu.domain.offer import Offer
from uirasu.domain.product_key import ProductKey, ProductKeyKind
from uirasu.domain.subscriber_watch import WatchDraft
from uirasu.domain.watch_evidence import VariantIdentity

NOW = datetime(2026, 12, 17, tzinfo=UTC)
WHITE, BLACK, RED, BLUE, GREEN = [
    Alias(
        ("runner", color, "42"), VariantIdentity("runner", MARKET_BR, "new", size="42", color=color)
    )
    for color in ("white", "black", "red", "blue", "green")
]
DRAFT = WatchDraft.from_fields(
    {"name": "shoe", "required_words": WHITE.words, "excluded_words": ["case"], "max_price": "75"},
    MARKET_BR,
)


def rows(alias, drops=(), days=14):
    return [
        Publication(
            Offer(
                " ".join(alias.words),
                Money(Decimal(75 - i % 3 if i in drops else 100 + i % 2), "BRL"),
                MARKET_BR,
                ProductKey(ProductKeyKind.NATIVE, "kabum:123456"),
                "synthetic",
                NOW - timedelta(days=i),
            ),
            str(i),
        )
        for i in range(days)
    ]


def preview(data, draft=DRAFT):
    snapshot = refresh(draft.criteria, data, as_of=NOW, checkpoint=1)
    return suggest("alice", draft, 1, list(data), snapshot, as_of=NOW)


def test_window_ranking_and_opt_in():
    data = {
        WHITE: rows(WHITE),
        BLACK: rows(BLACK, range(3)),
        RED: rows(RED, range(1, 4)),
        BLUE: rows(BLUE, range(4)),
        GREEN: rows(GREEN, range(2, 5)),
    }
    result = preview(data)
    assert [o.words for o in result.options] == [BLUE.words, BLACK.words, RED.words]
    option = result.options[1]
    assert (option.common_days, option.promotion_days, option.original_days) == (14, 3, 0)
    assert option.summary.window_days == 45
    assert option.summary.sample_count == 14
    assert option.summary.minimum.amount == 73
    assert option.summary.median.amount == 100
    assert result.accept("alice", DRAFT, 1, choices=()).draft == DRAFT
    assert result.accept("alice", DRAFT, 1, choices=(2, 2)).draft.variants == (BLACK.words,)
    for owner, rev, index in [("bob", 1, 1), ("alice", 2, 1), ("alice", 1, 0), ("alice", 1, 4)]:
        with pytest.raises(ValueError, match=r"preview|suggestion"):
            result.accept(owner, DRAFT, rev, choices=(index,))


@pytest.mark.parametrize(
    "candidate",
    [
        rows(BLACK, range(3), 13),
        rows(BLACK, range(2)),
        rows(BLACK),
        [replace(r, campaign="shared") for r in rows(BLACK, range(3))],
        [
            replace(r, offer=replace(r.offer, title=r.offer.title + " case"))
            for r in rows(BLACK, range(3))
        ],
        [replace(r, exclude_from_baseline=True) for r in rows(BLACK, range(3))],
        rows(BLACK, range(46, 49), 60),
    ],
)
def test_abstains(candidate):
    assert preview({WHITE: rows(WHITE), BLACK: candidate}).reason == "insufficient"


def test_checkpoint_correction_and_fallback():
    aliases = [WHITE, BLACK]
    snapshot = refresh(
        DRAFT.criteria, {WHITE: rows(WHITE), BLACK: rows(BLACK, range(3))}, as_of=NOW, checkpoint=1
    )
    assert refresh(DRAFT.criteria, {}, as_of=NOW, checkpoint=1, previous=snapshot) is snapshot
    corrected = refresh(DRAFT.criteria, {BLACK: []}, as_of=NOW, checkpoint=2, previous=snapshot)
    assert corrected.aggregates[WHITE] is snapshot.aggregates[WHITE]
    assert suggest("alice", DRAFT, 1, aliases, corrected, as_of=NOW).reason == "insufficient"
    assert suggest("alice", DRAFT, 1, aliases, None, as_of=NOW).reason == "unavailable"
    assert (
        suggest("alice", DRAFT, 1, aliases, snapshot, as_of=NOW + timedelta(days=1)).reason
        == "stale"
    )
    for variant in [
        replace(WHITE.variant, color=None),
        replace(WHITE.variant, family="runner pro"),
    ]:
        assert (
            suggest(
                "alice", DRAFT, 1, [*aliases, Alias(WHITE.words, variant)], snapshot, as_of=NOW
            ).reason
            == "clarify"
        )


def test_reposts_and_campaign_returns():
    repeated = rows(BLACK, range(3))
    repeated[:3] = [
        replace(row, offer=replace(row.offer, price=repeated[0].offer.price))
        for row in repeated[:3]
    ]
    assert not preview({WHITE: rows(WHITE), BLACK: repeated}).options
    regular = rows(WHITE)
    future = replace(
        regular[0], offer=replace(regular[0].offer, observed_at=NOW + timedelta(days=1))
    )
    assert preview({WHITE: [*regular, future], BLACK: rows(BLACK, range(3))}).options
    assert not preview({WHITE: rows(WHITE, range(3)), BLACK: rows(BLACK, range(3))}).options
    assert not preview(
        {WHITE: regular, BLACK: rows(BLACK, range(3))},
        replace(DRAFT, criteria=replace(DRAFT.criteria, max_price=Money(Decimal(72), "BRL"))),
    ).options


def test_refresh_requires_complete_rollover():
    data = {WHITE: rows(WHITE)}
    snapshot = refresh(DRAFT.criteria, data, as_of=NOW, checkpoint=1)
    for when, checkpoint in [(NOW, 0), (NOW + timedelta(days=1), 2)]:
        with pytest.raises(ValueError, match=r"checkpoint|incomplete"):
            refresh(DRAFT.criteria, {}, as_of=when, checkpoint=checkpoint, previous=snapshot)
    newer = refresh(
        DRAFT.criteria, data, as_of=NOW + timedelta(days=1), checkpoint=2, previous=snapshot
    )
    assert newer.checkpoint == 2
    with pytest.raises(ValueError, match="campaign"):
        replace(data[WHITE][0], campaign="").observation(WHITE.variant)


def test_unknown_aliases_and_invalid_alternatives():
    for color in (None, "--", "red"):
        alias = replace(WHITE, variant=replace(WHITE.variant, color=color))
        foreign = replace(WHITE, variant=replace(WHITE.variant, market=MARKET_US))
        assert suggest("alice", DRAFT, 1, [alias, foreign], None, as_of=NOW).reason == "clarify"
    for variants in ((BLACK.words,) * 4, ("black",)):
        with pytest.raises(ValueError, match="variant"):
            replace(DRAFT, variants=variants)


def test_reference_before_window_and_common_days_only():
    # The first three in-window prices need earlier samples outside the display.
    recent = rows(BLACK, (11, 12, 13))
    history = rows(BLACK, days=55)[50:]
    assert not preview({WHITE: rows(WHITE), BLACK: recent}).options
    option = preview({WHITE: rows(WHITE), BLACK: recent + history}).options[0]
    assert option.summary.sample_count == 14
    assert option.promotion_days == 3
    assert not preview({WHITE: rows(WHITE), BLACK: rows(BLACK, (14, 15, 16), days=25)}).options


def test_unverified_price_changes_and_alias_scope():
    # Coverage and different prices alone do not establish a qualifying drop.
    unlimited = replace(DRAFT, criteria=replace(DRAFT.criteria, max_price=None))
    assert not preview({WHITE: rows(WHITE), BLACK: rows(BLACK)}, unlimited).options
    for alias in (
        replace(BLACK, variant=replace(BLACK.variant, edition="pro")),
        replace(BLACK, words=("runner", "black")),
    ):
        assert not preview({WHITE: rows(WHITE), alias: rows(alias, range(3))}).options


white, black, now = WHITE, BLACK, NOW
cmd = "/novo runner white 42; até: 75"


class Owners:
    def owner_of(self, chat):
        return "alice" if chat.chat_id == 1 else "bob"


@pytest.fixture
def chat(tmp_path):
    store = SqliteSubscriberWatchStore(tmp_path / "family.db")

    def lookup(criteria):
        return refresh(
            criteria, {white: rows(white), black: rows(black, range(3))}, as_of=now, checkpoint=1
        )

    try:
        yield EvidenceWatchChat(
            SubscriberWatches(store, MARKET_BR, lambda: now),
            Owners(),
            MemoryWatchChatSessions(),
            aliases=(white, black),
            lookup=lookup,
        )
    finally:
        store.close()


ids = count(1)


def send(chat, data, who=1):
    i = next(ids)
    update = (
        ChatText(i, PrivateChat(who), data)
        if data.startswith("/")
        else ButtonTap(i, PrivateChat(who), data, str(i), 1)
    )
    return chat.handle(update).replies[0]


def button(reply, verb):
    return next(b.data for line in reply.buttons for b in line if f":{verb}:" in b.data)


def test_real_preview(chat):
    initial = send(chat, cmd)
    assert "14 dias comuns" in initial.text
    assert "3 dias de promoção" in initial.text
    toggle = button(initial, "sg")
    send(chat, toggle, 2)
    accepted = send(chat, toggle)
    send(chat, toggle)
    send(chat, button(initial, "ok"))
    save = button(accepted, "ok")
    send(chat, save, 2)
    assert not chat.watches.list("bob")
    assert not chat.watches.list("alice")
    send(chat, save)
    send(chat, save)
    (watch,) = chat.watches.list("alice")
    assert watch.draft.variants == (black.words,)
    assert watch.draft.criteria.required_words == white.words
    edit = send(chat, "/editar 1 nome: change")
    edited = send(chat, button(edit, "sg"))
    chat.watches.pause("alice", watch.id, expected_revision=watch.revision)
    send(chat, button(edited, "ok"))
    assert chat.watches.get("alice", watch.id).draft == watch.draft


@pytest.mark.parametrize(
    "change", ["owner", "revision", "fields", "target", "unknown", "expired", "replaced", "stale"]
)
def test_invalid(chat, change):
    accepted = send(chat, button(send(chat, cmd), "sg"))
    session = chat._session("alice")
    p = session.pending
    if change == "replaced":
        send(chat, cmd)
    elif change == "expired":
        chat.watches.clock = lambda: now + timedelta(days=2)
    else:
        changes = {
            "owner": dict(preview=replace(p.preview, owner="bob")),
            "revision": dict(preview=replace(p.preview, revision=0)),
            "fields": dict(fields={**p.fields, "name": "other"}),
            "target": dict(expected_revision=99),
            "unknown": dict(accepted=frozenset({"fake"})),
            "stale": dict(
                preview=replace(
                    p.preview,
                    summary=replace(p.preview.summary, window_end=now - timedelta(days=1)),
                )
            ),
        }
        chat._save_session("alice", replace(session, pending=replace(p, **changes[change])))
    send(chat, button(accepted, "ok"))
    assert not chat.watches.list("alice")


def test_opt_out_and_outage(chat):
    on = send(chat, button(send(chat, cmd), "sg"))
    off = send(chat, button(on, "sg"))
    send(chat, button(off, "ok"))

    def offline(criteria):
        raise OSError

    chat.lookup = offline
    send(chat, button(send(chat, cmd), "ok"))
    assert [w.draft.variants for w in chat.watches.list("alice")] == [(), ()]


def test_edit_and_cancel(chat):
    send(chat, button(send(chat, cmd), "ok"))
    (original,) = chat.watches.list("alice")
    assert not original.draft.variants
    chosen = send(chat, button(send(chat, "/editar 1 nome: edit"), "sg"))
    send(chat, button(chosen, "no"))
    send(chat, button(chosen, "ok"))
    assert chat.watches.list("alice") == (original,)
    chosen = send(chat, button(send(chat, "/editar 1 nome: edit"), "sg"))
    send(chat, button(chosen, "ok"))
    (edited,) = chat.watches.list("alice")
    assert edited.id == original.id
    assert edited.revision == original.revision + 1
    assert edited.draft.variants == (black.words,)
    assert edited.draft.name == "edit"


def test_polling_to_suggested_watch_on_real_store(chat, tmp_path):
    import asyncio

    from uirasu.adapters.telegram_watch_chat import TelegramWatchChat

    actions = [cmd]
    received = []

    async def telegram(url, body):
        if url.endswith("/getUpdates"):
            n = len(received) + 1
            sender = {"id": 1, "is_bot": False}
            msg = {"chat": {"type": "private", "id": 1}, "message_id": 2}
            if n == 1:
                action = {"message": {**msg, "from": sender, "text": actions.pop()}}
            else:
                action = {
                    "callback_query": {
                        "id": str(n),
                        "from": sender,
                        "message": msg,
                        "data": actions.pop(),
                    }
                }
            return 200, {"ok": True, "result": [{"update_id": n, **action}]}
        if url.endswith("/answerCallbackQuery"):
            return 200, {"ok": True}
        assert body["chat_id"] == 1
        received.append(body["text"])
        if len(received) < 3:
            verb = ":sg:" if len(received) == 1 else ":ok:"
            buttons = body["reply_markup"]["inline_keyboard"]
            actions.append(
                next(
                    b["callback_data"] for row in buttons for b in row if verb in b["callback_data"]
                )
            )
        return 200, {"ok": True}

    poller = TelegramWatchChat("synthetic", chat.handle, telegram).poller(tmp_path)
    asyncio.run(poller.run(passes=3))
    assert len(received) == 3
    assert "45 dias" in received[0]
    (saved,) = chat.watches.list("alice")
    assert saved.draft.variants == (BLACK.words,)
    assert not chat.watches.list("bob")
