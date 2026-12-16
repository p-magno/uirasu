"""Telegram private admin alert adapter (2A in ADR 0074)."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

import aiohttp

from uirasu.app.log import redact
from uirasu.ports.ops_alerts import AlertSeverity, OpsAlert

__all__ = ["TelegramAdminAlerts", "TelegramTransport", "format_alert_text"]

_DEFAULT_TIMEOUT_SECONDS = 10.0
_MAX_MESSAGE_LENGTH = 3900
_TELEGRAM_API_BASE = "https://api.telegram.org"
_log = logging.getLogger("uirasu.ops_alerts.telegram")

_SEVERITY_TAG = {
    AlertSeverity.INFO: "[INFO]",
    AlertSeverity.WARNING: "[ALERTA]",
    AlertSeverity.CRITICAL: "[CRÍTICO]",
}

TelegramTransport = Callable[[str, Mapping[str, Any]], Awaitable[tuple[int, dict[str, Any]]]]


async def _aiohttp_post(
    url: str, payload: Mapping[str, Any]
) -> tuple[int, dict[str, Any]]:  # pragma: no cover
    timeout = aiohttp.ClientTimeout(total=_DEFAULT_TIMEOUT_SECONDS)
    async with (
        aiohttp.ClientSession(timeout=timeout) as session,
        session.post(url, json=payload) as response,
    ):
        data = await response.json(content_type=None)
        return response.status, data if isinstance(data, dict) else {}


def format_alert_text(alert: OpsAlert) -> str:
    """Render ``alert`` as plain, secret-redacted text ready for Telegram."""
    prefix = "[SIMULAÇÃO 3C] " if alert.shadow_3c else ""
    tag = _SEVERITY_TAG[alert.severity]
    text = f"{prefix}{tag} {alert.title}\nComponente: {alert.component}\n{alert.body}"
    cleaned = redact(text)
    if len(cleaned) > _MAX_MESSAGE_LENGTH:
        return cleaned[: _MAX_MESSAGE_LENGTH - 3] + "..."
    return cleaned


@dataclass
class TelegramAdminAlerts:
    """Sends operational alerts to the operator's private Telegram chat/channel (fail-open)."""

    bot_token: str = field(repr=False)
    chat_id: str | int
    transport: TelegramTransport = _aiohttp_post

    def __post_init__(self) -> None:
        self.bot_token = self.bot_token.strip()
        self.chat_id = str(self.chat_id).strip()
        if not self.bot_token:
            raise ValueError("bot_token must not be empty.")
        if not self.chat_id:
            raise ValueError("chat_id must not be empty.")

    async def send(self, alert: OpsAlert) -> bool:
        """Send ``alert`` to the private admin chat; never raises on network or API errors."""
        url = f"{_TELEGRAM_API_BASE}/bot{self.bot_token}/sendMessage"
        payload = {
            "chat_id": self.chat_id,
            "text": format_alert_text(alert),
            "disable_web_page_preview": True,
        }
        try:
            status, data = await self.transport(url, payload)
        except Exception as error:
            _log.warning(
                "telegram ops alert failed",
                extra={"error_type": type(error).__name__, "reason": redact(str(error))},
            )
            return False
        if status != 200 or not data.get("ok", False):
            _log.warning(
                "telegram ops alert rejected",
                extra={"status": status, "component": alert.component},
            )
            return False
        return True
