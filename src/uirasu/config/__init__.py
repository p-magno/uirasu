"""TOML configuration loading and edge validation adapters (ADR 0001, ADR 0013, ADR 0025)."""

from uirasu.config.loader import (
    CONFIG_FILES,
    OPTIONAL_CONFIG_FILES,
    ConfigError,
    UirasuConfig,
    WatchRuleConfig,
    load_config,
)

__all__ = [
    "CONFIG_FILES",
    "OPTIONAL_CONFIG_FILES",
    "ConfigError",
    "UirasuConfig",
    "WatchRuleConfig",
    "load_config",
]
