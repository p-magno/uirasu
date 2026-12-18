"""The watch chat: typed commands and guided buttons over the same operations (issue #207).

Synthetic private chats, owners and offers only; the watch store is SQLite in memory.
"""

from __future__ import annotations

import itertools
import logging
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from uirasu.adapters.memory_watch_chat_sessions import MemoryWatchChatSessions
from uirasu.adapters.sqlite_subscriber_watches import SqliteSubscriberWatchStore
from uirasu.app.subscriber_watches import SubscriberWatches
from uirasu.app.watch_chat import (
    MAX_LISTED,
    ChatInputError,
    WatchChat,
    parse_ceiling,
    parse_quick,
    parse_words,
)
from uirasu.domain.money import MARKET_BR, Money
from uirasu.domain.subscriber_watch import MAX_PHRASES, SubscriberWatch, WatchStatus
from uirasu.formatting.watch_chat_texts import PT_BR_CHAT as T
from uirasu.ports.subscriber_watches import WatchStoreBusyError
from uirasu.ports.watch_chat import (
    Button,
    ButtonTap,
    ChatResponse,
    ChatText,
    PendingAction,
    PendingConfirmation,
    PrivateChat,
    VariantSuggestion,
)

pytestmark = pytest.mark.unit

T0 = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)
ALICE = PrivateChat(1001)
BRUNO = PrivateChat(1002)
MESSAGE = 50

# The same synthetic watch, typed in one line and answered step by step.
QUICK = '/novo tênis "air force" branco; sem: infantil usado; até: 450'
GUIDED = ('tênis "air force" branco', "infantil, usado", "R$ 450,00")
EXPECTED = {
    "name": "tênis air force branco",
    "required_words": ("tênis", "air force", "branco"),
    "excluded_words": ("infantil", "usado"),
    "max_price": Money(Decimal("450"), "BRL"),
}


class _Clock:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        return self.now


class _Owners:
    def owner_of(self, chat: PrivateChat) -> str:
        return f"owner-{chat.chat_id}"


class _Chat:
    """A test driver: sends updates for a chat and remembers the buttons it last saw."""

    def __init__(self, bot: WatchChat, chat: PrivateChat = ALICE) -> None:
        self.bot = bot
        self.chat = chat
        self.updates = itertools.count(1)
        self.last: ChatResponse | None = None

    def say(self, text: str) -> ChatResponse:
        self.last = self.bot.handle(ChatText(next(self.updates), self.chat, text))
        return self.last

    def tap(self, data: str) -> ChatResponse:
        self.last = self.bot.handle(
            ButtonTap(next(self.updates), self.chat, data, f"cb-{data}", MESSAGE)
        )
        return self.last

    def press(self, label: str) -> ChatResponse:
        return self.tap(button(self.last, label))

    @property
    def text(self) -> str:
        assert self.last is not None
        return "\n".join(reply.text for reply in self.last.replies)


def buttons(response: ChatResponse | None) -> list[Button]:
    assert response is not None
    return [button for reply in response.replies for row in reply.buttons for button in row]


def button(response: ChatResponse | None, label: str) -> str:
    matches = [b.data for b in buttons(response) if b.label == label]
    assert matches, f"no button {label!r} in {[b.label for b in buttons(response)]}"
    return matches[0]


@pytest.fixture
def store():
    opened = SqliteSubscriberWatchStore(":memory:")
    yield opened
    opened.close()


@pytest.fixture
def clock() -> _Clock:
    return _Clock()


@pytest.fixture
def service(store, clock) -> SubscriberWatches:
    return SubscriberWatches(store, MARKET_BR, clock=clock)


@pytest.fixture
def bot(service) -> WatchChat:
    tokens = (f"tok{n:03d}" for n in itertools.count(1))
    return WatchChat(
        service, _Owners(), MemoryWatchChatSessions(), token_factory=lambda: next(tokens)
    )


def _create(chat: _Chat) -> SubscriberWatch:
    chat.say(QUICK)
    chat.press(T.SAVE)
    (watch,) = chat.bot.watches.list(f"owner-{chat.chat.chat_id}")
    return watch


def _assert_expected(watch: SubscriberWatch) -> None:
    criteria = watch.draft.criteria
    assert watch.draft.name == EXPECTED["name"]
    assert criteria.required_words == EXPECTED["required_words"]
    assert criteria.excluded_words == EXPECTED["excluded_words"]
    assert criteria.max_price == EXPECTED["max_price"]
    assert watch.status is WatchStatus.ACTIVE


