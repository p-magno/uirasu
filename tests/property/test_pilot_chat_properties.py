"""Properties of the pilot door and the Telegram decoding (ADR 0086, issue #207)."""

from __future__ import annotations

import itertools
from datetime import UTC, datetime

import pytest
from hypothesis import given
from hypothesis import strategies as st

from uirasu.adapters.memory_subscribers import InMemorySubscriberRegistry
from uirasu.adapters.telegram_watch_chat import decode, membership
from uirasu.app.pilot_chat import InviteCode, PilotChat
from uirasu.ports.watch_chat import ButtonTap, ChatResponse, ChatText, PrivateChat

pytestmark = pytest.mark.property

T0 = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)
CODE = "convite-sintetico-01"
_codes = st.text(
    alphabet=st.characters(blacklist_categories=("Cs", "Zs", "Cc", "Zl", "Zp")),
    min_size=8,
    max_size=40,
)
_ids = itertools.count(1)


@given(code=_codes, typed=st.text(max_size=60))
def test_an_invite_matches_exactly_its_own_text(code, typed):
    invite = InviteCode(code)
    assert invite.matches(code)
    assert invite.matches(typed) is (typed.strip() == code)


class _Never:
    def handle(self, update):  # pragma: no cover - reaching it is the failure
        raise AssertionError("an outsider reached the watch chat")


@given(
    texts=st.lists(st.text(max_size=80), max_size=6),
    taps=st.lists(st.text(min_size=1, max_size=40), max_size=3),
)
def test_without_the_code_nobody_is_stored_or_reaches_the_watch_chat(texts, taps):
    registry = InMemorySubscriberRegistry()
    pilot = PilotChat(registry, _Never(), InviteCode(CODE), lambda: T0)
    chat = PrivateChat(4242)
    for body in texts:
        if CODE in body:
            continue
        response = pilot.handle(ChatText(next(_ids), chat, body))
        assert isinstance(response, ChatResponse)
    for data in taps:
        pilot.handle(ButtonTap(next(_ids), chat, data, "cb"))
    assert len(registry) == 0


_json = st.recursive(
    st.none() | st.booleans() | st.integers(-(2**40), 2**40) | st.text(max_size=20),
    lambda inner: (
        st.lists(inner, max_size=4) | st.dictionaries(st.text(max_size=12), inner, max_size=5)
    ),
    max_leaves=25,
)
_keys = st.sampled_from(
    ["update_id", "message", "callback_query", "my_chat_member", "chat", "from"]
)


@given(st.dictionaries(_keys, _json, max_size=4))
def test_decoding_never_raises_and_never_crosses_chats(update):
    decoded = decode(update)
    if decoded is not None:
        event = update.get("callback_query") or update["message"]
        assert decoded.chat.chat_id == event["from"]["id"]
    change = membership(update)
    if change is not None:
        assert change[0].chat_id == update["my_chat_member"]["from"]["id"]
