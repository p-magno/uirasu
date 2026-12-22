"""Official product images and Offer Cards (ADR 0049, ADR 0056).

Off by default (``enable_offer_cards``) and needs the ``uirasu[cards]`` extra. Importing this
package does not import Pillow.
"""

from uirasu.media.cards import (
    CardError,
    CardFormat,
    CardStyle,
    CardText,
    card_text,
    layout_card,
    render_card,
)
from uirasu.media.images import (
    MAX_IMAGE_BYTES,
    ImageError,
    ImageProgram,
    ProductImage,
    allowed_image_url,
    fetch_image,
    load_image,
)
from uirasu.media.service import OfferImage, OfferImages

__all__ = [
    "MAX_IMAGE_BYTES",
    "CardError",
    "CardFormat",
    "CardStyle",
    "CardText",
    "ImageError",
    "ImageProgram",
    "OfferImage",
    "OfferImages",
    "ProductImage",
    "allowed_image_url",
    "card_text",
    "fetch_image",
    "layout_card",
    "load_image",
    "render_card",
]