class TestCreate:
    def test_typed_command_shows_a_summary_and_saves_only_on_confirmation(self, bot) -> None:
        chat = _Chat(bot)
        chat.say(QUICK)
        assert T.SUMMARY_CREATE in chat.text
        assert "Precisa ter: tênis, “air force”, branco" in chat.text
        assert "Preço máximo: R$ 450,00" in chat.text
        assert T.ONLY_YOU in chat.text
        assert bot.watches.list("owner-1001") == ()
        response = chat.press(T.SAVE)
        assert response.tap_answer is not None
        assert response.tap_answer.text == T.SAVED
        assert response.replies[0].edit_message_id == MESSAGE
        (watch,) = bot.watches.list("owner-1001")
        _assert_expected(watch)

    def test_guided_buttons_reach_the_same_watch(self, bot) -> None:
        chat = _Chat(bot)
        chat.say("/novo")
        assert chat.text == T.ASK_WORDS
        chat.say(GUIDED[0])
        assert chat.text == T.ASK_EXCLUDED
        chat.say(GUIDED[1])
        assert chat.text == T.ASK_CEILING
        chat.say(GUIDED[2])
        assert T.SUMMARY_CREATE in chat.text
        chat.press(T.SAVE)
        (watch,) = bot.watches.list("owner-1001")
        _assert_expected(watch)

    def test_menu_button_starts_the_wizard_and_skips_optional_steps(self, bot) -> None:
        chat = _Chat(bot)
        chat.say("/start")
        chat.press(T.MENU_NEW)
        chat.say("notebook")
        chat.press(T.NONE_EXCLUDED)
        chat.press(T.NO_CEILING)
        assert "Preço máximo: sem limite" in chat.text
        assert "Ignorar se tiver: nada" in chat.text
        chat.press(T.SAVE)
        (watch,) = bot.watches.list("owner-1001")
        assert watch.draft.criteria.max_price is None
        assert watch.draft.criteria.excluded_words == ()

    def test_a_wrong_answer_keeps_the_step(self, bot) -> None:
        chat = _Chat(bot)
        chat.say("/novo")
        chat.say("!!!")
        assert chat.text == T.BAD_WORDS
        chat.say("notebook")
        chat.say("-")
        chat.say("quinhentos")
        assert chat.text == T.BAD_CEILING
        chat.say("0")
        assert chat.text == T.BAD_CEILING
        chat.say("500")
        assert T.SUMMARY_CREATE in chat.text

    def test_repeated_confirmation_saves_one_watch(self, bot) -> None:
        chat = _Chat(bot)
        chat.say(QUICK)
        save = button(chat.last, T.SAVE)
        chat.tap(save)
        second = chat.tap(save)
        assert second.tap_answer is not None
        assert second.tap_answer.text == T.ALREADY_SAVED
        assert len(bot.watches.list("owner-1001")) == 1

    def test_the_store_request_id_comes_from_the_token(self, bot) -> None:
        chat = _Chat(bot)
        watch = _create(chat)
        fields = {
            "name": EXPECTED["name"],
            "required_words": ["tênis", "air force", "branco"],
            "excluded_words": ["infantil", "usado"],
            "max_price": "450",
            "niches": [],
            "retailers": [],
        }
        # A second copy of the same confirmation racing past the session finds the saved watch.
        assert bot.watches.create("owner-1001", fields, request_id="chat-tok001") == watch

    def test_name_is_taken_from_the_command(self, bot) -> None:
        chat = _Chat(bot)
        chat.say("/novo notebook; nome: Meu notebook")
        chat.press(T.SAVE)
        (watch,) = bot.watches.list("owner-1001")
        assert watch.draft.name == "Meu notebook"

    def test_long_words_get_a_shortened_default_name(self, bot) -> None:
        chat = _Chat(bot)
        words = " ".join(f"palavra{n}abcdefgh" for n in range(8))
        chat.say(f"/novo {words}")
        chat.press(T.SAVE)
        (watch,) = bot.watches.list("owner-1001")
        assert len(watch.draft.name) == 80
        assert watch.draft.name.endswith("…")


