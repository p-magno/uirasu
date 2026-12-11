"""Uirasu: pure, modular deal-monitoring, curated resale radar, and routing engine."""

__version__ = "0.1.0"

ENTRY_POINT_GROUPS: tuple[str, ...] = (
    "uirasu.sources",
    "uirasu.publishers",
    "uirasu.affiliators",
)

__all__ = ["ENTRY_POINT_GROUPS", "__version__"]
