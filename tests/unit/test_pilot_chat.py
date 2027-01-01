"""The pilot's door: invite code, /start, /parar and blocking (ADR 0086, ADR 0087, issue #207).

Synthetic Telegram ids and a synthetic invite code only; the watch store is SQLite in memory.
"""

from __future__ import annotations

import itertools
from datetime import UTC, datetime, timedelta
from typing import ClassVar

import pytest

from uirasu.adapters.memory_feature_flags import InMemoryFeatureFlags
from uirasu.adapters.memory_subscribers import InMemorySubscriberRegistry
from uirasu.adapters.memory_watch_chat_sessions import MemoryWatchChatSessions
from uirasu.adapters.sqlite_subscriber_watches import SqliteSubscriberWatchStore
from uirasu.app.pilot_chat import (
    InviteCode,
    PilotChat,
    RegistryAddressBook,
    RegistryOwners,
    unchecked_alerts_gate,
    watch_chat_gate,
)
from uirasu.app.subscriber_watches import SubscriberWatches
from uirasu.app.watch_chat import WatchChat
from uirasu.domain.money import MARKET_BR
from uirasu.domain.routing import DestinationKind
from uirasu.formatting.watch_chat_texts import PT_BR_CHAT as T
from uirasu.ports.feature_flags import FLAG_UNCHECKED_ALERTS, FLAG_WATCH_CHAT
from uirasu.ports.subscribers import Subscriber, SubscriberRegistry
from uirasu.ports.watch_chat import ButtonTap, ChatText, PrivateChat

pytestmark = pytest.mark.unit

T0 = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)
CODE = "convite-sintetico-01"
ANA = PrivateChat(501)
BIA = PrivateChat(502)


class Clock:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def pilot():
    store = SqliteSubscriberWatchStore(":memory:")
    clock = Clock()
    names = (f"s-{n:016x}" for n in itertools.count(1))
    registry = InMemorySubscriberRegistry(owner_factory=lambda: next(names))
    chat = WatchChat(
        SubscriberWatches(store, MARKET_BR, clock),
        RegistryOwners(registry),
        MemoryWatchChatSessions(),
    )
    yield PilotChat(registry, chat, InviteCode(CODE), clock)
    store.close()


_ids = itertools.count(1)


def say(pilot: PilotChat, chat: PrivateChat, text: str):
    return pilot.handle(ChatText(next(_ids), chat, text))


def tap(pilot: PilotChat, chat: PrivateChat, data: str):
    return pilot.handle(ButtonTap(next(_ids), chat, data, f"cb-{next(_ids)}", 7))


def text_of(response) -> str:
    return "\n".join(reply.text for reply in response.replies)


# -- invite code --------------------------------------------------------------------------------


def test_invite_code_matches_only_itself_and_hides_its_value():
    invite = InviteCode(f"  {CODE}\n")
    assert invite.matches(CODE)
    assert invite.matches(f" {CODE} ")
    assert not invite.matches(CODE.upper())
    assert not invite.matches(CODE[:-1])
    assert not invite.matches("")
    assert CODE not in repr(invite)
    assert not hasattr(invite, "__dict__")


@pytest.mark.parametrize("bad", ["", "curto", "com espaco no meio", " " * 12])
def test_an_invite_code_is_long_and_has_no_spaces(bad):
    with pytest.raises(ValueError, match="at least 8") as error:
        InviteCode(bad)
    assert bad.strip() == "" or bad not in str(error.value)


def test_an_invite_code_is_text():
    with pytest.raises(TypeError):
        InviteCode(12345678)  # type: ignore[arg-type]


# -- joining ------------------------------------------------------------------------------------


def test_without_a_code_nothing_is_stored(pilot):
    for message in ("/start", "oi", "/novo tênis", "/alertas", "/start   "):
        assert text_of(say(pilot, ANA, message)) == T.INVITE_NEEDED
    response = tap(pilot, ANA, "w1:list")
    assert text_of(response) == T.INVITE_NEEDED
    assert response.tap_answer is not None
    assert response.tap_answer.text == T.INVITE_NEEDED
    assert text_of(say(pilot, ANA, "/start codigo-errado-123")) == T.INVITE_INVALID
    assert text_of(say(pilot, ANA, "/parar")) == T.INVITE_NEEDED
    assert pilot.registry.find(ANA.chat_id) is None
    assert len(pilot.registry) == 0  # type: ignore[arg-type]


