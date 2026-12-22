"""Bounded Phase 2 delivery outside Phase 1 (ADRs 0008, 0020, 0036)."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from uirasu.config.enrichment import EnrichmentConfig
from uirasu.domain.offer import Offer
from uirasu.ports.enricher import AsyncEnricher, ProviderLimitError

if TYPE_CHECKING:
    from uirasu.app.engine import Engine

_log = logging.getLogger("uirasu.enrichment")


@dataclass(slots=True)
class _Job:
    engine: Engine
    source: str
    post_id: str
    offer: Offer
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
                async with asyncio.timeout(self._config.timeout_seconds + 1):
                    await self._queue.join()
        except TimeoutError:
            _log.warning("enrichment shutdown deadline reached")
        finally:
            for task in self._tasks:
                task.cancel()
            await asyncio.gather(*self._tasks, return_exceptions=True)
            self._pending.clear()
            while not self._queue.empty():
                self._queue.get_nowait()
                self._queue.task_done()

    def submit(self, engine: Engine, source: str, post_id: str, offer: Offer) -> None:
        """Coalesce concurrent publications: one edit covers every stored receipt."""
        key = (source, post_id)
        if not self._accepting or key in self._pending:
            return
        job = _Job(engine, source, post_id, offer)
        try:
            self._queue.put_nowait(job)
        except asyncio.QueueFull:
            _log.warning("enrichment queue full, dropping offer")
        else:
            self._pending[key] = job

    async def invalidate(self, source: str, post_id: str) -> None:
        """End wins: discard a late completion or let an edit already underway finish first."""
        job = self._pending.get((source, post_id))
        if job:
            job.ended = True
            async with job.editing:
                pass

    async def _worker(self) -> None:
        while True:
            job = await self._queue.get()
            try:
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
        if job.ended or loop.time() < self._until:
            return
        try:
            async with asyncio.timeout(self._config.timeout_seconds):
                result = await self._enricher.enrich(job.offer)
        except ProviderLimitError as error:
            delay = error.retry_after_seconds
            if delay is None:
                delay = self._config.pause_seconds
            self._until = max(self._until, loop.time() + delay)
            _log.warning("provider rate limit, enrichment paused for %s seconds", delay)
            return
        async with job.editing:
            if result.summary and not job.ended:
                await job.engine.add_details(job.source, job.post_id, (result.summary,))
