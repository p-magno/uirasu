"""Which image goes with an alert: a card, the plain official image, or none (ADR 0049, 0100).

A store's photo is used only when the caller gives its ``ImageProgram``; by default there is
none, so an offer gets the card without a photo.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from uirasu.domain.coupon import SAO_PAULO
from uirasu.domain.money import MARKET_BR, Market
from uirasu.media.cards import (
    CardError,
    CardFormat,
    CardStyle,
    CardText,
    card_text,
    render_card,
)
from uirasu.media.images import ImageError, ImageProgram, ProductImage, fetch_image
from uirasu.ports.feature_flags import FLAG_OFFER_CARDS, FeatureFlagPort
from uirasu.ports.http_client import EgressError, HttpClient
from uirasu.ports.publisher import AlertMessage

__all__ = ["OfferImage", "OfferImages"]

_LOG = logging.getLogger(__name__)
_MIN_CARD_SIDE = 300  # a smaller picture would be blown up into a blur


def _utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class OfferImage:
    """The bytes to send with an alert."""

    data: bytes
    mime: str
    width: int
    height: int
    is_card: bool


class OfferImages:
    """Builds the image of an alert; off until ``enable_offer_cards`` is turned on.

    ``clock`` says when the card is made; the card shows that day in São Paulo.
    """

    def __init__(
        self,
        http: HttpClient,
        flags: FeatureFlagPort,
        style: CardStyle,
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        self._http = http
        self._flags = flags
        self._style = style
        self._clock = clock

    async def for_alert(
        self,
        message: AlertMessage,
        *,
        image_url: str | None,
        program: ImageProgram | None,
        card_format: CardFormat,
        affiliate: bool,
        market: Market = MARKET_BR,
    ) -> OfferImage | None:
        """The image for ``message``, or ``None`` so it goes out without one.

        ``image_url`` comes from the official API or feed of ``program``. Without either, nothing
        is requested and a Promotion gets the card without a photo, as it does when the picture
        cannot be had. A Coupon never takes a photo. A failure never stops the alert.
        """
        if not self._flags.is_enabled(FLAG_OFFER_CARDS, default=False):
            return None
        today = self._clock().astimezone(SAO_PAULO).date()
        content = card_text(message, affiliate=affiliate, market=market, on=today)
        photo = None
        if (content is None or not content.is_coupon) and program is not None and image_url:
            try:
                photo = await fetch_image(self._http, program, image_url)
            except (ImageError, EgressError) as error:
                # The URL is not logged: an API may put a token in it.
                _LOG.warning("no image from %s: %s", program.id, type(error).__name__)
        if photo is None:
            return None if content is None else await self._card(None, content, card_format)
        editable = program is not None and not program.no_edit
        if not editable or content is None or min(photo.width, photo.height) < _MIN_CARD_SIDE:
            return _plain(photo)
        return await self._card(photo, content, card_format) or _plain(photo)

    async def _card(
        self, photo: ProductImage | None, content: CardText, card_format: CardFormat
    ) -> OfferImage | None:
        try:
            data = await asyncio.to_thread(render_card, photo, content, self._style, card_format)
        except (CardError, OSError, ValueError) as error:
            _LOG.warning("no card: %s", type(error).__name__)
            return None
        width, height = card_format.size
        return OfferImage(data, "image/jpeg", width, height, is_card=True)


def _plain(photo: ProductImage) -> OfferImage:
    return OfferImage(photo.data, photo.mime, photo.width, photo.height, is_card=False)
