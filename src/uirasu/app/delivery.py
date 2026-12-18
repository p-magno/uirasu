"""One event-loop scheduler per bot (ADR 0082). Only eligible sends compete for slots."""

import asyncio
import math
import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import replace
from typing import TypeVar
from weakref import WeakValueDictionary

from uirasu.app.retry import RetryPolicy
from uirasu.domain.routing import Destination

T = TypeVar("T")


class RetryAfterError(Exception):
    """A publisher refused this attempt and specified when to resume."""

    def __init__(self, seconds: float, *, bot_wide: bool = False):
        if not math.isfinite(seconds) or seconds < 0:
            raise ValueError("Invalid retry interval")
        self.seconds = seconds
        self.bot_wide = bot_wide
        super().__init__("Delivery rate limited")


class DeliveryQueues:
    """Alternate ready lanes, preserving FIFO among eligible recipients.

    The caller supplies both minimum intervals in seconds. A slow transport holds
    only its target lock. Recipients in cooldown wait outside the ready lanes.
    """

    def __init__(
        self,
        bot_interval: float,
        target_interval: float,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ):
        if any(not math.isfinite(x) or x <= 0 for x in (bot_interval, target_interval)):
            raise ValueError("Expected positive finite delivery intervals")
        self.bot_interval = bot_interval
        self.target_interval = target_interval
        self.clock = clock
        self.sleep = sleep
        self._next = 0.0
        self._due: dict[str, float] = {}
        self._locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()
        self._lanes: tuple[deque[asyncio.Event], ...] = (deque(), deque())
        self._personal = False
        self._gate = asyncio.Lock()
        self._sends = 0

    async def _slot(self, target: str, personal: bool) -> None:
        while (delay := self._due.get(target, 0) - self.clock()) > 0:
            await self.sleep(delay)
        lane = self._lanes[personal]
        ticket = asyncio.Event()
        lane.append(ticket)
        if len(lane) == 1:
            ticket.set()
        try:
            while True:
                await ticket.wait()
                async with self._gate:
                    while (delay := self._next - self.clock()) > 0:
                        await self.sleep(delay)
                    if self._personal != personal and self._lanes[self._personal]:
                        ticket.clear()
                        continue
                    now = self.clock()
                    self._personal = not personal
                    self._next = now + self.bot_interval
                    self._due[target] = now + self.target_interval
                    self._sends += 1
                    if self._sends % 512 == 0:
                        self._due = {k: v for k, v in self._due.items() if v > now}
                    return
        finally:
            lane.remove(ticket)
            for queue in self._lanes:
                if queue:
                    queue[0].set()

    async def call(
        self, destination: Destination, operation: Callable[[], Awaitable[T]], retry: RetryPolicy
    ) -> T:
        target = destination.target.strip()
        lock = self._locks.setdefault(target, asyncio.Lock())
        policy = replace(retry, transient=(*retry.transient, RetryAfterError))

        async def attempt() -> T:
            async with lock:
                await self._slot(target, destination.is_personal)
                try:
                    return await operation()
                except RetryAfterError as error:
                    due = self.clock() + error.seconds
                    if error.bot_wide:
                        self._next = max(self._next, due)
                    else:
                        self._due[target] = max(self._due.get(target, 0), due)
                    raise

        return await policy.call(attempt, what="queued delivery")
