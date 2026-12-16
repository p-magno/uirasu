"""In-memory FeatureFlagPort adapter for offline tests and demos (ADR 0074)."""

from __future__ import annotations

from dataclasses import dataclass, field

__all__ = ["FlagChange", "InMemoryFeatureFlags"]


@dataclass(frozen=True, slots=True)
class FlagChange:
    """Audit entry recorded whenever a flag is disabled via the kill switch."""

    flag: str
    reason: str


@dataclass
class InMemoryFeatureFlags:
    """Deterministic FeatureFlagPort backed by a plain dictionary."""

    flags: dict[str, bool] = field(default_factory=dict)
    fail_disable: bool = False
    disabled_history: list[FlagChange] = field(default_factory=list)

    def is_enabled(self, flag: str, *, default: bool = True) -> bool:
        return self.flags.get(flag, default)

    async def disable(self, flag: str, *, reason: str) -> bool:
        if self.fail_disable:
            return False
        self.flags[flag] = False
        self.disabled_history.append(FlagChange(flag=flag, reason=reason))
        return True