class TestStaleAndCancelled:
    def test_cancel_saves_nothing_and_expires_the_token(self, bot) -> None:
        chat = _Chat(bot)
        chat.say(QUICK)
        save = button(chat.last, T.SAVE)
        response = chat.press(T.CANCEL)
        assert response.replies[0].text == T.CANCELLED
        chat.tap(save)
        assert chat.text == T.EXPIRED
        assert bot.watches.list("owner-1001") == ()

    def test_a_new_summary_replaces_the_old_one(self, bot) -> None:
        chat = _Chat(bot)
        chat.say(QUICK)
        old = button(chat.last, T.SAVE)
        chat.say("/novo notebook")
        chat.tap(old)
        assert chat.text == T.EXPIRED
        chat.press(T.MENU_NEW)  # the expired reply offers the menu again
        assert chat.text == T.ASK_WORDS
        assert bot.watches.list("owner-1001") == ()

    def test_another_owner_cannot_use_a_token(self, bot) -> None:
        alice, bruno = _Chat(bot, ALICE), _Chat(bot, BRUNO)
        alice.say(QUICK)
        save = button(alice.last, T.SAVE)
        bruno.tap(save)
        assert bruno.text == T.EXPIRED
        assert bot.watches.list("owner-1001") == ()
        assert bot.watches.list("owner-1002") == ()

    def test_a_summary_expires_with_the_session(self, bot, clock) -> None:
        chat = _Chat(bot)
        chat.say(QUICK)
        clock.now += timedelta(hours=1)
        chat.press(T.SAVE)
        assert chat.text == T.EXPIRED
        assert bot.watches.list("owner-1001") == ()

    def test_cancel_command_and_cancel_button(self, bot) -> None:
        chat = _Chat(bot)
        chat.say("/cancelar")
        assert chat.text == T.NOTHING_TO_CANCEL
        chat.say("/novo")
        chat.say("/cancelar")
        assert chat.text == T.CANCELLED
        chat.say("notebook")  # no step any more: plain text gets the help
        assert chat.text == T.HELP
        chat.say("/novo")
        chat.press(T.CANCEL)
        assert chat.text == T.CANCELLED
        chat.tap("w1:stop")
        assert chat.text == T.NOTHING_TO_CANCEL
        chat.tap("w1:skip")
        assert chat.text == T.EXPIRED

    def test_a_double_tap_on_none_never_skips_the_ceiling(self, bot) -> None:
        chat = _Chat(bot)
        chat.say("/novo")
        chat.say("tênis")
        skip_excluded = button(chat.last, T.NONE_EXCLUDED)
        chat.tap(skip_excluded)
        assert chat.text.startswith(T.ASK_CEILING)
        chat.tap(skip_excluded)  # the second tap of a double tap
        assert chat.text == T.EXPIRED
        chat.say("R$ 450")
        assert T.SUMMARY_CREATE in chat.text
        assert "450" in chat.text

    @pytest.mark.parametrize(
        "data",
        [
            "",
            "w1",
            "w2:list",
            "w1:list:extra",
            "w1:ok",
            "w1:ok:a:b",
            "w1:sg:tok:x",
            "w1:pause:UPPER:1",
            "w1:pause:abc:x",
            "w1:pause:abc:0",
            "w1:zap:abc:1",
            "w1:ef:q:abc:1",
            "w1:show",
            "w1:dflt",
        ],
    )
    def test_unknown_button_data_answers_expired(self, bot, data) -> None:
        chat = _Chat(bot)
        response = chat.tap(data)
        assert response.tap_answer is not None
        assert response.tap_answer.callback_id == f"cb-{data}"
        assert T.EXPIRED in chat.text or T.NOT_FOUND in chat.text


