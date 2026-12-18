"""PostHog Cloud FeatureFlagPort adapter with local evaluation cache and fail-safe (ADR 0074)."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlencode

import aiohttp

from uirasu.app.log import redact
from uirasu.ports.feature_flags import FAIL_CLOSED_FLAGS

__all__ = ["DEFAULT_POSTHOG_HOST", "HttpTransport", "PostHogFeatureFlags"]

DEFAULT_POSTHOG_HOST = "https://us.i.posthog.com"
_DEFAULT_TIMEOUT_SECONDS = 10.0
_log = logging.getLogger("uirasu.feature_flags.posthog")

HttpTransport = Callable[
    [str, str, Mapping[str, str], Mapping[str, Any] | None],
    Awaitable[tuple[int, dict[str, Any]]],
]


async def _aiohttp_transport(
    method: str,
    url: str,
    headers: Mapping[str, str],
    payload: Mapping[str, Any] | None,
) -> tuple[int, dict[str, Any]]:  # pragma: no cover
    import json

    timeout = aiohttp.ClientTimeout(total=_DEFAULT_TIMEOUT_SECONDS)
    async with (
        aiohttp.ClientSession(timeout=timeout) as session,
        session.request(method, url, headers=headers, json=payload) as response,
    ):
        raw = await response.text()
        if not raw.strip():
            return response.status, {}
        data = json.loads(raw)
        return response.status, data if isinstance(data, dict) else {}


def _validate_https_host(host: str) -> str:
    cleaned = host.strip().rstrip("/")
    if not cleaned.startswith("https://"):
        raise ValueError("PostHog host must use HTTPS (for example https://us.i.posthog.com).")
    return cleaned


@dataclass
class PostHogFeatureFlags:
    """Evaluates PostHog Cloud flags locally in memory with fail-safe defaults.

    ``refresh()`` fetches flag definitions from PostHog's local-evaluation endpoint and updates the
    in-memory cache. ``is_enabled()`` reads the cache with zero network I/O and falls back to the
    caller's ``default`` if a flag has never been fetched or if PostHog is unreachable.
    ``disable()`` issues a PATCH against PostHog's feature flag API when ``project_id`` and
    ``personal_api_key`` are configured.
    """

    project_api_key: str = field(repr=False)
    personal_api_key: str = field(default="", repr=False)
    project_id: str = ""
    host: str = DEFAULT_POSTHOG_HOST
    transport: HttpTransport = _aiohttp_transport
    fail_closed: frozenset[str] = FAIL_CLOSED_FLAGS
    _fresh: bool = field(default=False, init=False, repr=False)
    _states: dict[str, bool] = field(default_factory=dict, init=False, repr=False)
    _flag_ids: dict[str, int] = field(default_factory=dict, init=False, repr=False)

    def __post_init__(self) -> None:
        self.host = _validate_https_host(self.host)
        self.project_api_key = self.project_api_key.strip()
        self.personal_api_key = self.personal_api_key.strip()
        self.project_id = str(self.project_id).strip()

    def is_enabled(self, flag: str, *, default: bool = True) -> bool:
        """Read ``flag`` from the local cache; return ``default`` when unknown.

        A flag in ``fail_closed`` reads False until a refresh succeeds and after any failed one.
        """
        if flag in self.fail_closed and not self._fresh:
            return False
        return self._states.get(flag, default)

    async def refresh(self) -> bool:
        """Fetch latest flag definitions from PostHog Cloud into the local cache.

        Fail-safe: network or HTTP errors keep the previously cached states and return ``False``.
        """
        self._fresh = await self._fetch()
        return self._fresh

    async def _fetch(self) -> bool:
        if not self.project_api_key or not self.personal_api_key:
            _log.warning("posthog refresh skipped: missing api keys")
            return False
        query = urlencode({"token": self.project_api_key, "send_cohorts": "true"})
        url = f"{self.host}/api/feature_flag/local_evaluation/?{query}"
        headers = {"Authorization": f"Bearer {self.personal_api_key}"}
        try:
            status, data = await self.transport("GET", url, headers, None)
        except Exception as error:
            _log.warning(
                "posthog refresh failed, keeping cached flags",
                extra={"error_type": type(error).__name__, "reason": redact(str(error))},
            )
            return False
        if status != 200:
            _log.warning("posthog refresh returned non-200", extra={"status": status})
            return False
        raw_flags = data.get("flags")
        if not isinstance(raw_flags, list):
            _log.warning("posthog refresh returned unexpected payload")
            return False
        self._apply_flags(raw_flags)
        return True

    def _apply_flags(self, raw_flags: list[Any]) -> None:
        states: dict[str, bool] = {}
        ids: dict[str, int] = {}
        for item in raw_flags:
            if not isinstance(item, Mapping):
                continue
            key = item.get("key")
            if not isinstance(key, str) or not key:
                continue
            states[key] = bool(item.get("active", False))
            flag_id = item.get("id")
            if isinstance(flag_id, int) and not isinstance(flag_id, bool):
                ids[key] = flag_id
        self._states = states
        self._flag_ids = ids

    async def disable(self, flag: str, *, reason: str) -> bool:
        """Disable ``flag`` in PostHog Cloud and update the local cache immediately."""
        if not self.personal_api_key or not self.project_id:
            _log.warning(
                "posthog disable skipped: missing personal_api_key or project_id",
                extra={"flag": flag},
            )
            return False
        flag_id = self._flag_ids.get(flag)
        if flag_id is None:
            await self.refresh()
            flag_id = self._flag_ids.get(flag)
        if flag_id is None:
            _log.warning("posthog disable skipped: unknown flag id", extra={"flag": flag})
            return False
        url = f"{self.host}/api/projects/{self.project_id}/feature_flags/{flag_id}/"
        headers = {
            "Authorization": f"Bearer {self.personal_api_key}",
            "Content-Type": "application/json",
        }
        try:
            status, _ = await self.transport("PATCH", url, headers, {"active": False})
        except Exception as error:
            _log.warning(
                "posthog disable request failed",
                extra={
                    "flag": flag,
                    "error_type": type(error).__name__,
                    "reason": redact(str(error)),
                },
            )
            return False
        if status not in (200, 204):
            _log.warning("posthog disable returned error", extra={"flag": flag, "status": status})
            return False
        self._states[flag] = False
        _log.info(
            "posthog feature flag disabled",
            extra={"flag": flag, "reason": redact(reason)},
        )
        return True
