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


class _StrictStore(SqliteSubscriberWatchStore):
    """Refuses pause, resume and delete without a positive revision, as the #202 review will."""

    @staticmethod
    def _require(expected_revision: object) -> None:
        if type(expected_revision) is not int or expected_revision < 1:
            raise AssertionError(f"missing revision: {expected_revision!r}")

    def pause(self, owner, watch_id, *, now, expected_revision=None):
        self._require(expected_revision)
        return super().pause(owner, watch_id, now=now, expected_revision=expected_revision)

    def resume(self, owner, watch_id, *, now, expected_revision=None):
        self._require(expected_revision)
        return super().resume(owner, watch_id, now=now, expected_revision=expected_revision)

    def delete(self, owner, watch_id, *, expected_revision=None):
        self._require(expected_revision)
        return super().delete(owner, watch_id, expected_revision=expected_revision)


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


_STEP = st.one_of(
    _TEXT.map(lambda t: ("text", t)),
    _DATA.map(lambda d: ("tap", d)),
    st.integers(min_value=0, max_value=20).map(lambda i: ("press", i)),
    st.sampled_from(
        [
            "/novo notebook; até: 500",
            "/alertas",
            "/pausar 1",
            "/retomar 1",
            "/excluir 1",
            "/editar 1 até: 300",
        ]
    ).map(lambda t: ("text", t)),
)


@given(st.lists(_STEP, max_size=16))
@settings(max_examples=200, deadline=None, suppress_health_check=[HealthCheck.too_slow])
def test_any_sequence_of_updates_is_answered_and_stays_with_its_owner(steps) -> None:
    """Random texts, random button data and real buttons of the last reply (``press``).

    The store refuses a pause, resume or delete without a positive revision, so any flow
    that forgets it fails here.
    """
    store = _StrictStore(":memory:")
    try:
        bot = _bot(store)
        bot.watches.create("owner-1002", {"name": "b", "required_words": ["b"]}, request_id="r")
        bruno_before = bot.watches.list("owner-1002")
        ids = itertools.count(1)
        shown: list[str] = []
        for kind, value in steps:
            if kind == "text":
                response = bot.handle(ChatText(next(ids), ALICE, value))
                assert response.tap_answer is None
            else:
                if kind == "press":
                    if not shown:
                        continue
                    value = shown[value % len(shown)]
                response = bot.handle(ButtonTap(next(ids), ALICE, value, "cb", 7))
                assert response.tap_answer is not None
            assert response.replies
            shown = [b.data for r in response.replies for row in r.buttons for b in row]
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
