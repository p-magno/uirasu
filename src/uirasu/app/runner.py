"""The resilient runner: Sources in, Engine, logs out (#57).

``run_once(source, engine)`` reads a Source's stream until it ends. A **malformed** payload (raw
Offer data the normalizer refuses) is logged as a structured error and skipped, so one bad post
never stops the others. Transient network failures while publishing are retried by the Engine's
``RetryPolicy``; when retries run out, the failure is logged as an error and the batch goes on
(the post keeps the publications it got, and a replay completes it). Any other exception is
**not** swallowed: it is logged with its traceback and raised, because it means a bug or a broken
adapter.

``run_forever(source, engine)`` keeps a live Source running: when its stream ends or fails with a
transient error, it waits ``restart_delay`` seconds and starts it again; other errors stop it.

``main`` (``python -m uirasu run``) loads the configuration, every Source with a ``plugin`` in
``sources.toml``, the Publishers its Destinations name, and an optional Affiliator, then runs each
Source once (``--once``, as the container's offline sample does) or forever.
"""

from __future__ import annotations

import argparse
import asyncio
import inspect
import logging
from collections.abc import Awaitable, Callable, Coroutine, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from uirasu.adapters.memory_offer_repository import InMemoryOfferRepository
from uirasu.adapters.memory_price_history import InMemoryPriceHistoryRepository
from uirasu.adapters.otel_telemetry import configured
from uirasu.adapters.sqlite_migrations import connect, migrate
from uirasu.adapters.sqlite_repository import (
    SqliteCouponRepository,
    SqliteDeduplicator,
    SqliteOfferRepository,
    SqlitePriceHistoryRepository,
)
from uirasu.app.engine import DEFAULT_DEDUP_WINDOW, Engine, MalformedPostError
from uirasu.app.log import configure
from uirasu.app.ops_watcher import OpsWatcher
from uirasu.app.retry import TRANSIENT
from uirasu.config.enrichment import load_enrichment
from uirasu.config.loader import load_config
from uirasu.plugins import load_affiliator, load_publisher, load_source
from uirasu.ports.publisher import MessageRejectedError
from uirasu.ports.source import Source, UncheckedPost

__all__ = ["RunReport", "main", "run_forever", "run_once"]

_log = logging.getLogger("uirasu.runner")


@dataclass
class RunReport:
    """What one pass over a Source did."""

    handled: int = 0
    malformed: int = 0
    failed: int = 0
    rejected: int = 0


async def _notify_watcher_error(
    watcher: OpsWatcher | None, source: str, post_id: str, error: Exception
) -> None:
    if watcher is None:
        return
    try:
        await watcher.record_component_error(
            "publisher",
            f"{type(error).__name__} on {source}/{post_id}",
        )
    except Exception as watcher_error:  # observability must never crash delivery
        _log.warning(
            "ops watcher error hook failed",
            extra={"error_type": type(watcher_error).__name__},
        )


def _notify_watcher_ok(watcher: OpsWatcher | None, source_id: str) -> None:
    if watcher is None:
        return
    try:
        watcher.record_activity(source_id)
        watcher.record_component_ok("publisher")
    except Exception as watcher_error:  # observability must never crash delivery
        _log.warning(
            "ops watcher ok hook failed",
            extra={"error_type": type(watcher_error).__name__},
        )


async def run_once(
    source: Source,
    engine: Engine,
    *,
    watcher: OpsWatcher | None = None,
) -> RunReport:
    """Handle every event of ``source`` until its stream ends; skip malformed payloads."""
    report = RunReport()
    stream = source.events()
    try:
        async for event in stream:
            try:
                await engine.handle(event)
            except MalformedPostError as error:
                report.malformed += 1
                _log.error(
                    "malformed offer skipped",
                    extra={
                        "source": event.source,
                        "post_id": event.post_id,
                        "reason": str(error),
                    },
                )
                continue
            except MessageRejectedError as error:
                report.rejected += 1
                _log.error(
                    "message rejected by destination",
                    extra={
                        "source": event.source,
                        "post_id": event.post_id,
                        "destination": error.destination_id,
                        "reason": error.reason,
                    },
                )
                continue
            except TRANSIENT as error:
                report.failed += 1  # retries ran out: logged, and the batch goes on
                _log.error(
                    "publishing failed after retries",
                    extra={
                        "source": event.source,
                        "post_id": event.post_id,
                        "error_type": type(error).__name__,
                    },
                )
                await _notify_watcher_error(watcher, event.source, event.post_id, error)
                continue
            except Exception:
                _log.exception(
                    "event failed", extra={"source": event.source, "post_id": event.post_id}
                )
                raise
            report.handled += 1
            if not isinstance(event, UncheckedPost):  # nothing was published (ADR 0116)
                _notify_watcher_ok(watcher, source.id)
    finally:
        close = getattr(stream, "aclose", None)
        if close is not None:
            await close()
    _log.info(
        "source pass finished",
        extra={
            "source": source.id,
            "handled": report.handled,
            "malformed": report.malformed,
            "failed": report.failed,
            "rejected": report.rejected,
        },
    )
    return report


