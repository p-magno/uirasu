"""Unit tests for FeatureFlagPort, InMemoryFeatureFlags, PostHogFeatureFlags, and Engine hook."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

import pytest

from uirasu.adapters.memory_feature_flags import InMemoryFeatureFlags
from uirasu.adapters.memory_offer_repository import InMemoryOfferRepository
from uirasu.adapters.posthog_feature_flags import PostHogFeatureFlags
from uirasu.adapters.terminal_publisher import TerminalPublisher
from uirasu.app.engine import Engine
from uirasu.app.log import REDACTED, redact
from uirasu.config.loader import load_config
from uirasu.demo import DEFAULT_CONFIG
from uirasu.ports.feature_flags import (
    FAIL_CLOSED_FLAGS,
    FLAG_COUPONS,
    FLAG_LLM_ENRICHMENT,
    FLAG_PHOTO_PREVIEW,
    FLAG_UNCHECKED_ALERTS,
    FLAG_WATCH_CHAT,
    SAFE_MITIGATION_FLAGS,
    FeatureFlagPort,
)
from uirasu.ports.source import PostText

pytestmark = pytest.mark.unit

T0 = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)


def test_in_memory_feature_flags_contract() -> None:
    flags = InMemoryFeatureFlags(flags={FLAG_COUPONS: True})
    assert isinstance(flags, FeatureFlagPort)
    assert flags.is_enabled(FLAG_COUPONS) is True
    assert flags.is_enabled("unknown_flag", default=False) is False
    assert flags.is_enabled("unknown_flag", default=True) is True

    applied = asyncio.run(flags.disable(FLAG_COUPONS, reason="repeated coupon error"))
    assert applied is True
    assert flags.is_enabled(FLAG_COUPONS) is False
    assert len(flags.disabled_history) == 1
    assert flags.disabled_history[0].flag == FLAG_COUPONS


def test_in_memory_feature_flags_fail_disable() -> None:
    flags = InMemoryFeatureFlags(flags={FLAG_PHOTO_PREVIEW: True}, fail_disable=True)
    applied = asyncio.run(flags.disable(FLAG_PHOTO_PREVIEW, reason="test"))
    assert applied is False
    assert flags.is_enabled(FLAG_PHOTO_PREVIEW) is True
    assert flags.disabled_history == []


def test_safe_mitigation_flags_contains_non_destructive_toggles() -> None:
    assert {FLAG_COUPONS, FLAG_PHOTO_PREVIEW, FLAG_LLM_ENRICHMENT} == SAFE_MITIGATION_FLAGS


def test_redact_masks_posthog_keys() -> None:
    text = "phc_AbCdEf1234567890XYZ and phx_ZzYyXx9876543210ABC"
    cleaned = redact(text)
    assert "phc_" not in cleaned
    assert "phx_" not in cleaned
    assert cleaned.count(REDACTED) == 2


def test_posthog_rejects_non_https_host() -> None:
    with pytest.raises(ValueError, match="HTTPS"):
        PostHogFeatureFlags(project_api_key="phc_1234567890123456", host="http://example.com")


def test_posthog_repr_hides_api_keys() -> None:
    adapter = PostHogFeatureFlags(
        project_api_key="phc_VerySecretProjectKey1234",
        personal_api_key="phx_VerySecretPersonalKey5678",
        project_id="42",
    )
    rendered = repr(adapter)
    assert "phc_" not in rendered
    assert "phx_" not in rendered
    assert "project_id='42'" in rendered


def test_posthog_refresh_and_local_evaluation() -> None:
    calls: list[tuple[str, str, Mapping[str, str], Mapping[str, Any] | None]] = []

    async def fake_transport(
        method: str,
        url: str,
        headers: Mapping[str, str],
        payload: Mapping[str, Any] | None,
    ) -> tuple[int, dict[str, Any]]:
        calls.append((method, url, headers, payload))
        return (
            200,
            {
                "flags": [
                    {"id": 10, "key": FLAG_COUPONS, "active": True},
                    {"id": 11, "key": FLAG_PHOTO_PREVIEW, "active": False},
                    {"id": True, "key": "weird_id", "active": True},
                    {"id": 12, "key": "", "active": True},
                    "ignored-non-dict",
                ]
            },
        )

    adapter = PostHogFeatureFlags(
        project_api_key="phc_1234567890123456",
        personal_api_key="phx_1234567890123456",
        project_id="42",
        transport=fake_transport,
    )
    assert adapter.is_enabled(FLAG_COUPONS, default=True) is True
    assert asyncio.run(adapter.refresh()) is True
    assert len(calls) == 1
    assert calls[0][0] == "GET"
    assert "/api/feature_flag/local_evaluation/" in calls[0][1]

    # Local evaluation makes zero extra network calls.
    assert adapter.is_enabled(FLAG_COUPONS) is True
    assert adapter.is_enabled(FLAG_PHOTO_PREVIEW) is False
    assert adapter.is_enabled("weird_id") is True
    assert adapter.is_enabled("missing", default=False) is False
    assert len(calls) == 1


def test_posthog_refresh_fail_safe_preserves_cache() -> None:
    responses: list[tuple[int, dict[str, Any]] | Exception] = [
        (200, {"flags": [{"id": 10, "key": FLAG_COUPONS, "active": False}]}),
        RuntimeError("phx_secret1234567890123456 timeout"),
        (503, {"detail": "unavailable"}),
        (200, {"flags": "not-a-list"}),
    ]

    async def fake_transport(
        method: str,
        url: str,
        headers: Mapping[str, str],
        payload: Mapping[str, Any] | None,
    ) -> tuple[int, dict[str, Any]]:
        item = responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    adapter = PostHogFeatureFlags(
        project_api_key="phc_1234567890123456",
        personal_api_key="phx_1234567890123456",
        transport=fake_transport,
    )
    assert asyncio.run(adapter.refresh()) is True
    assert adapter.is_enabled(FLAG_COUPONS) is False
    # All subsequent failures return False and preserve the cached value.
    assert asyncio.run(adapter.refresh()) is False
    assert asyncio.run(adapter.refresh()) is False
    assert asyncio.run(adapter.refresh()) is False
    assert adapter.is_enabled(FLAG_COUPONS) is False


def test_posthog_refresh_skips_when_keys_missing() -> None:
    adapter = PostHogFeatureFlags(project_api_key="", personal_api_key="")
    assert asyncio.run(adapter.refresh()) is False


def test_posthog_disable_patches_and_updates_local_cache() -> None:
    calls: list[tuple[str, str, Mapping[str, Any] | None]] = []

    async def fake_transport(
        method: str,
        url: str,
        headers: Mapping[str, str],
        payload: Mapping[str, Any] | None,
    ) -> tuple[int, dict[str, Any]]:
        calls.append((method, url, payload))
        if method == "GET":
            return 200, {"flags": [{"id": 77, "key": FLAG_COUPONS, "active": True}]}
        return 200, {"id": 77, "active": False}

    adapter = PostHogFeatureFlags(
        project_api_key="phc_1234567890123456",
        personal_api_key="phx_1234567890123456",
        project_id="99",
        transport=fake_transport,
    )
    assert asyncio.run(adapter.disable(FLAG_COUPONS, reason="3 errors")) is True
    assert adapter.is_enabled(FLAG_COUPONS) is False
    assert calls[0][0] == "GET"
    assert calls[1] == (
        "PATCH",
        "https://us.i.posthog.com/api/projects/99/feature_flags/77/",
        {"active": False},
    )
    # Second disable uses the already-cached flag id without an extra GET refresh.
    assert asyncio.run(adapter.disable(FLAG_COUPONS, reason="again")) is True
    assert len(calls) == 3
    assert calls[2][0] == "PATCH"


def test_posthog_disable_error_paths() -> None:
    # Missing project_id / personal_api_key
    no_creds = PostHogFeatureFlags(project_api_key="phc_1234567890123456")
    assert asyncio.run(no_creds.disable(FLAG_COUPONS, reason="no creds")) is False

    # Unknown flag id after refresh
    async def empty_transport(*_: Any) -> tuple[int, dict[str, Any]]:
        return 200, {"flags": []}

    unknown = PostHogFeatureFlags(
        project_api_key="phc_1234567890123456",
        personal_api_key="phx_1234567890123456",
        project_id="99",
        transport=empty_transport,
    )
    assert asyncio.run(unknown.disable("missing_flag", reason="unknown")) is False

    # PATCH returns HTTP 500
    async def error_patch(
        method: str,
        url: str,
        headers: Mapping[str, str],
        payload: Mapping[str, Any] | None,
    ) -> tuple[int, dict[str, Any]]:
        if method == "GET":
            return 200, {"flags": [{"id": 5, "key": FLAG_COUPONS, "active": True}]}
        return 500, {"detail": "error"}

    failing_status = PostHogFeatureFlags(
        project_api_key="phc_1234567890123456",
        personal_api_key="phx_1234567890123456",
        project_id="99",
        transport=error_patch,
    )
    assert asyncio.run(failing_status.disable(FLAG_COUPONS, reason="http 500")) is False
    assert failing_status.is_enabled(FLAG_COUPONS) is True

    # PATCH raises network exception
    async def raising_patch(
        method: str,
        url: str,
        headers: Mapping[str, str],
        payload: Mapping[str, Any] | None,
    ) -> tuple[int, dict[str, Any]]:
        if method == "GET":
            return 200, {"flags": [{"id": 5, "key": FLAG_COUPONS, "active": True}]}
        raise OSError("network down")

    failing_net = PostHogFeatureFlags(
        project_api_key="phc_1234567890123456",
        personal_api_key="phx_1234567890123456",
        project_id="99",
        transport=raising_patch,
    )
    assert asyncio.run(failing_net.disable(FLAG_COUPONS, reason="net")) is False


def test_engine_skips_new_coupons_when_flag_disabled_but_allows_ending_live() -> None:
    import io

    from uirasu.config.loader import RoutingRuleConfig

    stream = io.StringIO()
    base = load_config(DEFAULT_CONFIG)
    coupon_rule = RoutingRuleConfig(
        market="BR", niche="*", classification="coupon", destinations=("public-general",)
    )
    config = base.model_copy(update={"routing_rules": (*base.routing_rules, coupon_rule)})
    publisher = TerminalPublisher(stream=stream)
    flags = InMemoryFeatureFlags(flags={FLAG_COUPONS: False})
    engine = Engine(
        config=config,
        publishers={"terminal": publisher},
        offers=InMemoryOfferRepository(),
        feature_flags=flags,
        clock=lambda: T0,
    )
    coupon_text = (
        "Cupom Mercado Livre\n\nR$ 30 OFF acima de R$ 299\nCupom: AOPLFFKWFJIOQWFN\n\n"
        "Resgate aqui\nhttps://meli.la/abc"
    )
    event = PostText(source="example", post_id="p1", posted_at=T0, text=coupon_text)
    asyncio.run(engine.handle(event))
    assert stream.getvalue() == ""
    assert any("coupons disabled by feature flag" in note for note in engine.notes)

    # Enable flag, publish one coupon, then disable flag and verify editing to ended still works.
    flags.flags[FLAG_COUPONS] = True
    asyncio.run(engine.handle(event))
    assert "AOPLFFKWFJIOQWFN" in stream.getvalue()

    flags.flags[FLAG_COUPONS] = False
    ended_event = PostText(
        source="example",
        post_id="p1",
        posted_at=T0,
        text="Cupom Mercado Livre — ESGOTADO",
    )
    asyncio.run(engine.handle(ended_event))
    assert engine.coupons.by_post("example", "p1")[0].ended_at is not None


def test_posthog_watch_chat_flag_fails_closed() -> None:
    """The pilot intake opens only while the latest PostHog refresh succeeded (ADR 0086)."""
    responses: list[tuple[int, dict[str, Any]] | Exception] = [
        (
            200,
            {
                "flags": [
                    {"id": 20, "key": FLAG_WATCH_CHAT, "active": True},
                    {"key": FLAG_COUPONS, "active": True},
                ]
            },
        ),
        OSError("offline"),
        (200, {"flags": [{"id": 20, "key": FLAG_WATCH_CHAT, "active": True}]}),
    ]

    async def fake_transport(
        method: str,
        url: str,
        headers: Mapping[str, str],
        payload: Mapping[str, Any] | None,
    ) -> tuple[int, dict[str, Any]]:
        response = responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    adapter = PostHogFeatureFlags(
        project_api_key="phc_1234567890123456",
        personal_api_key="phx_1234567890123456",
        transport=fake_transport,
    )
    assert FLAG_WATCH_CHAT in FAIL_CLOSED_FLAGS
    assert adapter.is_enabled(FLAG_WATCH_CHAT, default=True) is False  # never refreshed
    assert asyncio.run(adapter.refresh()) is True
    assert adapter.is_enabled(FLAG_WATCH_CHAT, default=False) is True
    assert asyncio.run(adapter.refresh()) is False
    assert adapter.is_enabled(FLAG_WATCH_CHAT, default=True) is False  # PostHog failed
    assert adapter.is_enabled(FLAG_COUPONS) is True  # other flags keep the cached value
    assert asyncio.run(adapter.refresh()) is True
    assert adapter.is_enabled(FLAG_WATCH_CHAT) is True


def test_unchecked_alerts_are_off_until_posthog_answers() -> None:
    adapter = PostHogFeatureFlags(project_api_key="phc_1234567890123456")
    assert FLAG_UNCHECKED_ALERTS in FAIL_CLOSED_FLAGS
    assert FLAG_UNCHECKED_ALERTS not in SAFE_MITIGATION_FLAGS
    assert adapter.is_enabled(FLAG_UNCHECKED_ALERTS, default=True) is False
