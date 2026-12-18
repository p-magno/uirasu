"""Variant suggestions inside the watch chat, on a real watch store (#208, issue #207).

Synthetic campaigns, owners, chats and Telegram traffic only.
"""

from __future__ import annotations

import asyncio
import itertools
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from uirasu.adapters.memory_watch_chat_sessions import MemoryWatchChatSessions
from uirasu.adapters.sqlite_subscriber_watches import SqliteSubscriberWatchStore
from uirasu.adapters.telegram_watch_chat import TelegramWatchChat
from uirasu.app.delivery import DeliveryQueues
from uirasu.app.evidence_watch_chat import EvidenceWatchChat
from uirasu.app.subscriber_watches import SubscriberWatches
from uirasu.app.watch_suggestions import Alias, Publication, refresh
from uirasu.domain.money import MARKET_BR, Money
from uirasu.domain.offer import Offer
from uirasu.domain.product_key import ProductKey, ProductKeyKind
from uirasu.domain.watch_evidence import VariantIdentity
from uirasu.formatting.watch_chat_texts import PT_BR_CHAT as T
from uirasu.ports.watch_chat import ButtonTap, ChatText, PrivateChat

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 17, tzinfo=UTC)
WHITE, BLACK = [
    Alias(
        ("runner", color, "42"), VariantIdentity("runner", MARKET_BR, "new", size="42", color=color)
    )
    for color in ("white", "black")
]
NEW = "/novo runner white 42; até: 75"
ALICE, BRUNO = 1, 2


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


class Owners:
    def owner_of(self, chat):
        return "alice" if chat.chat_id == ALICE else "bruno"


def history(criteria):
    data = {WHITE: rows(WHITE), BLACK: rows(BLACK, range(3))}
    return refresh(criteria, data, as_of=NOW, checkpoint=1)


@pytest.fixture
def chat(tmp_path):
    store = SqliteSubscriberWatchStore(tmp_path / "family.db")
    try:
        yield EvidenceWatchChat(
            SubscriberWatches(store, MARKET_BR, lambda: NOW),
            Owners(),
            MemoryWatchChatSessions(),
            aliases=[WHITE, BLACK],
            lookup=history,
        )
    finally:
        store.close()


_ids = itertools.count(1)


def send(chat, data, who=ALICE):
    """A command or a button tap; returns the first reply."""
    i = next(_ids)
    if data.startswith("/"):
        update = ChatText(i, PrivateChat(who), data)
    else:
        update = ButtonTap(i, PrivateChat(who), data, str(i), 1)
    return chat.handle(update).replies[0]


def button(reply, verb):
    return next(b.data for row in reply.buttons for b in row if f":{verb}:" in b.data)


def test_a_summary_shows_the_evidence_and_saves_only_tapped_variants(chat):
    summary = send(chat, NEW)
    assert "Original em 45 dias" in summary.text
    assert "14 dias comuns" in summary.text
    assert "3 dias de promoção" in summary.text
    assert T.EVIDENCE_SAVE_ORIGINAL in summary.text
    toggle = button(summary, "sg")
    send(chat, toggle, BRUNO)  # another owner's tap is refused
    chosen = send(chat, toggle)
    assert T.EVIDENCE_SAVE_EITHER.format(choices="runner black 42") in chosen.text
    send(chat, toggle)  # the toggle's token was replaced: this tap is stale
    send(chat, button(summary, "ok"))  # neither can the first [Save] confirm the new selection
    save = button(chosen, "ok")
    send(chat, save, BRUNO)
    assert not chat.watches.list("bruno")
    assert not chat.watches.list("alice")
    send(chat, save)
    send(chat, save)  # a repeated [Save] saves once
    (watch,) = chat.watches.list("alice")
    assert watch.draft.variants == (BLACK.words,)
    assert watch.draft.criteria.required_words == WHITE.words


def test_an_edit_keeps_the_watch_it_was_shown_for(chat):
    send(chat, button(send(chat, NEW), "ok"))
    (original,) = chat.watches.list("alice")
    assert not original.draft.variants
    edit = send(chat, "/editar 1 nome: troca")
    assert T.EVIDENCE_REPLACES in edit.text
    chosen = send(chat, button(edit, "sg"))
    send(chat, button(chosen, "no"))
    send(chat, button(chosen, "ok"))
    assert chat.watches.list("alice") == (original,)
    chosen = send(chat, button(send(chat, "/editar 1 nome: troca"), "sg"))
    send(chat, button(chosen, "ok"))
    (edited,) = chat.watches.list("alice")
    assert (edited.id, edited.revision) == (original.id, original.revision + 1)
    assert edited.draft.variants == (BLACK.words,)
    assert edited.draft.name == "troca"
    stale = send(chat, button(send(chat, "/editar 1 nome: outra"), "sg"))
    chat.watches.pause("alice", edited.id, expected_revision=edited.revision)
    send(chat, button(stale, "ok"))
    assert chat.watches.get("alice", edited.id).draft == edited.draft


@pytest.mark.parametrize(
    "change", ["owner", "revision", "fields", "target", "unknown", "expired", "replaced", "stale"]
)
def test_a_selection_that_no_longer_matches_saves_nothing(chat, change):
    chosen = send(chat, button(send(chat, NEW), "sg"))
    session = chat._session("alice")
    pending = session.pending
    if change == "replaced":
        send(chat, NEW)
    elif change == "expired":
        chat.watches.clock = lambda: NOW + timedelta(days=2)
    else:
        preview = pending.preview
        changes = {
            "owner": {"preview": replace(preview, owner="bruno")},
            "revision": {"preview": replace(preview, revision=0)},
            "fields": {"fields": {**pending.fields, "name": "outro"}},
            "target": {"expected_revision": 99},
            "unknown": {"accepted": frozenset({"fake"})},
            "stale": {
                "preview": replace(
                    preview, summary=replace(preview.summary, window_end=NOW - timedelta(days=1))
                )
            },
        }
        chat._save_session("alice", replace(session, pending=replace(pending, **changes[change])))
    reply = send(chat, button(chosen, "ok"))
    assert not chat.watches.list("alice")
    assert T.EXPIRED in reply.text


