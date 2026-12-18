"""The watch chat contract types and the in-memory sessions (issue #207)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from uirasu.adapters.memory_watch_chat_sessions import MemoryWatchChatSessions
from uirasu.ports.watch_chat import (
    Button,
    ButtonTap,
    ChatReply,
    ChatSession,
    ChatText,
    PendingAction,
    PendingConfirmation,
    PrivateChat,
    VariantSuggestion,
    WatchChatSessions,
)

pytestmark = pytest.mark.unit

T0 = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)


class TestContract:
    @pytest.mark.parametrize("chat_id", [0, -100123, True, "1001", 1.5])
    def test_only_private_chat_ids(self, chat_id) -> None:
        with pytest.raises(ValueError, match="chat_id"):
            PrivateChat(chat_id)

    def test_chat_ids_stay_out_of_reprs(self) -> None:
        update = ChatText(1, PrivateChat(987654321), "/ajuda")
        assert "987654321" not in repr(update)

    @pytest.mark.parametrize("update_id", [-1, True, "1"])
    def test_update_ids(self, update_id) -> None:
        with pytest.raises(ValueError, match="update_id"):
            ChatText(update_id, PrivateChat(1), "x")

    def test_updates_check_their_parts(self) -> None:
        with pytest.raises(TypeError):
            ChatText(1, 1001, "x")  # type: ignore[arg-type]
        with pytest.raises(TypeError):
            ChatText(1, PrivateChat(1), None)  # type: ignore[arg-type]
        with pytest.raises(TypeError):
            ButtonTap(1, 1001, "w1:menu", "cb")  # type: ignore[arg-type]
        with pytest.raises(TypeError):
            ButtonTap(1, PrivateChat(1), None, "cb")  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="callback_id"):
            ButtonTap(1, PrivateChat(1), "w1:menu", "")
        with pytest.raises(ValueError, match="message_id"):
            ButtonTap(1, PrivateChat(1), "w1:menu", "cb", "5")  # type: ignore[arg-type]

    def test_button_limits(self) -> None:
        Button("ok", "w" * 64)
        with pytest.raises(ValueError, match="64 bytes"):
            Button("ok", "é" * 33)
        with pytest.raises(ValueError, match="label"):
            Button(" ", "x")
        with pytest.raises(ValueError, match="label"):
            Button("x" * 65, "x")
        with pytest.raises(ValueError, match="data"):
            Button("ok", "")

    def test_reply_rows(self) -> None:
        reply = ChatReply("oi", [[Button("a", "b")]])  # type: ignore[list-item]
        assert reply.buttons == ((Button("a", "b"),),)
        with pytest.raises(ValueError, match="text"):
            ChatReply(" ")
        with pytest.raises(ValueError, match="row"):
            ChatReply("oi", ((),))

    def test_suggestions_and_request_ids(self) -> None:
        with pytest.raises(ValueError, match="key"):
            VariantSuggestion("Bad Key", "x", "y")
        with pytest.raises(ValueError, match="evidence"):
            VariantSuggestion("ok", "x", " ")
        pending = PendingConfirmation("abc", PendingAction.CREATE)
        assert pending.request_id == "chat-abc"


class TestMemorySessions:
    def test_is_a_session_store(self) -> None:
        assert isinstance(MemoryWatchChatSessions(), WatchChatSessions)

    def test_expired_sessions_read_as_missing(self) -> None:
        sessions = MemoryWatchChatSessions()
        sessions.put("owner-a", ChatSession(expires_at=T0 + timedelta(minutes=1)))
        assert sessions.get("owner-a", now=T0) is not None
        assert sessions.get("owner-a", now=T0 + timedelta(minutes=1)) is None
        assert len(sessions) == 0
        assert sessions.get("owner-b", now=T0) is None

    def test_the_bound_drops_the_session_that_expires_first(self) -> None:
        sessions = MemoryWatchChatSessions(max_owners=2)
        sessions.put("owner-a", ChatSession(expires_at=T0 + timedelta(minutes=5)))
        sessions.put("owner-b", ChatSession(expires_at=T0 + timedelta(minutes=1)))
        sessions.put("owner-a", ChatSession(expires_at=T0 + timedelta(minutes=6)))
        sessions.put("owner-c", ChatSession(expires_at=T0 + timedelta(minutes=9)))
        assert len(sessions) == 2
        assert sessions.get("owner-b", now=T0) is None
        sessions.drop("owner-a")
        sessions.drop("owner-a")
        assert sessions.get("owner-a", now=T0) is None

    @pytest.mark.parametrize("bound", [0, True, "5"])
    def test_bound_must_be_positive(self, bound) -> None:
        with pytest.raises(ValueError, match="max_owners"):
            MemoryWatchChatSessions(max_owners=bound)

    def test_owner_and_session_are_checked(self) -> None:
        sessions = MemoryWatchChatSessions()
        with pytest.raises(ValueError, match="owner"):
            sessions.get("1001 chat", now=T0)
        with pytest.raises(TypeError):
            sessions.put("owner-a", {"expires_at": T0})  # type: ignore[arg-type]
