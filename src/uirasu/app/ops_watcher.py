"""3A Ops Watcher with 3C Shadow Mode for measuring false positives (ADR 0074, #200).

The watcher monitors operational signals from sources, publishers, and feature components:

- **Abnormal silence:** if no activity arrives for ``silence_threshold`` during the active local
  daytime window, sends a warning alert (rate-limited by ``alert_cooldown``).
- **3A safe auto-mitigation:** when a component linked to a flag in ``SAFE_MITIGATION_FLAGS`` hits
  ``error_threshold`` consecutive failures, disables that flag via ``FeatureFlagPort`` and alerts
  the operator with the redacted cause.
- **3C shadow mode:** when a severe failure would require a broad 3C intervention (disabling a
  non-safe flag, pausing a publisher, or restarting a service), the watcher **never executes it**.
  It logs a ``ShadowAction`` in ``ShadowActionStore`` and sends a ``[SIMULAÇÃO 3C]`` alert so the
  operator can label true/false positives and measure ``false_positive_rate`` before enabling 3C.
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from zoneinfo import ZoneInfo

from uirasu.app.log import redact
from uirasu.ports.feature_flags import SAFE_MITIGATION_FLAGS, FeatureFlagPort
from uirasu.ports.ops_alerts import AlertSeverity, OpsAlert, OpsAlertPort

__all__ = [
    "DEFAULT_ACTIVE_END_HOUR",
    "DEFAULT_ACTIVE_START_HOUR",
    "DEFAULT_ALERT_COOLDOWN",
    "DEFAULT_ERROR_THRESHOLD",
    "DEFAULT_SILENCE_THRESHOLD",
    "DEFAULT_TIMEZONE",
    "OpsWatcher",
    "ShadowAction",
    "ShadowActionStore",
    "ShadowMetrics",
    "ShadowVerdict",
]

DEFAULT_SILENCE_THRESHOLD = timedelta(minutes=30)
DEFAULT_ALERT_COOLDOWN = timedelta(minutes=60)
DEFAULT_ERROR_THRESHOLD = 3
DEFAULT_ACTIVE_START_HOUR = 8
DEFAULT_ACTIVE_END_HOUR = 23
DEFAULT_TIMEZONE = "America/Sao_Paulo"
_log = logging.getLogger("uirasu.ops_watcher")


class ShadowVerdict(StrEnum):
    """Operator classification of a simulated 3C action."""

    PENDING = "pending"
    TRUE_POSITIVE = "true_positive"
    FALSE_POSITIVE = "false_positive"


@dataclass(frozen=True, slots=True)
class ShadowAction:
    """One broad 3C action simulated in shadow mode without execution."""

    id: str
    recorded_at: datetime
    action_kind: str
    target: str
    reason: str
    verdict: ShadowVerdict = ShadowVerdict.PENDING

    def to_dict(self) -> dict[str, str]:
        return {
            "id": self.id,
            "recorded_at": self.recorded_at.isoformat(),
            "action_kind": self.action_kind,
            "target": self.target,
            "reason": self.reason,
            "verdict": self.verdict.value,
        }

    @classmethod
    def from_dict(cls, data: dict[str, str]) -> ShadowAction:
        return cls(
            id=data["id"],
            recorded_at=datetime.fromisoformat(data["recorded_at"]),
            action_kind=data["action_kind"],
            target=data["target"],
            reason=data["reason"],
            verdict=ShadowVerdict(data.get("verdict", ShadowVerdict.PENDING.value)),
        )


@dataclass(frozen=True, slots=True)
class ShadowMetrics:
    """False-positive summary used to decide whether 3C autonomy is safe."""

    total: int
    reviewed: int
    pending: int
    true_positives: int
    false_positives: int
    false_positive_rate: float | None


@dataclass
class ShadowActionStore:
    """Stores simulated 3C actions in memory and optionally in a JSONL file."""

    path: Path | None = None
    _actions: list[ShadowAction] = field(default_factory=list, init=False)

    def __post_init__(self) -> None:
        if self.path is not None and self.path.exists():
            loaded: list[ShadowAction] = []
            for lineno, line in enumerate(
                self.path.read_text(encoding="utf-8").splitlines(), start=1
            ):
                if not line.strip():
                    continue
                try:
                    loaded.append(ShadowAction.from_dict(json.loads(line)))
                except (json.JSONDecodeError, KeyError, ValueError) as error:
                    _log.warning(
                        "skipping corrupted shadow action line",
                        extra={"line": lineno, "error_type": type(error).__name__},
                    )
            self._actions = loaded

    @property
    def actions(self) -> tuple[ShadowAction, ...]:
        return tuple(self._actions)

    def record(
        self,
        *,
        recorded_at: datetime,
        action_kind: str,
        target: str,
        reason: str,
    ) -> ShadowAction:
        action = ShadowAction(
            id=f"s3c-{len(self._actions) + 1:04d}",
            recorded_at=recorded_at,
            action_kind=action_kind,
            target=target,
            reason=redact(reason),
        )
        self._actions.append(action)
        self._persist()
        return action

    def mark_verdict(self, action_id: str, verdict: ShadowVerdict) -> ShadowAction:
        for index, action in enumerate(self._actions):
            if action.id == action_id:
                updated = replace(action, verdict=verdict)
                self._actions[index] = updated
                self._persist()
                return updated
        raise KeyError(f"Unknown shadow action id: {action_id!r}")

    def metrics(self) -> ShadowMetrics:
        total = len(self._actions)
        true_positives = sum(a.verdict is ShadowVerdict.TRUE_POSITIVE for a in self._actions)
        false_positives = sum(a.verdict is ShadowVerdict.FALSE_POSITIVE for a in self._actions)
        reviewed = true_positives + false_positives
        pending = total - reviewed
        rate = None if reviewed == 0 else false_positives / reviewed
        return ShadowMetrics(
            total=total,
            reviewed=reviewed,
            pending=pending,
            true_positives=true_positives,
            false_positives=false_positives,
            false_positive_rate=rate,
        )

    def _persist(self) -> None:
        if self.path is None:
            return
        payload = "".join(
            json.dumps(action.to_dict(), ensure_ascii=False, sort_keys=True) + "\n"
            for action in self._actions
        )
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(payload, encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError as error:
            _log.warning(
                "failed to persist shadow action log",
                extra={"error_type": type(error).__name__, "reason": redact(str(error))},
            )


@dataclass
class OpsWatcher:
    """Monitors failures and silence, mitigates safe flags (3A), and shadows 3C actions."""

    flags: FeatureFlagPort
    alerts: OpsAlertPort
    shadow_store: ShadowActionStore = field(default_factory=ShadowActionStore)
    error_threshold: int = DEFAULT_ERROR_THRESHOLD
    silence_threshold: timedelta = DEFAULT_SILENCE_THRESHOLD
    alert_cooldown: timedelta = DEFAULT_ALERT_COOLDOWN
    active_start_hour: int = DEFAULT_ACTIVE_START_HOUR
    active_end_hour: int = DEFAULT_ACTIVE_END_HOUR
    timezone: str = DEFAULT_TIMEZONE
    clock: Callable[[], datetime] = field(default=lambda: datetime.now(UTC))
    _error_counts: dict[str, int] = field(default_factory=dict, init=False)
    _last_alert_at: dict[str, datetime] = field(default_factory=dict, init=False)
    _last_activity_at: datetime | None = field(default=None, init=False)
    _last_source: str = field(default="", init=False)

    def __post_init__(self) -> None:
        if self.error_threshold < 1:
            raise ValueError("error_threshold must be >= 1.")
        if self.silence_threshold <= timedelta(0):
            raise ValueError("silence_threshold must be positive.")
        if not (0 <= self.active_start_hour < self.active_end_hour <= 24):
            raise ValueError("active hours must satisfy 0 <= start < end <= 24.")
        self._tz = ZoneInfo(self.timezone)

    def _in_cooldown(self, key: str, now: datetime) -> bool:
        previous = self._last_alert_at.get(key)
        return previous is not None and (now - previous) < self.alert_cooldown

    def record_activity(self, source: str, *, now: datetime | None = None) -> None:
        """Record that ``source`` delivered or processed activity."""
        self._last_activity_at = self.clock() if now is None else now
        self._last_source = source
        self._last_alert_at.pop("silence", None)

    def record_component_ok(self, component: str) -> None:
        """Reset the consecutive failure counter for ``component``."""
        self._error_counts.pop(component, None)

    async def check_silence(self, *, now: datetime | None = None) -> bool:
        """Alert if no activity occurred within ``silence_threshold`` during active hours."""
        current = self.clock() if now is None else now
        if self._last_activity_at is None:
            return False
        local_hour = current.astimezone(self._tz).hour
        if not (self.active_start_hour <= local_hour < self.active_end_hour):
            return False
        elapsed = current - self._last_activity_at
        if elapsed < self.silence_threshold or self._in_cooldown("silence", current):
            return False
        minutes = int(elapsed.total_seconds() // 60)
        self._last_alert_at["silence"] = current
        await self._safe_send_alert(
            OpsAlert(
                title=f"Silêncio anormal ({minutes} min sem atividade)",
                body=(
                    f"Última atividade registrada há {minutes} min "
                    f"(fonte: {self._last_source or 'desconhecida'})."
                ),
                severity=AlertSeverity.WARNING,
                component="runner",
            )
        )
        return True

    async def record_component_error(
        self,
        component: str,
        reason: str,
        *,
        flag: str | None = None,
        now: datetime | None = None,
    ) -> str:
        """Track a failure for ``component``; mitigate via 3A or shadow 3C when threshold hits.

        Returns one of ``"counted"``, ``"cooldown"``, ``"mitigated_3a"``,
        ``"mitigation_failed_3a"``, or ``"shadow_3c"``.
        """
        current = self.clock() if now is None else now
        count = self._error_counts.get(component, 0) + 1
        self._error_counts[component] = count
        if count < self.error_threshold:
            return "counted"
        cooldown_key = f"component:{component}"
        if self._in_cooldown(cooldown_key, current):
            return "cooldown"
        self._last_alert_at[cooldown_key] = current
        safe_reason = redact(reason)
        if flag is not None and flag in SAFE_MITIGATION_FLAGS:
            return await self._mitigate_safe_flag(component, flag, count, safe_reason)
        action_kind = "disable_unsafe_flag" if flag is not None else "pause_component"
        target = flag if flag is not None else component
        await self._record_shadow_3c(
            action_kind=action_kind,
            target=target,
            reason=f"{count} falhas consecutivas em {component}: {safe_reason}",
            now=current,
        )
        return "shadow_3c"

    async def propose_severe_action(
        self,
        action_kind: str,
        target: str,
        reason: str,
        *,
        now: datetime | None = None,
    ) -> ShadowAction:
        """Record a broad 3C action in shadow mode without executing it."""
        current = self.clock() if now is None else now
        return await self._record_shadow_3c(
            action_kind=action_kind,
            target=target,
            reason=redact(reason),
            now=current,
        )

    async def _safe_send_alert(self, alert: OpsAlert) -> None:
        try:
            await self.alerts.send(alert)
        except Exception as error:
            _log.warning(
                "ops alert delivery raised unexpectedly",
                extra={"error_type": type(error).__name__, "reason": redact(str(error))},
            )

    async def _mitigate_safe_flag(
        self, component: str, flag: str, count: int, safe_reason: str
    ) -> str:
        try:
            disabled = await self.flags.disable(flag, reason=safe_reason)
        except Exception as error:
            _log.warning(
                "feature flag disable raised unexpectedly",
                extra={
                    "flag": flag,
                    "error_type": type(error).__name__,
                    "reason": redact(str(error)),
                },
            )
            disabled = False
        if disabled:
            status_line = f"Ação 3A aplicada: flag segura '{flag}' desligada automaticamente."
            outcome = "mitigated_3a"
        else:
            status_line = (
                f"Falha ao desligar a flag segura '{flag}' automaticamente; "
                "verifique o serviço de flags."
            )
            outcome = "mitigation_failed_3a"
        _log.warning(
            "ops watcher safe flag mitigation",
            extra={"component": component, "flag": flag, "outcome": outcome, "count": count},
        )
        await self._safe_send_alert(
            OpsAlert(
                title=f"Falhas repetidas em {component} ({count}x)",
                body=f"{status_line}\nÚltimo erro: {safe_reason}",
                severity=AlertSeverity.WARNING if disabled else AlertSeverity.CRITICAL,
                component=component,
            )
        )
        return outcome

    async def _record_shadow_3c(
        self,
        *,
        action_kind: str,
        target: str,
        reason: str,
        now: datetime,
    ) -> ShadowAction:
        action = self.shadow_store.record(
            recorded_at=now,
            action_kind=action_kind,
            target=target,
            reason=reason,
        )
        _log.info(
            "ops watcher 3c shadow action recorded",
            extra={"action_id": action.id, "action_kind": action_kind, "target": target},
        )
        await self._safe_send_alert(
            OpsAlert(
                title=f"Teria executado {action_kind} em {target} ({action.id})",
                body=(
                    f"Nenhuma ação destrutiva foi executada (modo 3A).\n"
                    f"Motivo: {action.reason}\n"
                    f"Classifique {action.id} como verdadeiro ou falso positivo para avaliar 3C."
                ),
                severity=AlertSeverity.WARNING,
                component=target,
                shadow_3c=True,
            )
        )
        return action
