"""Telegram <-> watch chat mapping with synthetic traffic and real DeliveryQueues (issue #207)."""

from __future__ import annotations

import asyncio
import logging
from unittest.mock import AsyncMock, Mock

import aiohttp
import pytest

from uirasu.adapters.telegram_polling import RetryLaterError
from uirasu.adapters.telegram_watch_chat import (
    REPLAY_TTL_SECONDS,
    TelegramWatchChat,
    decode,
    membership,
)
from uirasu.app.delivery import DeliveryQueues
from uirasu.app.retry import RetryPolicy
from uirasu.ports.watch_chat import (
    Button,
    ButtonTap,
    ChatReply,
    ChatResponse,
    ChatText,
    PrivateChat,
    TapAnswer,
)

pytestmark = pytest.mark.integration
TOKEN = "123:sintetico"  # noqa: S105 - a synthetic token
WHO = 13
OK = (200, {"ok": True})


def message(text="/ajuda", *, uid=WHO, chat=WHO, kind="private", update_id=4):
    sender = {"id": uid, "is_bot": False}
    body = {"text": text, "chat": {"id": chat, "type": kind}, "from": sender}
    return {"update_id": update_id, "message": body}


def callback(data="w1:list", *, update_id=5, message_id=34, callback_id="tap"):
    sender = {"id": WHO, "is_bot": False}
    msg = {"chat": {"id": WHO, "type": "private"}, "message_id": message_id}
    tap = {"id": callback_id, "data": data, "from": sender, "message": msg}
    return {"update_id": update_id, "callback_query": tap}


class Clock:
    def __init__(self) -> None:
        self.now = 0.0
        self.slept: list[float] = []

    async def sleep(self, delay: float) -> None:
        await asyncio.sleep(0)
        self.slept.append(delay)
        self.now += delay


def bot(handler, api, clock=None, **options) -> TelegramWatchChat:
    clock = clock or Clock()
    queues = DeliveryQueues(0.04, 1.0, clock=lambda: clock.now, sleep=clock.sleep)
    retry = RetryPolicy(delays=(), sleep=clock.sleep)
    return TelegramWatchChat(TOKEN, handler, queues, api, retry, clock=lambda: clock.now, **options)


# -- decoding ----------------------------------------------------------------------------------


def test_decode_accepts_only_people_in_their_own_private_chat():
    text = decode(message("/novo tênis"))
    assert isinstance(text, ChatText)
    assert (text.update_id, text.chat.chat_id, text.text) == (4, WHO, "/novo tênis")
    tap = decode(callback())
    assert isinstance(tap, ButtonTap)
    assert (tap.data, tap.callback_id, tap.message_id) == ("w1:list", "tap", 34)
    refused = [
        {},
        {"update_id": -1, "message": message()["message"]},
        {"update_id": True, "message": message()["message"]},
        message(kind="group"),
        message(chat=WHO + 1),
        message(uid=-5, chat=-5),
        {"update_id": 1, "message": "texto"},
        {"update_id": 1, "channel_post": message()["message"]},
    ]
    sticker = message()
    del sticker["message"]["text"]
    refused.append(sticker)
    bot_sender = message()
    bot_sender["message"]["from"]["is_bot"] = True
    refused.append(bot_sender)
    for data in ("", "é" * 33, None):
        refused.append(callback(data))
    refused += [callback(message_id=0), callback(callback_id=""), callback(message_id=True)]
    foreign = callback()
    foreign["callback_query"]["message"]["chat"]["id"] = 99
    refused.append(foreign)
    for update in refused:
        assert decode(update) is None, update


def test_membership_reads_blocks_and_unblocks():
    def change(status, *, kind="private"):
        sender = {"id": WHO, "is_bot": False}
        event = {"from": sender, "chat": {"id": WHO, "type": kind}}
        event["new_chat_member"] = {"status": status}
        return {"update_id": 9, "my_chat_member": event}

    assert membership(change("kicked")) == (PrivateChat(WHO), True)
    assert membership(change("member")) == (PrivateChat(WHO), False)
    assert membership(change("administrator")) is None
    assert membership(change("kicked", kind="group")) is None
    assert membership(message()) is None
    broken = change("kicked")
    broken["my_chat_member"]["new_chat_member"] = "kicked"
    assert membership(broken) is None