async def run_forever(
    source: Source,
    engine: Engine,
    *,
    restart_delay: float = 30.0,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    passes: int | None = None,
) -> None:
    """Keep ``source`` running, restarting it after its stream ends or fails transiently.

    ``passes`` bounds the number of passes (tests); ``None`` runs until cancelled.
    """
    if isinstance(restart_delay, bool) or not restart_delay > 0:
        raise ValueError("restart_delay must be a positive number of seconds.")
    done = 0
    while passes is None or done < passes:
        try:
            await run_once(source, engine)
        except TRANSIENT as error:
            _log.warning(
                "source failed transiently, restarting",
                extra={"source": source.id, "error_type": type(error).__name__},
            )
        done += 1
        if passes is None or done < passes:
            await sleep(restart_delay)


async def run_all_sources(passes: Iterable[Coroutine[Any, Any, object]]) -> None:
    """Run every Source together. When one fails, the others are cancelled and waited for, so that
    nothing is still being published when the Publishers are closed."""
    tasks = [asyncio.create_task(one) for one in passes]
    try:
        await asyncio.gather(*tasks)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


COUPON_CLOCK_SECONDS = 600.0  # every 10 minutes (ADR 0071)


async def expire_coupons_forever(
    engine: Engine,
    *,
    interval: float = COUPON_CLOCK_SECONDS,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    passes: int | None = None,
) -> None:
    """The clock task: end the Coupons whose validity passed, every ``interval`` seconds.

    A failed tick (an edit that could not be sent) is logged and the clock goes on; the task stops
    when it is cancelled with the Sources. ``passes`` bounds the ticks (tests).
    """
    done = 0
    while passes is None or done < passes:
        try:
            ended = await engine.expire_coupons(engine.clock())
            if ended:
                _log.info("coupons expired", extra={"ended": ended})
        except Exception as error:  # one failed tick must not stop the clock
            _log.warning("coupon clock failed", extra={"error_type": type(error).__name__})
        done += 1
        if passes is None or done < passes:
            await sleep(interval)


async def close_publishers(publishers: Iterable[object]) -> None:
    """Call the optional ``close()`` of every Publisher, such as one that keeps an HTTP session.

    One that fails is logged by its type only and hides neither the others nor the end of the run.
    """
    for publisher in publishers:
        close = getattr(publisher, "close", None)
        if close is None:
            continue
        try:
            result = close()
            if inspect.isawaitable(result):
                await result
        except Exception as error:
            _log.warning(
                "publisher did not close",
                extra={
                    "publisher": type(publisher).__name__,
                    "error_type": type(error).__name__,
                },
            )


def build_engine(
    config_dir: Path, affiliator: str | None, database: Path | None = None
) -> tuple[Engine, list[Source]]:
    """The Engine and the Sources described by ``config_dir`` and the installed plugins.

    With ``database``, posts, publications, deduplication, and the price history live in that
    SQLite file (migrated on open) and survive restarts; otherwise they live in memory.
    """
    config = load_config(config_dir)
    publishers = {
        name: load_publisher(name) for name in sorted({d.publisher for d in config.destinations})
    }
    chosen = None if affiliator is None else load_affiliator(affiliator)
    if database is None:
        engine = Engine(
            config,
            publishers,
            InMemoryOfferRepository(),
            affiliator=chosen,
            price_history=InMemoryPriceHistoryRepository(),
        )
    else:
        connection = connect(str(database))
        migrate(connection)
        engine = Engine(
            config,
            publishers,
            SqliteOfferRepository(connection),
            affiliator=chosen,
            price_history=SqlitePriceHistoryRepository(connection),
            dedup=SqliteDeduplicator(connection, window=DEFAULT_DEDUP_WINDOW),
            coupons=SqliteCouponRepository(connection),
        )
    sources = [load_source(s.plugin, s.id) for s in config.sources if s.plugin is not None]
    return engine, sources