class TestManage:
    def test_list_shows_positions_and_buttons(self, bot) -> None:
        chat = _Chat(bot)
        chat.say("/alertas")
        assert chat.text == T.LIST_EMPTY
        _create(chat)
        chat.say("/lista")
        assert "1. tênis air force branco (ativo)" in chat.text
        chat.press("1. tênis air force branco")
        assert "Situação: ativo" in chat.text
        assert "Aviso: padrão" in chat.text

    def test_fourth_family_is_refused(self, bot) -> None:
        chat = _Chat(bot)
        for word in ("notebook", "fone", "monitor", "mouse"):
            chat.say(f"/novo {word}")
            chat.press(T.SAVE)
        assert chat.text == T.FAMILY_LIMIT
        assert len(bot.watches.list("owner-1001")) == 3

    def test_long_lists_are_cut(self, bot, service) -> None:
        for n in range(MAX_LISTED + 2):
            # Existing watches remain visible even above the free allowance.
            service.repository.create(
                "owner-1001",
                service.draft({"name": f"w{n}", "required_words": ["x"]}),
                request_id=f"r{n}",
                now=service.clock(),
            )
        chat = _Chat(bot)
        chat.say("/alertas")
        assert T.LIST_MORE.format(count=2) in chat.text
        assert len(buttons(chat.last)) == MAX_LISTED + 1

    def test_pause_and_resume_by_button_and_command(self, bot) -> None:
        chat = _Chat(bot)
        _create(chat)
        chat.press(T.PAUSE)
        assert T.PAUSED_NOW in chat.text
        pause_again = chat.last
        (watch,) = bot.watches.list("owner-1001")
        assert watch.status is WatchStatus.PAUSED
        chat.say("/retomar 1")
        assert T.RESUMED_NOW in chat.text
        chat.say("/pausar 1")
        chat.say("/pausar 1")  # repeating changes nothing
        (watch,) = bot.watches.list("owner-1001")
        assert watch.status is WatchStatus.PAUSED
        assert watch.revision == 4
        chat.last = pause_again  # its [Resume] carries revision 2; the watch is at 4
        chat.press(T.RESUME)
        assert chat.text.startswith(T.STALE_WATCH)

    def test_a_repeated_pause_tap_is_not_a_conflict(self, bot) -> None:
        chat = _Chat(bot)
        _create(chat)
        pause = button(chat.last, T.PAUSE)
        chat.tap(pause)
        chat.tap(pause)
        assert T.PAUSED_NOW in chat.text

    def test_a_stale_resume_shows_the_current_watch(self, bot) -> None:
        chat = _Chat(bot)
        _create(chat)
        chat.press(T.PAUSE)
        resume = button(chat.last, T.RESUME)
        chat.say("/retomar 1")
        chat.say("/pausar 1")
        chat.tap(resume)
        assert chat.text.startswith(T.STALE_WATCH)
        (watch,) = bot.watches.list("owner-1001")
        assert watch.status is WatchStatus.PAUSED

    @pytest.mark.parametrize(
        ("command", "expected"),
        [
            ("/pausar", T.NEEDS_POSITION.format(command="pausar")),
            ("/excluir x", T.NEEDS_POSITION.format(command="excluir")),
            ("/editar 2", T.BAD_POSITION.format(position=2)),
            ("/mensagem 0", T.BAD_POSITION.format(position=0)),
        ],
    )
    def test_positions_are_checked(self, bot, command, expected) -> None:
        chat = _Chat(bot)
        _create(chat)
        chat.say(command)
        assert chat.text == expected

    def test_quick_edit_keeps_the_other_fields(self, bot) -> None:
        chat = _Chat(bot)
        _create(chat)
        chat.say("/editar 1 até: 300; sem: -")
        assert T.SUMMARY_EDIT.format(name=EXPECTED["name"]) in chat.text
        chat.press(T.SAVE)
        assert chat.last.tap_answer.text == T.EDITED
        (watch,) = bot.watches.list("owner-1001")
        assert watch.draft.criteria.max_price == Money(Decimal("300"), "BRL")
        assert watch.draft.criteria.excluded_words == ()
        assert watch.draft.criteria.required_words == EXPECTED["required_words"]
        assert watch.revision == 2

    def test_guided_edit_of_each_field(self, bot) -> None:
        chat = _Chat(bot)
        _create(chat)
        for label, answer in (
            (T.EDIT_CEILING, "299,90"),
            (T.EDIT_NAME, "  Tênis   do dia  "),
            (T.EDIT_WORDS, "tênis branco"),
            (T.EDIT_EXCLUDED, "nenhuma"),
        ):
            chat.press(T.EDIT)
            chat.press(label)
            chat.say(answer)
            chat.press(T.SAVE)
        (watch,) = bot.watches.list("owner-1001")
        assert watch.draft.criteria.max_price == Money(Decimal("299.90"), "BRL")
        assert watch.draft.name == "Tênis do dia"
        assert watch.draft.criteria.required_words == ("tênis", "branco")
        assert watch.draft.criteria.excluded_words == ()

    def test_edit_skip_buttons_clear_optional_fields(self, bot) -> None:
        chat = _Chat(bot)
        _create(chat)
        chat.press(T.EDIT)
        chat.press(T.EDIT_CEILING)
        chat.press(T.NO_CEILING)
        chat.press(T.SAVE)
        (watch,) = bot.watches.list("owner-1001")
        assert watch.draft.criteria.max_price is None

    def test_edit_menu_back_button_and_command(self, bot) -> None:
        chat = _Chat(bot)
        _create(chat)
        chat.say("/editar 1")
        assert {b.label for b in buttons(chat.last)} >= {T.EDIT_WORDS, T.MENU_BACK}
        chat.press(T.MENU_BACK)
        assert "Situação: ativo" in chat.text

    def test_an_edit_confirmed_after_another_change_is_refused(self, bot) -> None:
        chat = _Chat(bot)
        _create(chat)
        chat.say("/editar 1 até: 300")
        save = button(chat.last, T.SAVE)
        chat.say("/pausar 1")
        chat.tap(save)
        assert chat.text.startswith(T.STALE_WATCH)
        (watch,) = bot.watches.list("owner-1001")
        assert watch.draft.criteria.max_price == EXPECTED["max_price"]

    def test_an_old_edit_button_is_refused(self, bot) -> None:
        chat = _Chat(bot)
        _create(chat)
        edit = button(chat.last, T.EDIT)
        chat.say("/pausar 1")
        chat.tap(edit)
        assert chat.text.startswith(T.STALE_WATCH)

    def test_delete_asks_first_and_a_repeat_is_harmless(self, bot) -> None:
        chat = _Chat(bot)
        _create(chat)
        chat.say("/excluir 1")
        assert chat.text == T.SUMMARY_DELETE.format(name=EXPECTED["name"])
        assert len(bot.watches.list("owner-1001")) == 1
        confirm = button(chat.last, T.DELETE)
        chat.tap(confirm)
        assert chat.text == T.DELETED
        chat.tap(confirm)
        assert chat.text == T.ALREADY_DELETED
        assert bot.watches.list("owner-1001") == ()

    def test_delete_by_button_after_the_watch_is_gone(self, bot) -> None:
        chat = _Chat(bot)
        watch = _create(chat)
        chat.press(T.DELETE)
        confirm = button(chat.last, T.DELETE)
        bot.watches.delete("owner-1001", watch.id, expected_revision=watch.revision)
        chat.tap(confirm)
        assert chat.text == T.ALREADY_DELETED
        chat.tap(f"w1:show:{watch.id}")
        assert chat.text == T.NOT_FOUND

    def test_a_confirmed_watch_deleted_later_is_reported(self, bot) -> None:
        chat = _Chat(bot)
        chat.say(QUICK)
        save = button(chat.last, T.SAVE)
        chat.tap(save)
        (watch,) = bot.watches.list("owner-1001")
        bot.watches.delete("owner-1001", watch.id, expected_revision=watch.revision)
        chat.tap(save)
        assert chat.text == T.NOT_FOUND


