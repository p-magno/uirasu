"""In-memory OpsAlertPort adapter for offline tests (ADR 0074)."""

from __future__ import annotations

from dataclasses import dataclass, field

from uirasu.ports.ops_alerts import OpsAlert

__all__ = ["InMemoryOpsAlerts"]


@dataclass
class InMemoryOpsAlerts:
    """Stores delivered operational alerts in memory for tests."""

    alerts: list[OpsAlert] = field(default_factory=list)
    fail_send: bool = False

    async def send(self, alert: OpsAlert) -> bool:
        if self.fail_send:
            return False
        self.alerts.append(alert)
        return True
