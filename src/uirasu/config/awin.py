"""The ``awin.toml`` configuration and secret loader for the Awin Source plugin (#41, ADR 0040).

Following ADR 0037 and ADR 0040, the plugin reads its own TOML file pointed to by ``UIRASU_AWIN``
so ``sources.toml`` only names the plugin. Every ``[[sources]]`` entry starts disabled
(``enabled = false``) and carries only the settings shared across Awin's official interfaces:

- ``source``: the Source id in ``sources.toml``;
- ``enabled``: whether the Awin Source is active (default ``false``);
- ``publisher_id``: the owner's numeric Awin Publisher ID;
- ``market``: the Market of the offers (for example ``"BR"``);
- ``advertiser_ids`` (optional): up to 50 distinct numeric Awin Advertiser IDs;
- ``poll_minutes``: wait between polls in minutes (1 to 1440, default 60).

The Awin API token is never stored in ``awin.toml``. ``load_awin_token`` reads it only from the
``AWIN_API_TOKEN`` environment variable or, on POSIX systems, from a regular file with mode
``0600`` named by ``AWIN_API_TOKEN_FILE``, and never repeats the secret in error messages. On
Windows, ``AWIN_API_TOKEN_FILE`` is refused because ``chmod`` cannot enforce mode ``0600``.
"""

from __future__ import annotations

import errno
import os
import stat
import sys
import unicodedata
from collections.abc import Mapping
from pathlib import Path
from typing import Annotated

from pydantic import Field, StrictBool, StrictInt, field_validator, model_validator

from uirasu.config.loader import ConfigError, Identifier, MarketField, _Model, _read, _validate

__all__ = [
    "AWIN_CONFIG_ENV",
    "AWIN_FILE",
    "AWIN_TOKEN_ENV",
    "AWIN_TOKEN_FILE_ENV",
    "AwinConfig",
    "AwinSourceConfig",
    "load_awin_config",
    "load_awin_token",
]

AWIN_FILE = "awin.toml"
AWIN_CONFIG_ENV = "UIRASU_AWIN"
AWIN_TOKEN_ENV = "AWIN_API_TOKEN"  # noqa: S105 - environment variable name, not a secret
AWIN_TOKEN_FILE_ENV = "AWIN_API_TOKEN_FILE"  # noqa: S105 - environment variable name, not a secret

_TOKEN_FILE_MODE = 0o600
_MAX_TOKEN_BYTES = 4096
_MAX_ADVERTISERS = 50
_MAX_SOURCES = 50
_MAX_CONFIG_BYTES = 256 * 1024


class AwinSourceConfig(_Model):
    """One Awin Source entry in ``awin.toml``; starts disabled by default."""

    source: Identifier
    enabled: StrictBool = False
    publisher_id: Annotated[str, Field(pattern=r"^[1-9][0-9]{0,18}$")]
    market: MarketField
    advertiser_ids: Annotated[
        tuple[Annotated[StrictInt, Field(ge=1)], ...],
        Field(max_length=_MAX_ADVERTISERS),
    ] = ()
    poll_minutes: Annotated[StrictInt, Field(ge=1, le=1440)] = 60

    @field_validator("advertiser_ids")
    @classmethod
    def _distinct_advertiser_ids(cls, value: tuple[int, ...]) -> tuple[int, ...]:
        if len(set(value)) != len(value):
            raise ValueError("advertiser_ids must not contain duplicates")
        return value


class AwinConfig(_Model):
    """All Awin Source entries in ``awin.toml``, one per Source id."""

    sources: Annotated[tuple[AwinSourceConfig, ...], Field(min_length=1, max_length=_MAX_SOURCES)]

    @model_validator(mode="after")
    def _one_entry_per_source(self) -> AwinConfig:
        seen: set[str] = set()
        duplicates: set[str] = set()
        for entry in self.sources:
            if entry.source in seen:
                duplicates.add(entry.source)
            else:
                seen.add(entry.source)
        if duplicates:
            twice = sorted(duplicates)
            raise ValueError(f"a Source can have only one Awin entry; listed twice: {twice}")
        return self

    def for_source(self, source_id: str) -> AwinSourceConfig:
        """Return the Awin entry for ``source_id``; raise ``ConfigError`` listing known ones."""
        for entry in self.sources:
            if entry.source == source_id:
                return entry
        known = ", ".join(sorted(entry.source for entry in self.sources))
        raise ConfigError(f"{AWIN_FILE}: no Awin entry for Source {source_id!r} (entries: {known})")


