"""Which image goes with an alert: an Offer Card, the plain official image, or none (ADR 0049)."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass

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


@dataclass(frozen=True, slots=True)
class OfferImage:
    """The bytes to send with an alert."""

    data: bytes
    mime: str
    width: int
    height: int
    is_card: bool


class OfferImages:
    """Builds the image of an alert; off until ``enable_offer_cards`` is turned on."""

    def __init__(self, http: HttpClient, flags: FeatureFlagPort, style: CardStyle) -> None:
        self._http = http
        self._flags = flags
        self._style = style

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
        is requested. A failure never stops the alert.
        """
        if not self._flags.is_enabled(FLAG_OFFER_CARDS, default=False):
            return None
        if program is None or not image_url:
            return None
        try:
            photo = await fetch_image(self._http, program, image_url)
        except (ImageError, EgressError) as error:
            # The URL is not logged: an API may put a token in it.
            _LOG.warning("no image from %s: %s", program.id, type(error).__name__)
            return None
        if program.no_edit:
            return _plain(photo)
        content = card_text(message, affiliate=affiliate, market=market)
        if content is None or min(photo.width, photo.height) < _MIN_CARD_SIDE:
            return _plain(photo)
        try:
            return await asyncio.to_thread(self._card, photo, content, card_format)
        except (CardError, OSError, ValueError) as error:
            _LOG.warning("no card for %s: %s", program.id, type(error).__name__)
            return _plain(photo)

    def _card(self, photo: ProductImage, content: CardText, card_format: CardFormat) -> OfferImage:
        data = render_card(photo, content, self._style, card_format)
        width, height = card_format.size
        return OfferImage(data, "image/jpeg", width, height, is_card=True)


def _plain(photo: ProductImage) -> OfferImage:
    return OfferImage(photo.data, photo.mime, photo.width, photo.height, is_card=False)
