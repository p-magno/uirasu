"""Real SQLite cursor, synthetic Telegram traffic. No live bot or external HTTP."""

import asyncio
from unittest.mock import AsyncMock

import pytest

from uirasu.adapters.telegram_polling import IntakeError, TelegramPolling

TOKEN = "synthetic"  # noqa: S105


def ok(*updates):
    return 200, {"ok": True, "result": list(updates)}


def update(uid, kind="message"):
    msg = {"text": "private", "chat": {"type": "private", "id": 11}}
    event = {"message": msg} if kind == "callback_query" else msg
    event["from"] = {"id": 11, "is_bot": False}
    return {"update_id": uid, kind: event}


def test_one_reader_discovery_restart_and_reordered_replay(tmp_path):
    callback = update(9, "callback_query")
    channel = update(7, "channel_post")
    edited = update(8, "edited_channel_post")
    msg = update(6)
    api = AsyncMock(side_effect=[ok(channel, callback, edited, msg, msg), ok(callback)])
    handle, discover = AsyncMock(), AsyncMock()
    for _ in range(2):
        reader = TelegramPolling(TOKEN, tmp_path, handle, discover, api)
        asyncio.run(reader.run(passes=1))
    assert [c.args[0] for c in handle.await_args_list] == [msg, callback]
    assert [c.args[0] for c in discover.await_args_list] == [msg, channel, edited]
    assert [c.args[1]["offset"] for c in api.await_args_list] == [0, 10]
    assert set(api.await_args.args[1]["allowed_updates"]) == {
        "channel_post",
        "edited_channel_post",
        "message",
        "callback_query",
        "my_chat_member",
    }
    assert TOKEN not in repr(reader)
    assert all(TOKEN not in f.name and b"private" not in f.read_bytes() for f in tmp_path.iterdir())


def test_failed_handoff_cannot_ack_later_updates(tmp_path):
    batch = ok(update(11), update(12), update(13))
    api = AsyncMock(return_value=batch)
    handle = AsyncMock(side_effect=[None, RuntimeError("offline"), None, None])
    reader = TelegramPolling(TOKEN, tmp_path, handle, transport=api)
    with pytest.raises(RuntimeError, match="offline"):
        asyncio.run(reader.run(passes=1))
    asyncio.run(reader.run(passes=1))
    assert api.await_args.args[1]["offset"] == 12
    assert [c.args[0]["update_id"] for c in handle.await_args_list] == [11, 12, 12, 13]


def test_recovery_and_rate_limits_do_not_log_payload_or_token(tmp_path, caplog):
    api = AsyncMock(
        side_effect=[
            TimeoutError("private " + TOKEN),
            (500, {}),
            (200, {"ok": False}),
            (429, {"parameters": {"retry_after": 7}}),
            (429, {}),
            ok(update(1)),
        ]
    )
    sleep = AsyncMock()
    handle = AsyncMock()
    reader = TelegramPolling(TOKEN, tmp_path, handle, transport=api, sleep=sleep)
    asyncio.run(reader.run(passes=6))
    assert [c.args[0] for c in sleep.await_args_list] == [2, 2, 2, 7, 2]
    handle.assert_awaited_once_with(update(1))
    assert TOKEN not in caplog.text
    assert "private" not in caplog.text


@pytest.mark.parametrize("response", [(409, {}), (401, {}), ok({}), ok(update(True))])
def test_fail_closed_before_ack(tmp_path, response):
    handle = AsyncMock()
    reader = TelegramPolling(TOKEN, tmp_path, handle, transport=AsyncMock(return_value=response))
    with pytest.raises(IntakeError):
        asyncio.run(reader.run(passes=1))
    handle.assert_not_awaited()


def test_singleton_and_cancellation(tmp_path):
    async def exercise():
        entered = asyncio.Event()

        async def wait(*_args):
            entered.set()
            await asyncio.Event().wait()

        first = TelegramPolling(TOKEN, tmp_path, AsyncMock(), transport=wait)
        second = TelegramPolling(
            TOKEN, tmp_path, AsyncMock(), transport=AsyncMock(return_value=ok())
        )
        task = asyncio.create_task(first.run())
        await asyncio.wait_for(entered.wait(), timeout=2)
        with pytest.raises(IntakeError, match="exclusive"):
            await second.run(passes=1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await second.run(passes=1)

    asyncio.run(exercise())


def test_random_new_sequence_after_week_offline(tmp_path):
    handle = AsyncMock()
    api = AsyncMock(side_effect=[ok(update(999)), ok(update(1))])
    for now in [1, 800000]:
        reader = TelegramPolling(TOKEN, tmp_path, handle, transport=api, clock=lambda now=now: now)
        asyncio.run(reader.run(passes=1))
    assert handle.await_count == 2
    assert api.await_args.args[1]["offset"] == 0


def test_blank_token_refused(tmp_path):
    with pytest.raises(ValueError, match="Invalid bot"):
        TelegramPolling(" ", tmp_path, AsyncMock())


def test_ignore_group_forged_sender_inline_bot_and_unknown_updates(tmp_path):
    group = update(1)
    group["message"]["chat"]["type"] = "group"
    forged = update(2, "callback_query")
    forged["callback_query"]["from"]["id"] = 99
    bot = update(3)
    bot["message"]["from"]["is_bot"] = True
    inline = update(4, "callback_query")
    del inline["callback_query"]["message"]
    handle = AsyncMock()
    api = AsyncMock(return_value=ok(group, forged, bot, inline, {"update_id": 5}, update(6)))
    asyncio.run(TelegramPolling(TOKEN, tmp_path, handle, transport=api).run(passes=1))
    handle.assert_awaited_once_with(update(6))


def test_a_batch_read_after_the_flag_closed_is_not_confirmed(tmp_path):
    """Closing the flag during a long poll handles nothing and keeps the batch at Telegram."""
    states = iter([True, False, True, True])
    api = AsyncMock(side_effect=[ok(update(21)), ok(update(21))])
    handle = AsyncMock()

    async def no_wait(_):
        return None

    reader = TelegramPolling(
        TOKEN, tmp_path, handle, transport=api, enabled=lambda: next(states), sleep=no_wait
    )
    asyncio.run(reader.run(passes=1))
    handle.assert_not_awaited()
    asyncio.run(reader.run(passes=1))
    assert [c.args[1]["offset"] for c in api.await_args_list] == [0, 0]
    assert [c.args[0]["update_id"] for c in handle.await_args_list] == [21]