class _RevisionSpy:
    """A repository wrapper that records the revision every pause, resume and delete sends."""

    def __init__(self, inner: SqliteSubscriberWatchStore) -> None:
        self.inner = inner
        self.calls: list[tuple[str, object]] = []

    def __getattr__(self, name: str):
        return getattr(self.inner, name)

    def pause(self, owner, watch_id, *, now, expected_revision=None):
        self.calls.append(("pause", expected_revision))
        return self.inner.pause(owner, watch_id, now=now, expected_revision=expected_revision)

    def resume(self, owner, watch_id, *, now, expected_revision=None):
        self.calls.append(("resume", expected_revision))
        return self.inner.resume(owner, watch_id, now=now, expected_revision=expected_revision)

    def delete(self, owner, watch_id, *, expected_revision=None):
        self.calls.append(("delete", expected_revision))
        return self.inner.delete(owner, watch_id, expected_revision=expected_revision)


class TestRevisionsAreAlwaysSent:
    def test_every_pause_resume_and_delete_carries_a_positive_revision(self, store, clock) -> None:
        spy = _RevisionSpy(store)
        bot = WatchChat(
            SubscriberWatches(spy, MARKET_BR, clock=clock), _Owners(), MemoryWatchChatSessions()
        )
        chat = _Chat(bot)
        for path in ("command", "button"):
            chat.say(QUICK)
            chat.press(T.SAVE)
            if path == "command":
                chat.say("/pausar 1")
                chat.say("/pausar 1")
                chat.say("/retomar 1")
                chat.say("/excluir 1")
            else:
                chat.press(T.PAUSE)
                chat.press(T.RESUME)
                chat.press(T.DELETE)
            chat.press(T.DELETE)
        kinds = [kind for kind, _ in spy.calls]
        assert kinds == ["pause", "pause", "resume", "delete", "pause", "resume", "delete"]
        revisions = [revision for _, revision in spy.calls]
        assert all(type(r) is int and r >= 1 for r in revisions), revisions
        assert revisions == [1, 2, 2, 3, 1, 2, 3]
        assert spy.list("owner-1001") == ()

    @pytest.mark.parametrize("action", [a for a in PendingAction if a is not PendingAction.CREATE])
    @pytest.mark.parametrize("revision", [None, 0, -1, True])
    def test_a_confirmation_on_a_watch_needs_its_revision(self, action, revision) -> None:
        with pytest.raises(ValueError, match="revision"):
            PendingConfirmation("tok", action, watch_id="abc", expected_revision=revision)

    @pytest.mark.parametrize("action", [a for a in PendingAction if a is not PendingAction.CREATE])
    def test_a_confirmation_on_a_watch_needs_its_id(self, action) -> None:
        with pytest.raises(ValueError, match="watch id"):
            PendingConfirmation("tok", action, expected_revision=1)


