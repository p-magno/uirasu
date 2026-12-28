"""Exercise real Telegram polling and reply mapping with synthetic traffic."""

import asyncio
from unittest.mock import AsyncMock, Mock

import pytest

from uirasu.adapters.telegram_watch_chat import TelegramWatchChat, decode
from uirasu.ports.watch_chat import Button, ButtonTap, ChatReply, ChatResponse, ChatText, TapAnswer


def _event(kind="message"):
    sender = {"id": 13, "is_bot": False}
    chat = {"id": 13, "type": "private"}
    event = {"text": "/start", "chat": chat, "from": sender}
    if kind == "callback_query":
        event = {
            "id": "tap",
            "data": "w1:list",
            "from": sender,
            "message": {"chat": chat, "message_id": 34},
        }
    return {"update_id": 4, kind: event}


def test_poll_to_private_keyboard(tmp_path):
    handler = Mock(
        return_value=ChatResponse((ChatReply("<plain>", ((Button("List", "w1:list"),),)),))
    )
    api = AsyncMock(side_effect=[(200, {"ok": True, "result": [_event()]}), (200, {"ok": True})])
    bot = TelegramWatchChat("fake", handler, api)
    asyncio.run(bot.poller(tmp_path).run(passes=1))
    assert isinstance(handler.call_args.args[0], ChatText)
    url, payload = api.await_args.args
    assert url.endswith("/sendMessage")
    assert payload == {
        "text": "<plain>",
        "chat_id": 13,
        "reply_markup": {"inline_keyboard": [[{"text": "List", "callback_data": "w1:list"}]]},
    }


@pytest.mark.parametrize(
    ("status", "reason", "count"),
    [(200, "", 2), (400, "cannot edit", 3), (400, "message is not modified", 2), (403, "", 2)],
)
def test_tap_edits_only_original_and_acks(status, reason, count):
    handler = Mock(
        return_value=ChatResponse((ChatReply("Ready", edit_message_id=34),), TapAnswer("tap"))
    )
    api = AsyncMock(
        side_effect=[
            (200, {"ok": True}),
            (status, {"ok": status == 200, "description": reason}),
            (200, {"ok": True}),
        ]
    )
    asyncio.run(TelegramWatchChat("fake", handler, api).receive(_event("callback_query")))
    assert isinstance(handler.call_args.args[0], ButtonTap)
    assert api.await_count == count
    first, second, *_ = api.await_args_list
    assert first.args[0].endswith("answerCallbackQuery")
    assert first.args[1]["callback_query_id"] == "tap"
    assert second.args[0].endswith("editMessageText")
    assert second.args[1]["chat_id"] == 13


def test_rate_limit_does_not_repeat_command(caplog):
    handler = Mock(return_value=ChatResponse((ChatReply("hi"),)))
    api = AsyncMock(side_effect=[(429, {"parameters": {"retry_after": 6}}), TimeoutError("secret")])
    sleep = AsyncMock()
    asyncio.run(TelegramWatchChat("fake", handler, api, sleep).receive(_event()))
    handler.assert_called_once()
    sleep.assert_awaited_once_with(6)
    assert "secret" not in caplog.text


def test_invalid_actions_ignored():
    assert decode({}) is None
    event = _event()
    del event["message"]["text"]
    assert decode(event) is None
    tap = _event("callback_query")
    tap["callback_query"]["data"] = "é" * 33
    assert decode(tap) is None
    del tap["callback_query"]["id"]
    assert decode(tap) is None
    handler = Mock()
    asyncio.run(TelegramWatchChat("fake", handler).receive(tap))
    handler.assert_not_called()