def test_a_valid_code_registers_once_and_opens_the_watch_chat(pilot):
    welcome = say(pilot, ANA, f"/start {CODE}")
    assert text_of(welcome).startswith(T.WELCOME)
    assert T.HELP in text_of(welcome)
    assert [b.data for b in welcome.replies[0].buttons[0]] == ["w1:new", "w1:list"]
    joined = pilot.registry.find(ANA.chat_id)
    assert joined is not None
    assert joined.active
    assert joined.joined_at == T0
    pilot.clock.now = T0 + timedelta(hours=1)  # type: ignore[attr-defined]
    say(pilot, ANA, f"/start@uirasu_bot {CODE}")
    assert pilot.registry.find(ANA.chat_id) == joined  # a replay changes nothing
    assert "air force" in text_of(say(pilot, ANA, '/novo tênis "air force"; até: 450'))
    assert pilot.registry.find(BIA.chat_id) is None


def test_the_code_never_reaches_the_watch_chat(pilot):
    class Spy:
        seen: ClassVar[list] = []

        def handle(self, update):
            self.seen.append(update)
            raise AssertionError("not for the watch chat")

    pilot.watch_chat = Spy()
    say(pilot, ANA, f"/start {CODE}")
    say(pilot, ANA, "/start")
    assert Spy.seen == []


# -- stopping and coming back ------------------------------------------------------------------


def test_stop_keeps_watches_and_start_without_code_brings_them_back(pilot):
    say(pilot, ANA, f"/start {CODE}")
    owner = pilot.registry.find(ANA.chat_id).owner
    pilot.watch_chat.watches.create(
        owner, {"name": "Tênis", "required_words": ["tênis"]}, request_id="r1"
    )
    assert text_of(say(pilot, ANA, "/parar")) == T.STOPPED
    stopped = pilot.registry.find(ANA.chat_id)
    assert stopped.stopped_at == T0
    assert not stopped.active
    pilot.clock.now = T0 + timedelta(minutes=5)  # type: ignore[attr-defined]
    assert text_of(say(pilot, ANA, "/parar")) == T.STOPPED
    assert pilot.registry.find(ANA.chat_id).stopped_at == T0  # the first stop is kept
    assert text_of(say(pilot, ANA, "/alertas")) == T.STOPPED_HINT
    hint = tap(pilot, ANA, "w1:list")
    assert hint.tap_answer.text == T.STOPPED_HINT
    back = say(pilot, ANA, "/start")
    assert text_of(back).startswith(T.WELCOME_BACK)
    assert pilot.registry.find(ANA.chat_id).active
    assert len(pilot.watch_chat.watches.list(owner)) == 1


def test_a_replaced_code_keeps_those_already_in(pilot):
    say(pilot, ANA, f"/start {CODE}")
    say(pilot, ANA, "/parar")
    pilot.invite = InviteCode("codigo-novo-sintetico")
    assert text_of(say(pilot, ANA, f"/start {CODE}")).startswith(T.WELCOME_BACK)
    assert text_of(say(pilot, BIA, f"/start {CODE}")) == T.INVITE_INVALID
    assert pilot.registry.find(BIA.chat_id) is None


# -- blocking ----------------------------------------------------------------------------------


def test_blocking_and_a_new_message_unblocking(pilot):
    pilot.membership(ANA, True)  # unknown people are never registered
    assert pilot.registry.find(ANA.chat_id) is None
    say(pilot, ANA, f"/start {CODE}")
    pilot.membership(ANA, True)
    assert pilot.registry.find(ANA.chat_id).blocked_at == T0
    pilot.membership(ANA, False)
    assert pilot.registry.find(ANA.chat_id).active
    pilot.membership(ANA, False)  # unblocking twice changes nothing
    pilot.membership(ANA, True)
    assert "/novo" in text_of(say(pilot, ANA, "/ajuda"))
    assert pilot.registry.find(ANA.chat_id).active


def test_a_stopped_person_who_unblocks_stays_stopped(pilot):
    say(pilot, ANA, f"/start {CODE}")
    say(pilot, ANA, "/parar")
    pilot.membership(ANA, True)
    assert text_of(say(pilot, ANA, "oi")) == T.STOPPED_HINT
    found = pilot.registry.find(ANA.chat_id)
    assert found.blocked_at is None
    assert found.stopped_at is not None


def test_handle_refuses_anything_but_a_chat_update(pilot):
    with pytest.raises(TypeError):
        pilot.handle("/start")  # type: ignore[arg-type]


# -- owners and addresses ----------------------------------------------------------------------