class TestOwnerScope:
    def test_buttons_of_another_owner_do_nothing(self, bot) -> None:
        alice, bruno = _Chat(bot, ALICE), _Chat(bot, BRUNO)
        watch = _create(alice)
        taps = [b.data for b in buttons(alice.last)]
        for data in [*taps, f"w1:show:{watch.id}", f"w1:ef:c:{watch.id}:1"]:
            bruno.tap(data)
            assert EXPECTED["name"] not in bruno.text
        assert bot.watches.list("owner-1001") == (watch,)
        assert bot.watches.list("owner-1002") == ()

    def test_positions_are_per_owner(self, bot) -> None:
        alice, bruno = _Chat(bot, ALICE), _Chat(bot, BRUNO)
        _create(alice)
        bruno.say("/excluir 1")
        assert bruno.text == T.BAD_POSITION.format(position=1)

    def test_texts_never_carry_an_answer_and_taps_always_do(self, bot) -> None:
        chat = _Chat(bot)
        assert chat.say("/ajuda").tap_answer is None
        assert chat.tap("w1:menu").tap_answer is not None

    def test_handle_refuses_other_types(self, bot) -> None:
        with pytest.raises(TypeError):
            bot.handle("hello")  # type: ignore[arg-type]

    def test_the_resolver_must_return_an_opaque_owner(self, service) -> None:
        class _Bad:
            def owner_of(self, chat: PrivateChat) -> str:
                return "Not Opaque"

        chat = WatchChat(service, _Bad(), MemoryWatchChatSessions())
        with pytest.raises(ValueError, match="owner"):
            chat.handle(ChatText(1, ALICE, "/ajuda"))


class TestTemplates:
    def test_command_preview_then_save(self, bot) -> None:
        chat = _Chat(bot)
        _create(chat)
        chat.say("/mensagem 1 Achei {product} por {price}!")
        assert "Achei tênis air force branco por R$ 450,00!" in chat.text
        chat.press(T.SAVE)
        assert "Aviso: personalizado" in chat.text
        (watch,) = bot.watches.list("owner-1001")
        assert watch.template is not None
        assert watch.template.text == "Achei {product} por {price}!"
        chat.say("/mensagem 1 padrão")
        assert "Alerta: tênis air force branco (até R$ 450,00)" in chat.text
        chat.press(T.SAVE)
        (watch,) = bot.watches.list("owner-1001")
        assert watch.template is None

    def test_guided_template_and_default_button(self, bot) -> None:
        chat = _Chat(bot)
        _create(chat)
        chat.press(T.MESSAGE)
        assert "(padrão) Alerta: tênis air force branco" in chat.text
        chat.say("{product} {chat_id}")
        assert chat.text.startswith("Não dá para usar esse texto")
        chat.say("Olha: {product}")
        chat.press(T.SAVE)
        chat.press(T.MESSAGE)
        assert "Olha: {product}" in chat.text
        chat.press(T.DEFAULT_TEMPLATE)
        chat.press(T.SAVE)
        (watch,) = bot.watches.list("owner-1001")
        assert watch.template is None

    def test_preview_without_ceiling_uses_a_sample_price(self, bot) -> None:
        chat = _Chat(bot)
        chat.say("/novo notebook; nome: ???")
        chat.press(T.SAVE)
        chat.say("/mensagem 1 {product} {price} {ceiling}")
        assert "notebook R$ 199,90" in chat.text

    def test_template_step_after_the_watch_changed(self, bot) -> None:
        chat = _Chat(bot)
        _create(chat)
        chat.press(T.MESSAGE)
        chat.say("/pausar 1")
        chat.say("Olha: {product}")
        assert chat.text.startswith(T.STALE_WATCH)
        chat.press(T.MESSAGE)
        chat.say("/pausar 1")  # already paused: no change, the step stays valid
        chat.say("/retomar 1")
        chat.tap("w1:dflt")
        assert chat.text.startswith(T.STALE_WATCH)

    def test_default_button_from_the_card(self, bot) -> None:
        chat = _Chat(bot)
        watch = _create(chat)
        chat.tap(f"w1:dflt:{watch.id}:{watch.revision}")
        assert T.SUMMARY_DEFAULT_TEMPLATE.split("?")[0].format(name=EXPECTED["name"]) in chat.text


