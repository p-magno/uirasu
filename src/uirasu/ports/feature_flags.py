"""FeatureFlagPort: external kill switches and runtime flags without vendor lock-in (ADR 0074)."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

__all__ = [
    "FLAG_COUPONS",
    "FLAG_LLM_ENRICHMENT",
    "FLAG_PHOTO_PREVIEW",
    "SAFE_MITIGATION_FLAGS",
    "FeatureFlagPort",
]

FLAG_COUPONS = "enable_coupons"
FLAG_PHOTO_PREVIEW = "enable_photo_preview"
FLAG_LLM_ENRICHMENT = "enable_llm_enrichment"

# Non-destructive feature toggles the 3A ops watcher may turn off automatically (ADR 0074).
SAFE_MITIGATION_FLAGS: frozenset[str] = frozenset(
    {
        FLAG_COUPONS,
        FLAG_PHOTO_PREVIEW,
        FLAG_LLM_ENRICHMENT,
    }
)


@runtime_checkable
class FeatureFlagPort(Protocol):
    """Evaluates and (optionally) disables runtime feature flags."""

    def is_enabled(self, flag: str, *, default: bool = True) -> bool:
        """Return whether ``flag`` is enabled, falling back to ``default`` when unknown."""
        ...

    async def disable(self, flag: str, *, reason: str) -> bool:
        """Turn ``flag`` off as an operational kill switch; return ``True`` when applied."""
        ...
