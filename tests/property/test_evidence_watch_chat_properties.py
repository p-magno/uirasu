"""Properties of variant suggestions in the chat: only the owner's last shown choice is saved."""

from __future__ import annotations

import itertools
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from uirasu.adapters.memory_watch_chat_sessions import MemoryWatchChatSessions
from uirasu.adapters.sqlite_subscriber_watches import SqliteSubscriberWatchStore
from uirasu.app.evidence_watch_chat import EvidenceWatchChat
from uirasu.app.subscriber_watches import SubscriberWatches
from uirasu.app.watch_suggestions import Alias, Publication, refresh
from uirasu.domain.money import MARKET_BR, Money
from uirasu.domain.offer import Offer
from uirasu.domain.product_key import ProductKey, ProductKeyKind
from uirasu.domain.watch_evidence import VariantIdentity
from uirasu.ports.watch_chat import ButtonTap, ChatText, PrivateChat

pytestmark = pytest.mark.property

NOW = datetime(2026, 12, 17, tzinfo=UTC)
ALIASES = [
    Alias(("runner", c, "42"), VariantIdentity("runner", MARKET_BR, "new", size="42", color=c))
    for c in ("white", "black", "blue")
]


def _rows(alias, drops):
    return [
        Publication(
            Offer(
                " ".join(alias.words),
                Money(Decimal(75 if i in drops else 100), "BRL"),
                MARKET_BR,
                ProductKey(ProductKeyKind.NATIVE, "kabum:123456"),
                "synthetic",
                NOW - timedelta(days=i),
            ),
            str(i),
        )
        for i in range(14)
    ]


def _history(criteria):
    data = {ALIASES[0]: _rows(ALIASES[0], ()), ALIASES[1]: _rows(ALIASES[1], range(3))}
    data[ALIASES[2]] = _rows(ALIASES[2], range(4))
    return refresh(criteria, data, as_of=NOW, checkpoint=1)


class _Owners:
    def owner_of(self, chat):
        return f"owner-{chat.chat_id}"


_ids = itertools.count(1)


def _buttons(reply) -> dict[str, str]:
    """``sg0``, ``sg1`` (toggles by index) and ``ok`` -> the callback data shown."""
    found = {}
    for row in reply.buttons:
        for button in row:
            parts = button.data.split(":")
            found[parts[1] + (parts[3] if len(parts) == 4 else "")] = button.data
    return found


@settings(max_examples=40, deadline=None)
@given(
    taps=st.lists(
        st.tuples(st.sampled_from([1, 2]), st.sampled_from(["sg0", "sg1", "ok"])), max_size=8
    )
)
def test_only_the_owner_saves_and_only_what_was_shown(taps):
    store = SqliteSubscriberWatchStore(":memory:")
    try:
        chat = EvidenceWatchChat(
            SubscriberWatches(store, MARKET_BR, lambda: NOW),
            _Owners(),
            MemoryWatchChatSessions(),
            aliases=ALIASES,
            lookup=_history,
        )
        start = ChatText(next(_ids), PrivateChat(1), "/novo runner white 42")
        shown = chat.handle(start).replies[0]
        chosen: frozenset[str] = frozenset()
        for who, action in taps:
            data = _buttons(shown).get(action)
            if data is None:
                continue
            reply = chat.handle(ButtonTap(next(_ids), PrivateChat(who), data, "cb", 1)).replies[0]
            if who == 1 and action != "ok":
                shown = reply
                chosen = chosen ^ {action}
            if who == 1 and action == "ok":
                break
        assert chat.watches.list("owner-2") == ()
        saved = chat.watches.list("owner-1")
        if saved:
            options = {"sg0": ("runner", "blue", "42"), "sg1": ("runner", "black", "42")}
            assert set(saved[0].draft.variants) == {options[k] for k in chosen}
    finally:
        store.close()