class TestSuggestions:
    class Provider:
        def __init__(self, found: tuple[VariantSuggestion, ...] = (), *, fail: bool = False):
            self.found = found
            self.fail = fail
            self.applied: list[tuple[str, ...]] = []

        def suggest(self, owner: str, fields: Mapping[str, object]):
            if self.fail:
                raise RuntimeError("aggregate unavailable")
            return self.found

        def apply(self, fields, accepted):
            self.applied.append(tuple(s.key for s in accepted))
            return {**fields, "name": "família"}

    FOUND = (
        VariantSuggestion("af1-preto", "Air Force 1 preto e branco", "4 dias em promoção"),
        VariantSuggestion("af1-preto", "duplicado", "x"),
        VariantSuggestion("af1-bege", "Air Force 1 bege", "3 dias"),
        VariantSuggestion("af1-azul", "Air Force 1 azul", "3 dias"),
        VariantSuggestion("af1-verde", "Air Force 1 verde", "3 dias"),
    )

    def _bot(self, service, provider) -> WatchChat:
        tokens = (f"tok{n:03d}" for n in itertools.count(1))
        return WatchChat(
            service,
            _Owners(),
            MemoryWatchChatSessions(),
            suggestions=provider,
            token_factory=lambda: next(tokens),
        )

    def test_nothing_is_added_without_a_tap(self, service) -> None:
        provider = self.Provider(self.FOUND)
        chat = _Chat(self._bot(service, provider))
        chat.say(QUICK)
        labels = [b.label for b in buttons(chat.last)]
        assert labels[:3] == [
            "+ Air Force 1 preto e branco",
            "+ Air Force 1 bege",
            "+ Air Force 1 azul",
        ]
        chat.press(T.SAVE)
        assert provider.applied == []
        (watch,) = service.list("owner-1001")
        _assert_expected(watch)

    def test_only_accepted_suggestions_are_applied(self, service) -> None:
        provider = self.Provider(self.FOUND)
        chat = _Chat(self._bot(service, provider))
        chat.say(QUICK)
        chat.press("+ Air Force 1 bege")
        chat.press("+ Air Force 1 azul")
        chat.press("✓ Air Force 1 azul")  # untap
        assert chat.last.replies[0].edit_message_id == MESSAGE
        chat.press(T.SAVE)
        assert provider.applied == [("af1-bege",)]
        (watch,) = service.list("owner-1001")
        assert watch.draft.name == "família"

    def test_a_failing_provider_keeps_manual_setup(self, service, caplog) -> None:
        chat = _Chat(self._bot(service, self.Provider(fail=True)))
        with caplog.at_level(logging.WARNING, logger="uirasu.watch_chat"):
            chat.say(QUICK)
        assert "manual setup continues" in caplog.text
        chat.press(T.SAVE)
        assert len(service.list("owner-1001")) == 1

    def test_a_failing_apply_saves_nothing_and_says_so(self, service, caplog) -> None:
        provider = self.Provider(self.FOUND)

        def broken(fields, accepted):
            raise RuntimeError("aggregate unavailable")

        provider.apply = broken
        chat = _Chat(self._bot(service, provider))
        chat.say(QUICK)
        chat.press("+ Air Force 1 bege")
        with caplog.at_level(logging.WARNING, logger="uirasu.watch_chat"):
            chat.press(T.SAVE)
        assert chat.text == T.SUGGESTIONS_FAILED
        assert "suggestions failed on confirm" in caplog.text
        assert service.list("owner-1001") == ()
        chat.say(QUICK)
        chat.press(T.SAVE)
        assert len(service.list("owner-1001")) == 1

    def test_edits_get_no_suggestions_and_stale_toggles_expire(self, service) -> None:
        provider = self.Provider(self.FOUND)
        chat = _Chat(self._bot(service, provider))
        _create(chat)
        chat.say("/editar 1 até: 200")
        assert not [b for b in buttons(chat.last) if b.label.startswith("+")]
        chat.tap("w1:sg:tok001:0")
        assert chat.text == T.EXPIRED
        chat.tap("w1:sg:tok002:9")
        assert chat.text == T.EXPIRED


