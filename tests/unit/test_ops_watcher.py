"""Unit and integration tests for OpsWatcher (3A + 3C shadow mode, ADR 0074, #200)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from uirasu.adapters.memory_feature_flags import InMemoryFeatureFlags
from uirasu.adapters.memory_offer_repository import InMemoryOfferRepository
from uirasu.adapters.memory_ops_alerts import InMemoryOpsAlerts
from uirasu.app.engine import Engine
from uirasu.app.ops_watcher import (
    OpsWatcher,
    ShadowActionStore,
    ShadowVerdict,
)
from uirasu.app.retry import RetryPolicy
from uirasu.app.runner import run_once
from uirasu.config.loader import load_config
from uirasu.demo import DEFAULT_CONFIG
from uirasu.domain.great_deal import SourceComment
from uirasu.domain.offer import RawOffer
from uirasu.domain.routing import Destination
from uirasu.ports.feature_flags import FLAG_COUPONS, FLAG_PHOTO_PREVIEW
from uirasu.ports.ops_alerts import AlertSeverity
from uirasu.ports.publisher import AlertMessage
from uirasu.ports.source import NewComments, SourceEvent, SourcePost, UncheckedPost

pytestmark = pytest.mark.unit

# 15:00 UTC = 12:00 America/Sao_Paulo (inside default 08:00..23:00 active window)
DAYTIME = datetime(2026, 12, 16, 15, 0, tzinfo=UTC)
# 05:00 UTC = 02:00 America/Sao_Paulo (outside active window — night silence is normal)
NIGHTTIME = datetime(2026, 12, 16, 5, 0, tzinfo=UTC)


def test_shadow_store_records_persists_and_measures_false_positive_rate(tmp_path: Path) -> None:
    log_file = tmp_path / "shadow" / "actions.jsonl"
    store = ShadowActionStore(path=log_file)
    assert store.metrics().false_positive_rate is None

    a1 = store.record(
        recorded_at=DAYTIME,
        action_kind="restart_service",
        target="collector",
        reason="token=secret123 crashed",
    )
    a2 = store.record(
        recorded_at=DAYTIME + timedelta(minutes=5),
        action_kind="pause_publisher",
        target="telegram",
        reason="transient burst",
    )
    assert "secret123" not in a1.reason
    assert a1.id == "s3c-0001"
    assert a2.id == "s3c-0002"

    store.mark_verdict(a1.id, ShadowVerdict.TRUE_POSITIVE)
    store.mark_verdict(a2.id, ShadowVerdict.FALSE_POSITIVE)

    reloaded = ShadowActionStore(path=log_file)
    metrics = reloaded.metrics()
    assert metrics.total == 2
    assert metrics.reviewed == 2
    assert metrics.pending == 0
    assert metrics.true_positives == 1
    assert metrics.false_positives == 1
    assert metrics.false_positive_rate == pytest.approx(0.5)

    with pytest.raises(KeyError, match="s3c-9999"):
        reloaded.mark_verdict("s3c-9999", ShadowVerdict.FALSE_POSITIVE)


def test_ops_watcher_config_validation() -> None:
    flags = InMemoryFeatureFlags()
    alerts = InMemoryOpsAlerts()
    with pytest.raises(ValueError, match="error_threshold"):
        OpsWatcher(flags=flags, alerts=alerts, error_threshold=0)
    with pytest.raises(ValueError, match="silence_threshold"):
        OpsWatcher(flags=flags, alerts=alerts, silence_threshold=timedelta(0))
    with pytest.raises(ValueError, match="active hours"):
        OpsWatcher(flags=flags, alerts=alerts, active_start_hour=22, active_end_hour=8)


def test_ops_watcher_detects_daytime_silence_with_cooldown_and_skips_night() -> None:
    flags = InMemoryFeatureFlags()
    alerts = InMemoryOpsAlerts()
    watcher = OpsWatcher(
        flags=flags,
        alerts=alerts,
        silence_threshold=timedelta(minutes=30),
        alert_cooldown=timedelta(minutes=60),
    )

    # No activity recorded yet -> nothing to alert.
    assert asyncio.run(watcher.check_silence(now=DAYTIME)) is False

    # Nighttime silence -> ignored.
    watcher.record_activity("telegram", now=NIGHTTIME - timedelta(minutes=45))
    assert asyncio.run(watcher.check_silence(now=NIGHTTIME)) is False
    assert alerts.alerts == []

    # Daytime silence >= 30 min -> alert once, then cooldown.
    watcher.record_activity("telegram", now=DAYTIME)
    assert asyncio.run(watcher.check_silence(now=DAYTIME + timedelta(minutes=20))) is False
    assert asyncio.run(watcher.check_silence(now=DAYTIME + timedelta(minutes=35))) is True
    assert len(alerts.alerts) == 1
    assert "Silêncio anormal" in alerts.alerts[0].title
    assert alerts.alerts[0].shadow_3c is False

    # Within cooldown -> no duplicate alert.
    assert asyncio.run(watcher.check_silence(now=DAYTIME + timedelta(minutes=50))) is False
    # After cooldown -> alerts again.
    assert asyncio.run(watcher.check_silence(now=DAYTIME + timedelta(minutes=100))) is True
    assert len(alerts.alerts) == 2


def test_ops_watcher_3a_disables_safe_flag_and_respects_cooldown() -> None:
    flags = InMemoryFeatureFlags(flags={FLAG_PHOTO_PREVIEW: True})
    alerts = InMemoryOpsAlerts()
    watcher = OpsWatcher(flags=flags, alerts=alerts, error_threshold=3)

    assert (
        asyncio.run(
            watcher.record_component_error(
                "photo_preview", "http 403", flag=FLAG_PHOTO_PREVIEW, now=DAYTIME
            )
        )
        == "counted"
    )
    # A success resets the consecutive failure counter.
    watcher.record_component_ok("photo_preview")
    assert (
        asyncio.run(
            watcher.record_component_error(
                "photo_preview", "err 1", flag=FLAG_PHOTO_PREVIEW, now=DAYTIME
            )
        )
        == "counted"
    )
    assert (
        asyncio.run(
            watcher.record_component_error(
                "photo_preview", "err 2", flag=FLAG_PHOTO_PREVIEW, now=DAYTIME
            )
        )
        == "counted"
    )
    outcome = asyncio.run(
        watcher.record_component_error(
            "photo_preview", "err 3", flag=FLAG_PHOTO_PREVIEW, now=DAYTIME
        )
    )
    assert outcome == "mitigated_3a"
    assert flags.is_enabled(FLAG_PHOTO_PREVIEW) is False
    assert len(alerts.alerts) == 1
    assert alerts.alerts[0].shadow_3c is False
    assert alerts.alerts[0].severity is AlertSeverity.WARNING
    assert "desligada automaticamente" in alerts.alerts[0].body

    # Another error inside cooldown does not spam.
    soon = DAYTIME + timedelta(minutes=5)
    assert (
        asyncio.run(
            watcher.record_component_error(
                "photo_preview", "err 4", flag=FLAG_PHOTO_PREVIEW, now=soon
            )
        )
        == "cooldown"
    )


def test_ops_watcher_3a_reports_critical_when_flag_disable_fails() -> None:
    flags = InMemoryFeatureFlags(flags={FLAG_COUPONS: True}, fail_disable=True)
    alerts = InMemoryOpsAlerts()
    watcher = OpsWatcher(flags=flags, alerts=alerts, error_threshold=1)

    outcome = asyncio.run(
        watcher.record_component_error("coupons", "broken", flag=FLAG_COUPONS, now=DAYTIME)
    )
    assert outcome == "mitigation_failed_3a"
    assert alerts.alerts[0].severity is AlertSeverity.CRITICAL


def test_ops_watcher_3c_shadow_never_executes_unsafe_mitigation() -> None:
    flags = InMemoryFeatureFlags(flags={"publish_all_channels": True})
    alerts = InMemoryOpsAlerts()
    watcher = OpsWatcher(flags=flags, alerts=alerts, error_threshold=2)

    assert (
        asyncio.run(
            watcher.record_component_error(
                "publisher", "502", flag="publish_all_channels", now=DAYTIME
            )
        )
        == "counted"
    )
    outcome = asyncio.run(
        watcher.record_component_error("publisher", "502", flag="publish_all_channels", now=DAYTIME)
    )
    assert outcome == "shadow_3c"
    # Unsafe flag must stay untouched!
    assert flags.is_enabled("publish_all_channels") is True
    assert len(watcher.shadow_store.actions) == 1
    assert watcher.shadow_store.actions[0].action_kind == "disable_unsafe_flag"
    assert alerts.alerts[0].shadow_3c is True

    # Direct severe proposal also stays strictly in shadow mode.
    shadow = asyncio.run(
        watcher.propose_severe_action(
            "restart_service", "collector", "deadlock suspected", now=DAYTIME
        )
    )
    assert shadow.id == "s3c-0002"
    assert len(watcher.shadow_store.actions) == 2
    assert alerts.alerts[1].shadow_3c is True


class _AlwaysTimeoutPublisher:
    id = "terminal"

    async def publish(self, destination: Destination, message: AlertMessage) -> str:
        raise TimeoutError("telegram unreachable")

    async def edit(self, destination: Destination, message_id: str, message: AlertMessage) -> None:
        raise TimeoutError("telegram unreachable")


class _ScriptedSource:
    id = "example"

    def __init__(self, *events: SourceEvent) -> None:
        self._events = events

    async def events(self) -> AsyncIterator[SourceEvent]:
        for event in self._events:
            yield event


def test_runner_feeds_ops_watcher_on_transient_failures_and_success() -> None:
    import io

    from uirasu.adapters.terminal_publisher import TerminalPublisher

    async def no_sleep(_: float) -> None:
        return None

    config = load_config(DEFAULT_CONFIG)
    flags = InMemoryFeatureFlags()
    alerts = InMemoryOpsAlerts()
    watcher = OpsWatcher(flags=flags, alerts=alerts, error_threshold=2, clock=lambda: DAYTIME)

    def make_post(pid: str) -> SourcePost:
        return SourcePost(
            "example",
            pid,
            DAYTIME,
            RawOffer(
                title=f"SSD NVMe 1TB {pid}",
                price="299,90",
                source="example",
                observed_at=DAYTIME,
                url=f"https://www.kabum.com.br/produto/99{pid}/ssd",
                store="kabum",
            ),
        )

    failing_engine = Engine(
        config=config,
        publishers={"terminal": _AlwaysTimeoutPublisher()},
        offers=InMemoryOfferRepository(),
        retry=RetryPolicy(attempts=1, sleep=no_sleep),
        clock=lambda: DAYTIME,
    )
    report = asyncio.run(
        run_once(_ScriptedSource(make_post("1"), make_post("2")), failing_engine, watcher=watcher)
    )
    assert report.failed == 2
    # Publisher failure has no safe flag -> recorded in 3C shadow mode, never paused automatically.
    assert len(watcher.shadow_store.actions) == 1
    assert watcher.shadow_store.actions[0].action_kind == "pause_component"
    assert alerts.alerts[0].shadow_3c is True

    # A succeeding pass records activity and resets the publisher failure counter.
    ok_engine = Engine(
        config=config,
        publishers={"terminal": TerminalPublisher(stream=io.StringIO())},
        offers=InMemoryOfferRepository(),
        clock=lambda: DAYTIME,
    )
    ok_report = asyncio.run(run_once(_ScriptedSource(make_post("3")), ok_engine, watcher=watcher))
    assert ok_report.handled == 1
    assert asyncio.run(watcher.check_silence(now=DAYTIME + timedelta(minutes=35))) is True


def test_an_unchecked_post_is_no_sign_that_the_publisher_works() -> None:
    """Nothing was published, so it neither ends a silence nor forgives failures (ADR 0116)."""

    class Watcher:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def record_activity(self, source: str) -> None:
            self.calls.append(f"activity {source}")

        def record_component_ok(self, component: str) -> None:
            self.calls.append(f"ok {component}")

    raw = RawOffer("SSD Acme Nimbus 1TB", "299,90", "example", DAYTIME)
    unchecked = UncheckedPost("example", "42", DAYTIME, raw, "https://t.me/canal_exemplo/42")
    engine = Engine(
        config=load_config(DEFAULT_CONFIG),
        publishers={"terminal": _AlwaysTimeoutPublisher()},
        offers=InMemoryOfferRepository(),
        clock=lambda: DAYTIME,
    )
    watcher = Watcher()
    source = _ScriptedSource(unchecked, unchecked)
    report = asyncio.run(run_once(source, engine, watcher=watcher))  # type: ignore[arg-type]
    assert report.handled == 2
    assert watcher.calls == []
    comments = NewComments("example", "42", DAYTIME, (SourceComment(DAYTIME, "comprei"),))
    asyncio.run(run_once(_ScriptedSource(comments), engine, watcher=watcher))  # type: ignore[arg-type]
    assert watcher.calls == ["activity example", "ok publisher"]


def test_shadow_store_handles_corrupted_lines_and_persist_oserror(tmp_path: Path) -> None:
    log_file = tmp_path / "shadow.jsonl"
    log_file.write_text(
        "\n"
        '{"id":"s3c-0001","recorded_at":"2026-12-16T15:00:00+00:00",'
        '"action_kind":"restart","target":"bot","reason":"ok","verdict":"pending"}\n'
        "not-valid-json\n",
        encoding="utf-8",
    )
    store = ShadowActionStore(path=log_file)
    assert len(store.actions) == 1
    assert store.actions[0].id == "s3c-0001"

    # Pointing path at an existing directory triggers OSError on atomic replace -> fail-open.
    blocker = tmp_path / "subdir_blocker"
    blocker.mkdir()
    dir_store = ShadowActionStore(path=None)
    dir_store.path = blocker
    action = dir_store.record(
        recorded_at=DAYTIME, action_kind="pause", target="pub", reason="disk error"
    )
    assert action.id == "s3c-0001"


def test_ops_watcher_and_runner_survive_broken_ports_and_watcher() -> None:
    import io

    from uirasu.adapters.terminal_publisher import TerminalPublisher

    class _ExplodingFlags:
        def is_enabled(self, flag: str, *, default: bool = True) -> bool:
            return default

        async def disable(self, flag: str, *, reason: str) -> bool:
            raise RuntimeError("flag provider blew up")

    class _ExplodingAlerts:
        async def send(self, alert: object) -> bool:
            raise RuntimeError("alert sink blew up")

    watcher = OpsWatcher(
        flags=_ExplodingFlags(),
        alerts=_ExplodingAlerts(),  # type: ignore[arg-type]
        error_threshold=1,
        clock=lambda: DAYTIME,
    )
    outcome = asyncio.run(
        watcher.record_component_error("coupons", "err", flag=FLAG_COUPONS, now=DAYTIME)
    )
    assert outcome == "mitigation_failed_3a"

    class _ExplodingWatcher:
        def record_activity(self, source: str, *, now: datetime | None = None) -> None:
            raise RuntimeError("ok hook failed")

        def record_component_ok(self, component: str) -> None:
            raise RuntimeError("ok hook failed")

        async def record_component_error(
            self,
            component: str,
            reason: str,
            *,
            flag: str | None = None,
            now: datetime | None = None,
        ) -> str:
            raise RuntimeError("error hook failed")

    async def no_sleep(_: float) -> None:
        return None

    config = load_config(DEFAULT_CONFIG)
    post = SourcePost(
        "example",
        "10",
        DAYTIME,
        RawOffer(
            title="SSD NVMe 1TB 10",
            price="299,90",
            source="example",
            observed_at=DAYTIME,
            url="https://www.kabum.com.br/produto/9910/ssd",
            store="kabum",
        ),
    )
    failing_engine = Engine(
        config=config,
        publishers={"terminal": _AlwaysTimeoutPublisher()},
        offers=InMemoryOfferRepository(),
        retry=RetryPolicy(attempts=1, sleep=no_sleep),
        clock=lambda: DAYTIME,
    )
    rep_fail = asyncio.run(
        run_once(_ScriptedSource(post), failing_engine, watcher=_ExplodingWatcher())  # type: ignore[arg-type]
    )
    assert rep_fail.failed == 1

    ok_engine = Engine(
        config=config,
        publishers={"terminal": TerminalPublisher(stream=io.StringIO())},
        offers=InMemoryOfferRepository(),
        clock=lambda: DAYTIME,
    )
    rep_ok = asyncio.run(
        run_once(_ScriptedSource(post), ok_engine, watcher=_ExplodingWatcher())  # type: ignore[arg-type]
    )
    assert rep_ok.handled == 1