def test_owner_resolver_and_address_book_follow_the_registry():
    clock = Clock()
    registry = InMemorySubscriberRegistry(owner_factory=lambda: "s-0000000000000001")
    assert isinstance(registry, SubscriberRegistry)
    with pytest.raises(LookupError):
        RegistryOwners(registry).owner_of(ANA)
    book = RegistryAddressBook(registry, "telegram", clock)
    assert book.destination("s-0000000000000001") is None
    book.blocked("s-0000000000000001", at=T0)  # unknown: nothing to mark
    joined = registry.join(ANA.chat_id, now=T0)
    assert RegistryOwners(registry).owner_of(ANA) == joined.owner
    destination = book.destination(joined.owner)
    assert destination is not None
    assert destination.id == joined.owner
    assert destination.kind is DestinationKind.PERSONAL
    assert (destination.publisher, destination.target) == ("telegram", str(ANA.chat_id))
    book.blocked(joined.owner, at=T0 + timedelta(minutes=1))
    assert registry.get(joined.owner).blocked_at == T0 + timedelta(minutes=1)
    assert book.destination(joined.owner) is None
    registry.unblock(joined.owner, now=T0 + timedelta(minutes=2))
    # A 403 from a send that started before the person came back changes nothing.
    book.blocked(joined.owner, at=T0 + timedelta(minutes=1, seconds=30))
    assert registry.get(joined.owner).blocked_at is None
    assert book.destination(joined.owner) is not None
    registry.stop(joined.owner, now=T0)
    assert book.destination(joined.owner) is None
    with pytest.raises(ValueError, match="publisher"):
        RegistryAddressBook(registry, "Telegram!", clock)


def test_memory_registry_refuses_unknown_owners_and_repeated_ids():
    registry = InMemorySubscriberRegistry(owner_factory=lambda: "s-0000000000000001")
    with pytest.raises(LookupError):
        registry.stop("s-0000000000000009", now=T0)
    registry.join(ANA.chat_id, now=T0)
    with pytest.raises(ValueError, match="repeated"):
        registry.join(BIA.chat_id, now=T0)
    assert InMemorySubscriberRegistry().join(BIA.chat_id, now=T0).owner.startswith("s-")


# -- the subscriber value ----------------------------------------------------------------------


def test_subscriber_hides_who_it_is():
    found = Subscriber("s-00000000000000aa", 987654321, T0)
    assert "987654321" not in repr(found)
    assert "s-00000000000000aa" not in repr(found)
    assert "active=True" in repr(found)


@pytest.mark.parametrize(
    "fields",
    [
        {"telegram_id": 0},
        {"telegram_id": -100},
        {"telegram_id": True},
        {"joined_at": datetime(2026, 12, 17)},
        {"stopped_at": "ontem"},
        {"owner": "Has Spaces"},
    ],
)
def test_subscriber_refuses_bad_fields(fields):
    base = {"owner": "s-00000000000000aa", "telegram_id": 5, "joined_at": T0}
    with pytest.raises(ValueError, match="must be"):
        Subscriber(**{**base, **fields})


# -- the feature flag --------------------------------------------------------------------------


def test_the_intake_is_closed_unless_the_flag_is_on():
    assert watch_chat_gate(None)() is False
    flags = InMemoryFeatureFlags()
    gate = watch_chat_gate(flags)
    assert gate() is False  # off by default
    flags.flags[FLAG_WATCH_CHAT] = True
    assert gate() is True
    flags.flags[FLAG_WATCH_CHAT] = False
    assert gate() is False


def test_a_locked_store_answers_busy_instead_of_stopping_the_reader(pilot):
    from uirasu.ports.subscriber_watches import WatchStoreBusyError

    say(pilot, ANA, f"/start {CODE}")
    real_stop = pilot.registry.stop

    def locked(owner, *, now):
        raise WatchStoreBusyError("locked")

    pilot.registry.stop = locked  # type: ignore[method-assign]
    assert text_of(say(pilot, ANA, "/parar")) == T.BUSY
    pilot.registry.stop = real_stop  # type: ignore[method-assign]
    assert text_of(say(pilot, ANA, "/parar")) == T.STOPPED


@pytest.mark.parametrize(
    ("flags", "is_open"),
    [
        ({}, False),  # off by default
        ({FLAG_WATCH_CHAT: True}, False),
        ({FLAG_UNCHECKED_ALERTS: True}, False),  # never without the pilot itself
        ({FLAG_WATCH_CHAT: False, FLAG_UNCHECKED_ALERTS: True}, False),
        ({FLAG_WATCH_CHAT: True, FLAG_UNCHECKED_ALERTS: False}, False),
        ({FLAG_WATCH_CHAT: True, FLAG_UNCHECKED_ALERTS: True}, True),
    ],
)
def test_alerts_without_a_checked_link_need_their_own_flag(flags, is_open) -> None:
    assert unchecked_alerts_gate(InMemoryFeatureFlags(flags))() is is_open


def test_alerts_without_a_checked_link_are_off_without_flags() -> None:
    assert unchecked_alerts_gate(None)() is False
