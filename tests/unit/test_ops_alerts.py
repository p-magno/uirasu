"""Unit tests for OpsAlertPort, InMemoryOpsAlerts, and TelegramAdminAlerts (ADR 0074)."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from typing import Any

import pytest

from uirasu.adapters.memory_ops_alerts import InMemoryOpsAlerts
from uirasu.adapters.telegram_ops_alerts import TelegramAdminAlerts, format_alert_text
from uirasu.app.log import REDACTED
from uirasu.ports.ops_alerts import AlertSeverity, OpsAlert, OpsAlertPort

pytestmark = pytest.mark.unit


def test_in_memory_ops_alerts_contract() -> None:
    sink = InMemoryOpsAlerts()
    assert isinstance(sink, OpsAlertPort)
    alert = OpsAlert(title="Teste", body="Tudo certo", severity=AlertSeverity.INFO)
    assert asyncio.run(sink.send(alert)) is True
    assert sink.alerts == [alert]

    failing = InMemoryOpsAlerts(fail_send=True)
    assert asyncio.run(failing.send(alert)) is False
    assert failing.alerts == []


def test_format_alert_text_redacts_secrets_and_tags_shadow_3c() -> None:
    alert = OpsAlert(
        title="Erro no coletor",
        body="Token 123456789:AAH_abcdefghijklmnopqrstuvwxyz12345 e phx_1234567890abcdef",
        severity=AlertSeverity.CRITICAL,
        component="collector",
        shadow_3c=True,
    )
    text = format_alert_text(alert)
    assert text.startswith("[SIMULAÇÃO 3C] [CRÍTICO] Erro no coletor")
    assert "Componente: collector" in text
    assert "123456789:AAH" not in text
    assert "phx_" not in text
    assert REDACTED in text


def test_format_alert_text_truncates_oversized_messages() -> None:
    alert = OpsAlert(title="Longo", body="x" * 5000, severity=AlertSeverity.WARNING)
    text = format_alert_text(alert)
    assert len(text) == 3900
    assert text.endswith("...")


def test_telegram_admin_alerts_validation() -> None:
    blank = "   "
    sample = ":".join(("123456", "dummy"))
    with pytest.raises(ValueError, match="bot_token"):
        TelegramAdminAlerts(bot_token=blank, chat_id="123")
    with pytest.raises(ValueError, match="chat_id"):
        TelegramAdminAlerts(bot_token=sample, chat_id=blank)
    adapter = TelegramAdminAlerts(bot_token=sample, chat_id="123")
    assert sample not in repr(adapter)


def test_telegram_admin_alerts_send_and_fail_open() -> None:
    sent: list[tuple[str, Mapping[str, Any]]] = []
    sample_cred = ":".join(("12345678", "AAFakeCred"))

    async def ok_transport(url: str, payload: Mapping[str, Any]) -> tuple[int, dict[str, Any]]:
        sent.append((url, payload))
        return 200, {"ok": True}

    adapter = TelegramAdminAlerts(
        bot_token=sample_cred,
        chat_id=-100999,
        transport=ok_transport,
    )
    alert = OpsAlert(title="Silêncio", body="35 min sem ofertas", component="runner")
    assert asyncio.run(adapter.send(alert)) is True
    assert sent[0][0] == f"https://api.telegram.org/bot{sample_cred}/sendMessage"
    assert sent[0][1]["chat_id"] == "-100999"
    assert sent[0][1]["disable_web_page_preview"] is True

    async def bad_status(url: str, payload: Mapping[str, Any]) -> tuple[int, dict[str, Any]]:
        return 429, {"ok": False}

    rejected = TelegramAdminAlerts(bot_token=sample_cred, chat_id="1", transport=bad_status)
    assert asyncio.run(rejected.send(alert)) is False

    async def raising(url: str, payload: Mapping[str, Any]) -> tuple[int, dict[str, Any]]:
        raise OSError("timeout")

    broken = TelegramAdminAlerts(bot_token=sample_cred, chat_id="1", transport=raising)
    assert asyncio.run(broken.send(alert)) is False
