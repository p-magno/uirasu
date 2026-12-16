"""OpsAlertPort: operational alerts sent to the operator's admin channel (ADR 0074)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol, runtime_checkable

__all__ = ["AlertSeverity", "OpsAlert", "OpsAlertPort"]


class AlertSeverity(StrEnum):
    """How urgent an operational alert is."""

    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


@dataclass(frozen=True, slots=True)
class OpsAlert:
    """One operational alert delivered to the operator."""

    title: str
    body: str
    severity: AlertSeverity = AlertSeverity.WARNING
    component: str = "uirasu"
    shadow_3c: bool = False


@runtime_checkable
class OpsAlertPort(Protocol):
    """Delivers operational alerts without crashing the engine when delivery fails."""

    async def send(self, alert: OpsAlert) -> bool:
        """Send ``alert`` to the operator; return ``True`` when delivered."""
        ...
