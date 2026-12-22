"""Bounded Phase 2 delivery outside Phase 1 (ADRs 0008, 0020, 0036)."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from uirasu.app.telemetry import OfferTrace, annotate, offer_ref, trace
from uirasu.config.enrichment import EnrichmentConfig
from uirasu.domain.offer import Offer
from uirasu.ports.enricher import AsyncEnricher, Enrichment, ProviderLimitError

if TYPE_CHECKING:
    from uirasu.app.engine import Engine

_log = logging.getLogger("uirasu.enrichment")
MAX_ENDED = 4096  # only posts still in their first round of publications need it


@dataclass(slots=True)
class _Job:
    engine: Engine
    source: str
    post_id: str
    offer: Offer
    parent: OfferTrace | None
    editing: asyncio.Lock = field(default_factory=asyncio.Lock)
    ended: bool = False


class Dispatcher:
    """One queue per Engine. Drop work during cooldown, never retry a limited request."""

    def __init__(self, enricher: AsyncEnricher, config: EnrichmentConfig) -> None:
        self._enricher = enricher
        self._config = config
        self._queue: asyncio.Queue[_Job] = asyncio.Queue(config.queue_size)
        self._pending: dict[tuple[str, str], _Job] = {}
        self._tasks: list[asyncio.Task[None]] = []
        self._calls: set[asyncio.Task[Enrichment]] = set()
        self._ended: dict[tuple[str, str], None] = {}  # insertion order, oldest first
        self._drain_seconds = config.timeout_seconds + 1
        self._until = 0.0
        self._accepting = False

    async def __aenter__(self) -> Dispatcher:
        self._tasks = [asyncio.create_task(self._worker()) for _ in range(self._config.concurrency)]
        self._accepting = True
        return self

    async def __aexit__(self, exc_type: object, *_: object) -> None:
        self._accepting = False
        try:
            if exc_type is None:
                async with asyncio.timeout(self._drain_seconds):
                    await self._queue.join()
        except TimeoutError:
            _log.warning("enrichment shutdown deadline reached")
        finally:
            queued = self._queue.qsize()
            running = len(self._pending) - queued
            if self._pending:
                _log.warning(
                    "enrichment stopped: %d queued offers dropped, %d in progress cancelled",
                    queued,
                    running,
                )
            for task in self._tasks:
                task.cancel()
            await asyncio.gather(*self._tasks, return_exceptions=True)
            self._pending.clear()
            while not self._queue.empty():
                self._queue.get_nowait()
                self._queue.task_done()

    def submit(self, engine: Engine, source: str, post_id: str, offer: Offer) -> None:
        """Coalesce concurrent publications: one edit covers every stored receipt.

        An ended post is refused: its enrichment would show it as active again.
        """
        key = (source, post_id)
        if not self._accepting or key in self._pending or key in self._ended:
            return
        job = _Job(engine, source, post_id, offer, offer_ref())
        try:
            self._queue.put_nowait(job)
        except asyncio.QueueFull:
            _log.warning("enrichment queue full, dropping offer")
        else:
            self._pending[key] = job

    async def invalidate(self, source: str, post_id: str) -> None:
        """End wins: discard a late completion or let an edit already underway finish first."""
        key = (source, post_id)
        self._ended.pop(key, None)  # ended again: the newest
        self._ended[key] = None
        if len(self._ended) > MAX_ENDED:
            del self._ended[next(iter(self._ended))]
        job = self._pending.get(key)
        if job:
            job.ended = True
            async with job.editing:
                pass

    async def _worker(self) -> None:
        while True:
            job = await self._queue.get()
            try:
                with trace("enrich", parent=job.parent):
                    await self._process(job)
            except TimeoutError:
                _log.warning("enrichment timed out")
            except Exception:
                _log.warning("enrichment or publication edit failed")
            finally:
                self._pending.pop((job.source, job.post_id), None)
                self._queue.task_done()

    async def _process(self, job: _Job) -> None:
        loop = asyncio.get_running_loop()
        if job.ended:
            return
        if loop.time() < self._until:
            annotate(paused=True)
            return
        # A task of its own, so that another worker's rate limit can cancel the call alone.
        call = asyncio.ensure_future(self._enricher.enrich(job.offer))
        self._calls.add(call)
        try:
            async with asyncio.timeout(self._config.timeout_seconds):
                # gather returns the call's own cancellation, but raises the worker's (shutdown).
                [result] = await asyncio.gather(call, return_exceptions=True)
        finally:
            self._calls.discard(call)
        if isinstance(result, ProviderLimitError):
            annotate(paused=True)
            self._pause(result.retry_after_seconds)
            return
        if isinstance(result, asyncio.CancelledError):
            annotate(paused=True)  # dropped by another worker's rate limit
            return
        if isinstance(result, BaseException):
            raise result
        async with job.editing:
            if result.summary and not job.ended:
                await job.engine.add_details(job.source, job.post_id, (result.summary,))

    def _pause(self, retry_after: float | None) -> None:
        """Stop every call to the provider, even one still waiting its turn in the gateway."""
        delay = retry_after or self._config.pause_seconds  # zero or a past date is no pause
        self._until = max(self._until, asyncio.get_running_loop().time() + delay)
        dropped = sum(call.cancel() for call in self._calls)
        _log.warning(
            "provider rate limit, enrichment paused for %s seconds, %d calls in progress dropped",
            delay,
            dropped,
        )