def load_awin_config(path: str | Path) -> AwinConfig:
    """Load and validate ``awin.toml`` at ``path`` (errors name the file and key)."""
    file = Path(path)
    folder = file.parent.resolve()
    resolved = (folder / file.name).resolve()
    if (
        resolved.parent == folder
        and resolved.is_file()
        and resolved.stat().st_size > _MAX_CONFIG_BYTES
    ):
        raise ConfigError(f"{file.name}: configuration file is too large.")
    return _validate(AwinConfig, _read(file.parent, file.name), file.name)


def _validate_token_text(raw: str, origin: str) -> str:
    """Strip outer ASCII whitespace and refuse blank, oversized, or control-character tokens."""
    try:
        encoded = raw.encode("utf-8")
    except UnicodeEncodeError:
        raise ConfigError(f"{origin}: token must be valid UTF-8.") from None
    if len(encoded) > _MAX_TOKEN_BYTES:
        raise ConfigError(f"{origin}: token is too large.")
    cleaned = raw.strip(" \t\r\n")
    if any(unicodedata.category(ch) == "Cc" for ch in cleaned):
        raise ConfigError(f"{origin} must not contain control characters.")
    if not cleaned.strip():
        raise ConfigError(f"{origin} is empty.")
    return cleaned


def _is_windows() -> bool:
    return os.name == "nt" or sys.platform == "win32"


def _read_token_file(raw_path: str) -> str:
    if _is_windows():
        raise ConfigError(
            f"{AWIN_TOKEN_FILE_ENV} is not supported on Windows because chmod cannot enforce "
            f"mode 0600; set {AWIN_TOKEN_ENV} instead."
        )
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(raw_path, flags)
    except OSError as error:
        if error.errno == errno.ELOOP:
            raise ConfigError(
                f"{AWIN_TOKEN_FILE_ENV} must point to a regular file, not a symlink."
            ) from None
        raise ConfigError(f"{AWIN_TOKEN_FILE_ENV}: could not open token file.") from None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise ConfigError(f"{AWIN_TOKEN_FILE_ENV} must point to a regular file.")
        if stat.S_IMODE(info.st_mode) != _TOKEN_FILE_MODE:
            raise ConfigError(f"{AWIN_TOKEN_FILE_ENV} must have mode 0600 (owner read/write only).")
        with os.fdopen(fd, "rb") as handle:
            fd = -1
            payload = handle.read(_MAX_TOKEN_BYTES + 1)
    finally:
        if fd >= 0:
            os.close(fd)
    if len(payload) > _MAX_TOKEN_BYTES:
        raise ConfigError(f"{AWIN_TOKEN_FILE_ENV}: token file is too large.")
    try:
        text = payload.decode("utf-8")
    except UnicodeDecodeError:
        raise ConfigError(f"{AWIN_TOKEN_FILE_ENV}: token file must be valid UTF-8.") from None
    return _validate_token_text(text, AWIN_TOKEN_FILE_ENV)


def load_awin_token(environ: Mapping[str, str] | None = None) -> str:
    """Load the Awin API token from ``AWIN_API_TOKEN`` or (POSIX) ``AWIN_API_TOKEN_FILE``."""
    env = os.environ if environ is None else environ
    direct = env.get(AWIN_TOKEN_ENV, "")
    file_path = env.get(AWIN_TOKEN_FILE_ENV, "")
    if direct and file_path:
        raise ConfigError(f"set only one of {AWIN_TOKEN_ENV} or {AWIN_TOKEN_FILE_ENV}, not both.")
    if direct:
        return _validate_token_text(direct, AWIN_TOKEN_ENV)
    if file_path:
        cleaned_path = file_path.strip()
        if not cleaned_path:
            raise ConfigError(f"{AWIN_TOKEN_FILE_ENV} is empty.")
        return _read_token_file(cleaned_path)
    if _is_windows():
        raise ConfigError(f"set {AWIN_TOKEN_ENV} to provide the Awin token.")
    raise ConfigError(
        f"set {AWIN_TOKEN_ENV} or {AWIN_TOKEN_FILE_ENV} (mode 0600) to provide the Awin token."
    )