class TestErrors:
    def test_a_busy_store_changes_nothing(self, store, clock) -> None:
        class _Busy(SqliteSubscriberWatchStore):
            def create(self, *args, **kwargs):
                raise WatchStoreBusyError("locked")

        busy = _Busy(":memory:")
        try:
            bot = WatchChat(
                SubscriberWatches(busy, MARKET_BR, clock=clock),
                _Owners(),
                MemoryWatchChatSessions(),
            )
            chat = _Chat(bot)
            chat.say(QUICK)
            save = button(chat.last, T.SAVE)
            response = chat.tap(save)
            assert response.replies[0].text == T.BUSY
            assert response.tap_answer.text == T.BUSY
            assert busy.list("owner-1001") == ()
        finally:
            busy.close()

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("/novo sem: infantil", T.BAD_WORDS),
            ("/novo notebook; até: barato", T.BAD_CEILING),
            ("/novo notebook; cor: azul", T.BAD_QUICK.format(part="cor: azul")),
            ("/novo notebook; notebook", T.BAD_QUICK.format(part="notebook")),
            ("/novo " + " ".join(f"w{n}" for n in range(11)), T.TOO_MANY.format(limit=10)),
            ("/novo " + "a" * 61, T.TOO_LONG.format(limit=60)),
            ("/novo notebook; nome: " + "n" * 81, T.BAD_NAME.format(limit=80)),
        ],
    )
    def test_bad_quick_input_is_explained(self, bot, text, expected) -> None:
        chat = _Chat(bot)
        chat.say(text)
        assert chat.text == expected
        assert bot.watches.list("owner-1001") == ()

    def test_unknown_commands_and_bot_suffix(self, bot) -> None:
        chat = _Chat(bot)
        chat.say("/comprar")
        assert chat.text.startswith(T.UNKNOWN_COMMAND)
        chat.say("/alertas@ExemploBot")
        assert chat.text == T.LIST_EMPTY

    def test_more_than_the_store_limits_is_refused_before_the_summary(self, bot, service) -> None:
        chat = _Chat(bot)
        chat.say("/novo notebook; sem: " + ", ".join(f"x{n}" for n in range(MAX_PHRASES)))
        assert T.SUMMARY_CREATE in chat.text
        chat.say("/cancelar")
        chat.say("/novo notebook; sem: " + ", ".join(f"x{n}" for n in range(MAX_PHRASES + 1)))
        assert T.SUMMARY_CREATE not in chat.text
        assert not [b for b in buttons(chat.last) if b.label == T.SAVE]
        assert service.list("owner-1001") == ()

    @pytest.mark.parametrize("position", ["²", "\u0661"])
    def test_non_ascii_digits_are_not_a_position(self, bot, position) -> None:
        chat = _Chat(bot)
        _create(chat)
        chat.say(f"/pausar {position}")
        assert chat.text == T.NEEDS_POSITION.format(command="pausar")

    def test_non_ascii_digits_in_buttons_expire(self, bot) -> None:
        chat = _Chat(bot)
        watch = _create(chat)
        chat.tap(f"w1:pause:{watch.id}:²")
        assert chat.text == T.EXPIRED
        chat.tap("w1:sg:tok001:²")
        assert chat.text == T.EXPIRED

    def test_a_position_can_be_followed_by_a_new_line(self, bot) -> None:
        chat = _Chat(bot)
        _create(chat)
        chat.say("/mensagem 1\nAchei {product}\npor {price}")
        assert "Achei tênis air force branco\npor R$ 450,00" in chat.text


class TestCoverageOfRareBranches:
    def test_message_command_without_text_asks(self, bot) -> None:
        chat = _Chat(bot)
        _create(chat)
        chat.say("/mensagem 1")
        assert chat.text.startswith("Mande o texto do aviso")

    def test_niches_and_retailers_are_shown(self, bot, service) -> None:
        service.create(
            "owner-1001",
            {"name": "n", "required_words": ["n"], "niches": ["tech"], "retailers": ["amazon"]},
            request_id="r1",
        )
        chat = _Chat(bot)
        chat.say("/alertas")
        chat.press("1. n")
        assert "Nichos: tech" in chat.text
        assert "Lojas: amazon" in chat.text

    def test_an_edit_of_a_deleted_watch(self, bot) -> None:
        chat = _Chat(bot)
        watch = _create(chat)
        chat.say("/editar 1 até: 100")
        bot.watches.delete("owner-1001", watch.id, expected_revision=watch.revision)
        chat.press(T.SAVE)
        assert chat.text == T.NOT_FOUND

    def test_a_draft_the_service_refuses(self, bot) -> None:
        out = bot._summary_draft("owner-1001", PendingAction.CREATE, {"name": "x"})
        assert out.replies[0].text == T.BAD_DRAFT


class TestParsers:
    def test_words_quotes_and_commas(self) -> None:
        assert parse_words('tênis "air force", 42') == ["tênis", "air force", "42"]
        assert parse_words("“air max” branco") == ["air max", "branco"]

    @pytest.mark.parametrize("text", ["", "   ", '""', "!!! ???"])
    def test_words_need_letters_or_digits(self, text) -> None:
        with pytest.raises(ChatInputError):
            parse_words(text)

    def test_quick_returns_only_given_parts(self, bot) -> None:
        assert parse_quick("até: R$ 1.299,90", bot) == {"max_price": "1299.90"}
        assert parse_quick("palavras: notebook; ;", bot) == {"required_words": ["notebook"]}
        assert parse_quick("ignorar: -; preço: sem", bot) == {
            "excluded_words": [],
            "max_price": None,
        }

    def test_ceiling(self, bot) -> None:
        assert parse_ceiling("450", bot) == "450"
        assert parse_ceiling("nenhum", bot) is None
        with pytest.raises(ChatInputError):
            parse_ceiling("US$ 10", bot)