def _positive_seconds(text: str) -> float:
    value = float(text)
    if not value > 0:
        raise argparse.ArgumentTypeError("must be a positive number of seconds")
    return value


def main(argv: Sequence[str] | None = None) -> int:
    """``python -m uirasu run``."""
    parser = argparse.ArgumentParser(prog="python -m uirasu run")
    parser.add_argument("--config", type=Path, required=True, help="configuration folder")
    parser.add_argument("--affiliator", help="Affiliator plugin for third-party Destinations")
    parser.add_argument("--once", action="store_true", help="read each Source until it ends")
    parser.add_argument("--database", type=Path, help="SQLite file that keeps state across runs")
    parser.add_argument("--restart-delay", type=_positive_seconds, default=30.0)
    args = parser.parse_args(argv)
    configure()
    engine, sources = build_engine(args.config, args.affiliator, args.database)
    if not sources:
        parser.error("no Source in sources.toml names a plugin")

    async def consume() -> None:
        if args.once:
            await run_all_sources(run_once(s, engine) for s in sources)
        else:
            clock = asyncio.create_task(expire_coupons_forever(engine))
            try:
                await run_all_sources(
                    run_forever(s, engine, restart_delay=args.restart_delay) for s in sources
                )
            finally:
                clock.cancel()
                await asyncio.gather(clock, return_exceptions=True)

    async def run_all() -> None:
        settings = load_enrichment(args.config)
        if not settings.enabled:
            await consume()
            return
        from contextlib import closing
        from decimal import Decimal

        from uirasu.adapters.sqlite_enrichment import SqliteEnrichment
        from uirasu.app.model_router import ModelRouter
        from uirasu.enrichment.dispatcher import Dispatcher
        from uirasu.enrichment.openai_compatible import OpenAICompatible
        from uirasu.gateway.client import EgressHttpGateway
        from uirasu.gateway.ssrf import RedirectPolicy

        try:
            settings.validate_budget()
        except ValueError as error:
            parser.error(str(error))
        if Decimal(settings.budget.daily_usd) and (
            not args.database or str(args.database) == ":memory:"
        ):
            parser.error("A daily enrichment budget requires --database for persistent spend")
        classifier = None
        if settings.routing.local_path:
            try:
                from uirasu.ml.model import TrainedNicheClassifier

                classifier = TrainedNicheClassifier(args.config / settings.routing.local_path)
            except (ImportError, OSError, ValueError):
                pass  # ModelRouter logs the fallback once.
        product = "Uirasu"
        async with EgressHttpGateway(
            user_agent=product,
            product_token=product,
            max_retries=0,
            loopback_base_url=settings.base_url,
            api_base_url=settings.base_url,  # the only gateway with this exemption (ADR 0103)
            redirect_policy=RedirectPolicy(max_hops=0),
        ) as gateway:
            niches = tuple(n.id for n in engine.config.niches)
            adapter = OpenAICompatible(gateway, settings, niches)
            strong = None
            if settings.routing.strong:
                strong = OpenAICompatible(
                    gateway, settings.model_copy(update={"model": settings.routing.strong}), niches
                )
            with closing(connect(args.database or ":memory:")) as db:
                migrate(db)
                store = SqliteEnrichment(db)
                router = ModelRouter(
                    settings, niches, adapter, store, store, strong=strong, classifier=classifier
                )
                async with Dispatcher(router, settings) as dispatcher:
                    engine.dispatcher = dispatcher
                    await consume()

    async def run_and_close() -> None:
        try:
            await run_all()
        finally:
            await close_publishers(engine.publishers.values())

    with configured() as telemetry:
        engine.telemetry = telemetry
        asyncio.run(run_and_close())
    return 0
