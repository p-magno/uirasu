"""Properties of the watch chat: no input breaks it or reaches another owner (issue #207)."""

from __future__ import annotations

import itertools
from datetime import UTC, datetime

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from uirasu.adapters.memory_watch_chat_sessions import MemoryWatchChatSessions
from uirasu.adapters.sqlite_subscriber_watches import SqliteSubscriberWatchStore
from uirasu.app.subscriber_watches import SubscriberWatches
from uirasu.app.watch_chat import ChatInputError, WatchChat, parse_words
from uirasu.domain.money import MARKET_BR
from uirasu.domain.watch import WatchCriteria
from uirasu.ports.watch_chat import ButtonTap, ChatText, PrivateChat

pytestmark = pytest.mark.property

T0 = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)
ALICE, BRUNO = PrivateChat(1001), PrivateChat(1002)


class _Owners:
    def owner_of(self, chat: PrivateChat) -> str:
        return f"owner-{chat.chat_id}"


def _bot(store: SqliteSubscriberWatchStore) -> WatchChat:
    return WatchChat(
        SubscriberWatches(store, MARKET_BR, clock=lambda: T0), _Owners(), MemoryWatchChatSessions()
    )


_VERBS = st.sampled_from(
    [
        "menu",
        "list",
        "new",
        "skip",
        "stop",
        "dflt",
        "ok",
        "no",
        "sg",
        "show",
        "pause",
        "resume",
        "del",
        "edit",
        "ef",
        "msg",
        "zap",
    ]
)
_DATA = st.one_of(
    st.text(max_size=64),
    st.builds(
        lambda verb, rest: ":".join(["w1", verb, *rest]),
        _VERBS,
        st.lists(st.text(alphabet="abc019wxcn-_:", max_size=34), max_size=3),
    ),
)
_TEXT = st.one_of(
    st.text(max_size=200),
    st.builds(
        lambda command, rest: f"/{command} {rest}",
        st.sampled_from(["novo", "editar", "pausar", "retomar", "excluir", "mensagem", "alertas"]),
        st.text(max_size=80),
    ),
)


@given(
    st.lists(
        st.one_of(_TEXT.map(lambda t: ("text", t)), _DATA.map(lambda d: ("tap", d))), max_size=12
    )
)
@settings(max_examples=150, deadline=None, suppress_health_check=[HealthCheck.too_slow])
def test_any_sequence_of_updates_is_answered_and_stays_with_its_owner(steps) -> None:
    store = SqliteSubscriberWatchStore(":memory:")
    try:
        bot = _bot(store)
        bot.watches.create("owner-1002", {"name": "b", "required_words": ["b"]}, request_id="r")
        bruno_before = bot.watches.list("owner-1002")
        ids = itertools.count(1)
        for kind, value in steps:
            if kind == "text":
                response = bot.handle(ChatText(next(ids), ALICE, value))
                assert response.tap_answer is None
            else:
                response = bot.handle(ButtonTap(next(ids), ALICE, value, "cb", 7))
                assert response.tap_answer is not None
            assert response.replies
        assert bot.watches.list("owner-1002") == bruno_before
    finally:
        store.close()


@given(st.text(max_size=300))
def test_parsed_words_are_always_valid_criteria(text) -> None:
    try:
        words = parse_words(text)
    except ChatInputError:
        return
    WatchCriteria(market=MARKET_BR, required_words=tuple(words))