# -- replies -----------------------------------------------------------------------------------


def test_text_reply_with_keyboard_goes_to_the_same_chat(tmp_path):
    reply = ChatReply("<sem html>", ((Button("Lista", "w1:list"),),))
    handler = Mock(return_value=ChatResponse((reply,)))
    api = AsyncMock(side_effect=[(200, {"ok": True, "result": [message()]}), OK])
    asyncio.run(bot(handler, api).poller(tmp_path).run(passes=1))
    assert isinstance(handler.call_args.args[0], ChatText)
    url, payload = api.await_args.args
    assert url == f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    assert payload == {
        "chat_id": WHO,
        "text": "<sem html>",
        "reply_markup": {"inline_keyboard": [[{"text": "Lista", "callback_data": "w1:list"}]]},
    }


@pytest.mark.parametrize(
    ("edit_answer", "methods"),
    [
        (OK, ["answerCallbackQuery", "editMessageText"]),
        ((400, {"description": "Bad Request: message is not modified"}), None),
        ((400, {"description": "message can't be edited"}), "fallback"),
    ],
)
def test_a_tap_is_answered_then_its_message_edited(edit_answer, methods):
    response = ChatResponse((ChatReply("Pronto", edit_message_id=34),), TapAnswer("tap", "Ok"))
    api = AsyncMock(side_effect=[OK, edit_answer, OK])
    asyncio.run(bot(Mock(return_value=response), api).receive(callback()))
    called = [c.args[0].rsplit("/", 1)[1] for c in api.await_args_list]
    expected = methods or ["answerCallbackQuery", "editMessageText"]
    if methods == "fallback":
        expected = ["answerCallbackQuery", "editMessageText", "sendMessage"]
    assert called == expected
    answer = api.await_args_list[0].args[1]
    assert answer == {"callback_query_id": "tap", "text": "Ok", "show_alert": False}
    assert api.await_args_list[1].args[1]["message_id"] == 34


def test_an_edit_for_another_message_is_sent_as_new():
    response = ChatResponse((ChatReply("Pronto", edit_message_id=77),))
    api = AsyncMock(return_value=OK)
    asyncio.run(bot(Mock(return_value=response), api).receive(callback()))
    assert [c.args[0].rsplit("/", 1)[1] for c in api.await_args_list] == ["sendMessage"]


def test_rate_limits_wait_in_the_shared_queue_without_handling_twice():
    clock = Clock()
    handler = Mock(return_value=ChatResponse((ChatReply("um"), ChatReply("dois"))))
    api = AsyncMock(
        side_effect=[(429, {"error_code": 429, "parameters": {"retry_after": 6}}), OK, OK]
    )
    asyncio.run(bot(handler, api, clock).receive(message()))
    handler.assert_called_once()
    assert [c.args[1]["text"] for c in api.await_args_list] == ["um", "um", "dois"]
    assert clock.now >= 7  # waited Telegram's 6 s, then one second per chat


def test_a_failure_keeps_the_update_and_a_replay_sends_only_what_is_missing(caplog):
    caplog.set_level(logging.DEBUG)
    handler = Mock(return_value=ChatResponse((ChatReply("um"), ChatReply("dois"))))
    down = aiohttp.ClientError(f"https://api.telegram.org/bot{TOKEN}")
    api = AsyncMock(side_effect=[OK, down, down, down, OK])
    chat = bot(handler, api)
    with pytest.raises(RetryLaterError):
        asyncio.run(chat.receive(message("segredo do chat")))
    asyncio.run(chat.receive(message("segredo do chat")))
    handler.assert_called_once()
    assert [c.args[1]["text"] for c in api.await_args_list] == ["um"] + ["dois"] * 4
    asyncio.run(chat.receive(message("segredo do chat")))
    assert api.await_count == 5
    assert TOKEN not in caplog.text
    assert "segredo" not in caplog.text
    assert str(WHO) not in caplog.text


