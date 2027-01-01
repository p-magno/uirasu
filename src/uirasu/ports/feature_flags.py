"""FeatureFlagPort: external kill switches and runtime flags without vendor lock-in (ADR 0074)."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

__all__ = [
    "FAIL_CLOSED_FLAGS",
    "FLAG_COUPONS",
    "FLAG_LLM_ENRICHMENT",
    "FLAG_OFFER_CARDS",
    "FLAG_PHOTO_PREVIEW",
    "FLAG_UNCHECKED_ALERTS",
    "FLAG_WATCH_CHAT",
    "SAFE_MITIGATION_FLAGS",
    "FeatureFlagPort",
]

FLAG_COUPONS = "enable_coupons"
FLAG_PHOTO_PREVIEW = "enable_photo_preview"
FLAG_LLM_ENRICHMENT = "enable_llm_enrichment"
# Official product images and Offer Cards (ADR 0049): callers ask with ``default=False``.
FLAG_OFFER_CARDS = "enable_offer_cards"
# The pilot's Telegram intake (ADR 0086): off by default, and off whenever flags are unreachable.
FLAG_WATCH_CHAT = "enable_watch_chat"
# Personal alerts for posts whose store link was not opened (ADR 0116): off by default, and off
# whenever flags are unreachable.
FLAG_UNCHECKED_ALERTS = "enable_unchecked_alerts"

# Non-destructive feature toggles the 3A ops watcher may turn off automatically (ADR 0074).
SAFE_MITIGATION_FLAGS: frozenset[str] = frozenset(
    {
        FLAG_COUPONS,
        FLAG_PHOTO_PREVIEW,
        FLAG_LLM_ENRICHMENT,
    }
)

# Flags an adapter reads as off unless its latest refresh succeeded (they open doors to outsiders).
FAIL_CLOSED_FLAGS: frozenset[str] = frozenset({FLAG_WATCH_CHAT, FLAG_UNCHECKED_ALERTS})


@runtime_checkable
class FeatureFlagPort(Protocol):
    """Evaluates and (optionally) disables runtime feature flags."""

    def is_enabled(self, flag: str, *, default: bool = True) -> bool:
        """Return whether ``flag`` is enabled, falling back to ``default`` when unknown."""
        ...

    async def disable(self, flag: str, *, reason: str) -> bool:
        """Turn ``flag`` off as an operational kill switch; return ``True`` when applied."""
        ...