def test_without_history_setup_stays_manual(chat, caplog):
    def offline(criteria):
        raise OSError("history offline")

    chat.lookup = offline
    summary = send(chat, NEW)
    assert T.EVIDENCE_UNAVAILABLE in summary.text
    assert not any(":sg:" in b.data for row in summary.buttons for b in row)
    send(chat, button(summary, "ok"))
    assert [w.draft.variants for w in chat.watches.list("alice")] == [()]
    assert "history offline" not in caplog.text

    chat.lookup = lambda criteria: None
    assert T.EVIDENCE_UNAVAILABLE in send(chat, NEW).text
    assert T.EVIDENCE_CLARIFY in send(chat, "/novo tênis branco").text


def test_a_toggle_off_saves_the_original_and_other_actions_are_untouched(chat):
    on = send(chat, button(send(chat, NEW), "sg"))
    off = send(chat, button(on, "sg"))
    send(chat, button(off, "ok"))
    (watch,) = chat.watches.list("alice")
    assert not watch.draft.variants
    removal = send(chat, "/excluir 1")
    assert "Original em" not in removal.text
    send(chat, button(removal, "ok"))
    assert not chat.watches.list("alice")


def test_bad_wiring_and_stale_toggles():
    with pytest.raises(ValueError, match="aliases and lookup"):
        EvidenceWatchChat(
            None, Owners(), MemoryWatchChatSessions(), suggestions=object(), lookup=history
        )  # type: ignore[arg-type]


def test_toggles_need_their_own_preview(chat):
    summary = send(chat, NEW)
    token = button(summary, "sg").split(":")[2]
    assert T.EXPIRED in send(chat, f"w1:sg:{token}:9").text
    session = chat._session("alice")
    chat._save_session("alice", replace(session, pending=replace(session.pending, preview=None)))
    assert T.EXPIRED in send(chat, f"w1:sg:{token}:0").text
    assert T.EXPIRED in send(chat, f"w1:sg:{token}:0", BRUNO).text


def test_polling_to_a_suggested_watch(chat, tmp_path):
    """Long polling -> chat -> sendMessage/editMessageText with the inline keyboard."""
    actions = [NEW]
    received = []
    message = {"chat": {"type": "private", "id": ALICE}, "message_id": 2}
    sender = {"id": ALICE, "is_bot": False}

    async def telegram(url, body):
        method = url.rsplit("/", 1)[1]
        if method == "getUpdates":
            n = len(received) + 1
            if n == 1:
                event = {"message": {**message, "from": sender, "text": actions.pop()}}
            else:
                tap = {"id": str(n), "from": sender, "message": message, "data": actions.pop()}
                event = {"callback_query": tap}
            return 200, {"ok": True, "result": [{"update_id": n, **event}]}
        if method == "answerCallbackQuery":
            return 200, {"ok": True}
        assert body["chat_id"] == ALICE
        received.append(body["text"])
        if len(received) < 3:
            verb = ":sg:" if len(received) == 1 else ":ok:"
            keyboard = body["reply_markup"]["inline_keyboard"]
            actions.append(
                next(
                    b["callback_data"]
                    for row in keyboard
                    for b in row
                    if verb in b["callback_data"]
                )
            )
        return 200, {"ok": True}

    queues = DeliveryQueues(0.001, 0.001)
    bot = TelegramWatchChat("123:sintetico", chat.handle, queues, telegram)
    asyncio.run(bot.poller(tmp_path).run(passes=3))
    assert len(received) == 3
    assert "45 dias" in received[0]
    (saved,) = chat.watches.list("alice")
    assert saved.draft.variants == (BLACK.words,)
    assert not chat.watches.list("bruno")


def test_alert_text_previews_still_work_with_evidence(chat):
    """/mensagem uses WatchChat's own preview; the evidence bridge must not shadow it."""
    send(chat, button(send(chat, NEW), "ok"))
    reply = send(chat, "/mensagem 1 Achei {product}!")
    assert "Achei runner white 42!" in reply.text
    assert T.CURRENT_DEFAULT.split("{")[0] in send(chat, "/mensagem 1").text


def test_an_edit_without_evidence_keeps_the_family_and_says_so(chat):
    chosen = send(chat, button(send(chat, NEW), "sg"))
    send(chat, button(chosen, "ok"))
    (family,) = chat.watches.list("alice")
    assert family.draft.variants == (BLACK.words,)

    def offline(criteria):
        raise OSError("history offline")

    chat.lookup = offline
    edit = send(chat, "/editar 1 nome: troca")
    assert T.EVIDENCE_KEEPS in edit.text
    assert T.EVIDENCE_REPLACES not in edit.text
    send(chat, button(edit, "ok"))
    (edited,) = chat.watches.list("alice")
    assert edited.draft.name == "troca"
    assert edited.draft.variants == family.draft.variants


def test_a_variant_dropped_by_newer_evidence_cannot_be_confirmed(chat):
    chosen = send(chat, button(send(chat, NEW), "sg"))

    def moved_on(criteria):  # the next checkpoint: black no longer has promotion days
        data = {WHITE: rows(WHITE), BLACK: rows(BLACK)}
        return refresh(criteria, data, as_of=NOW, checkpoint=2)

    chat.lookup = moved_on
    reply = send(chat, button(chosen, "ok"))
    assert T.EXPIRED in reply.text
    assert not chat.watches.list("alice")
