"""Bounded retries for transient adapter failures (#57).

``RetryPolicy.call(operation)`` runs an async operation and, when it fails with a **transient**
error (a network ``TransportError``, a timeout, a dropped connection), waits and tries again, up to
``attempts`` tries in all. Any other error, and the last transient one, is raised as it is: nothing
is swallowed. Gateway refusals (SSRF, robots.txt, rate limits) are not transient: retrying them
would work around a decision (ADR 0003).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import TypeVar

from uirasu.ports.http_client import TransportError

__all__ = ["TRANSIENT", "RetryPolicy"]

T = TypeVar("T")
TRANSIENT: tuple[type[BaseException], ...] = (TransportError, TimeoutError, ConnectionError)
_log = logging.getLogger("uirasu.retry")


@dataclass(frozen=True)
class RetryPolicy:
    """``attempts`` tries in all, waiting ``delays[i]`` seconds before retry ``i + 1``."""

    attempts: int = 3
    delays: Sequence[float] = (0.5, 2.0)
    transient: tuple[type[BaseException], ...] = TRANSIENT
    sleep: Callable[[float], Awaitable[None]] = field(default=asyncio.sleep, repr=False)

    def __post_init__(self) -> None:
        if isinstance(self.attempts, bool) or not isinstance(self.attempts, int):
            raise ValueError("attempts must be a positive int.")
        if self.attempts < 1:
            raise ValueError("attempts must be a positive int.")
        if any(isinstance(d, bool) or not isinstance(d, int | float) or d < 0 for d in self.delays):
            raise ValueError("delays must be non-negative numbers.")

    def _delay(self, retry: int) -> float:
        if not self.delays:
            return 0.0
        return float(self.delays[min(retry, len(self.delays) - 1)])

    async def call(self, operation: Callable[[], Awaitable[T]], *, what: str) -> T:
        """Run ``operation``, retrying transient failures; ``what`` names it in the logs."""
        for attempt in range(1, self.attempts + 1):
            try:
                return await operation()
            except self.transient as error:
                if attempt == self.attempts:
                    raise
                delay = self._delay(attempt - 1)
                _log.warning(
                    "transient failure, retrying",
                    extra={
                        "operation": what,
                        "attempt": attempt,
                        "retry_in_seconds": delay,
                        "error_type": type(error).__name__,
                    },
                )
                await self.sleep(delay)
        raise AssertionError("unreachable")  # pragma: no cover