def test_server_errors_are_transient_and_refusals_are_logged_once(caplog):
    refused = (400, {"error_code": 400, "description": "x"})
    api = AsyncMock(side_effect=[(502, {}), (503, {}), ({}, {}), refused])
    chat = bot(Mock(return_value=ChatResponse((ChatReply("oi"),))), api)
    with pytest.raises(RetryLaterError):
        asyncio.run(chat.receive(message()))
    asyncio.run(chat.receive(message()))
    assert "watch chat reply refused" in caplog.text


def test_a_block_while_replying_is_reported_and_stops_the_replies():
    changes = []
    response = ChatResponse((ChatReply("um"), ChatReply("dois")), TapAnswer("tap"))
    api = AsyncMock(side_effect=[(403, {}), (403, {"error_code": 403})])
    chat = bot(Mock(return_value=response), api, on_membership=lambda *c: changes.append(c))
    asyncio.run(chat.receive(callback()))
    assert changes == [(PrivateChat(WHO), True)]
    assert api.await_count == 2
    silent = AsyncMock(return_value=(403, {}))
    asyncio.run(bot(Mock(return_value=response), silent).receive(callback()))
    assert silent.await_count == 2


def test_membership_updates_never_reach_the_chat():
    handler, changes = Mock(), []
    sender = {"id": WHO, "is_bot": False}
    event = {"from": sender, "chat": {"id": WHO, "type": "private"}}
    update = {"update_id": 3, "my_chat_member": {**event, "new_chat_member": {"status": "kicked"}}}
    asyncio.run(
        bot(handler, AsyncMock(), on_membership=lambda *c: changes.append(c)).receive(update)
    )
    asyncio.run(bot(handler, AsyncMock()).receive(update))
    asyncio.run(bot(handler, AsyncMock()).receive({"update_id": 1}))
    handler.assert_not_called()
    assert changes == [(PrivateChat(WHO), True)]


def test_old_responses_are_forgotten():
    clock = Clock()
    handler = Mock(return_value=ChatResponse((ChatReply("oi"),)))
    chat = bot(handler, AsyncMock(return_value=OK), clock)
    asyncio.run(chat.receive(message(update_id=1)))
    asyncio.run(chat.receive(message(update_id=2)))
    clock.now += REPLAY_TTL_SECONDS
    asyncio.run(chat.receive(message(update_id=1)))
    assert handler.call_count == 3


def test_a_closed_intake_reads_nothing(tmp_path):
    clock = Clock()
    api = AsyncMock()
    chat = bot(Mock(), api, clock)
    asyncio.run(chat.poller(tmp_path, enabled=lambda: False, sleep=clock.sleep).run(passes=3))
    api.assert_not_awaited()
    assert clock.slept == [15.0, 15.0, 15.0]


def test_configuration_errors():
    queues = DeliveryQueues(1, 1)
    for token in ("", " ", "1/2", "a?b"):
        with pytest.raises(ValueError, match="Invalid bot token"):
            TelegramWatchChat(token, Mock(), queues)
    with pytest.raises(TypeError, match="DeliveryQueues"):
        TelegramWatchChat(TOKEN, Mock(), None)  # type: ignore[arg-type]
    assert TOKEN not in repr(TelegramWatchChat(TOKEN, Mock(), queues))


def test_rate_limits_past_the_retries_wait_as_asked_instead_of_crashing():
    limited = (429, {"error_code": 429, "parameters": {"retry_after": 9}})
    handler = Mock(return_value=ChatResponse((ChatReply("um"),)))
    api = AsyncMock(side_effect=[limited, limited, limited, OK])
    chat = bot(handler, api)
    with pytest.raises(RetryLaterError) as waited:
        asyncio.run(chat.receive(message()))
    assert waited.value.delay == 9
    asyncio.run(chat.receive(message()))  # the replay sends only what is missing
    handler.assert_called_once()
    assert [c.args[1]["text"] for c in api.await_args_list] == ["um"] * 4
