"""A product image from a program's official API or feed (ADR 0049).

The image **URL** must come from the official API or feed of an affiliate program, handed over by
that program's adapter: nothing here reads a store page or a source post. Each program lists the
hosts its official images live on (``ImageProgram``); any other URL is never requested.

The download goes through the Egress HTTP Gateway, which refuses internal addresses on every hop
and name resolution (ADR 0003, ADR 0015), with a time limit and a size limit. The answer must be a
2xx JPEG, PNG, or WebP whose ``Content-Type`` matches its bytes, served from an official host.
Nothing is written to disk.
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from urllib.parse import urlsplit

from uirasu.gateway.ssrf import check_url
from uirasu.ports.http_client import HttpClient, HttpRequest, SsrfViolationError

__all__ = [
    "MAX_IMAGE_BYTES",
    "ImageError",
    "ImageProgram",
    "ProductImage",
    "allowed_image_url",
    "fetch_image",
    "load_image",
]

MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_IMAGE_PIXELS = 25_000_000
TIMEOUT_SECONDS = 10.0
# Pillow reports a multi-picture JPEG, which some cameras write, as MPO.
_MIME = {"JPEG": "image/jpeg", "MPO": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}
_DECODERS = ("JPEG", "PNG", "WEBP")


class ImageError(Exception):
    """The URL or the bytes cannot be used as a product image."""


@dataclass(frozen=True, slots=True)
class ImageProgram:
    """The image rules of one affiliate program, set after reading them (ADR 0049).

    ``image_hosts`` are the exact hosts of its official images. ``no_edit`` is True when the
    program forbids edits, so its image is only ever sent as it came. It has no default.
    """

    id: str
    image_hosts: frozenset[str]
    no_edit: bool

    def __post_init__(self) -> None:
        if not self.id.strip():
            raise ValueError("id must not be empty.")
        hosts = frozenset(self.image_hosts)
        if not hosts:
            raise ValueError("image_hosts must name at least one host.")
        for host in hosts:
            try:
                checked = urlsplit(check_url(f"https://{host}/")).netloc
            except SsrfViolationError:
                checked = None
            if checked != host:
                raise ValueError(f"image host {host!r} must be a lowercase public host name.")
        object.__setattr__(self, "image_hosts", hosts)


@dataclass(frozen=True, slots=True)
class ProductImage:
    """A decoded and checked image; ``data`` holds the bytes exactly as received."""

    data: bytes
    mime: str
    width: int
    height: int


def allowed_image_url(program: ImageProgram, url: str) -> str:
    """The URL to request, only if it is ``https`` on an official host of ``program``.

    Raises:
        ImageError: for every other URL.
    """
    try:
        checked = check_url(url)
        parts = urlsplit(checked)
    except (SsrfViolationError, ValueError):
        raise ImageError("image URL is not a public URL") from None
    if parts.scheme != "https" or parts.netloc not in program.image_hosts:
        raise ImageError("image URL is not https on an official host of the program")
    return checked


def load_image(data: bytes) -> ProductImage:
    """Check that ``data`` is a whole JPEG, PNG, or WebP of a reasonable size.

    Raises:
        ImageError: for anything else, a truncated file, or more than ``MAX_IMAGE_PIXELS``.
    """
    from PIL import Image  # the optional ``cards`` extra

    try:
        with Image.open(io.BytesIO(data), formats=_DECODERS) as image:
            width, height = image.size
            if width * height > MAX_IMAGE_PIXELS:  # known from the header, before decoding
                raise ImageError(f"image has too many pixels ({width}x{height})")
            image.load()
            mime = _MIME[image.format or ""]
    except ImageError:
        raise
    except Exception as error:  # hostile bytes make decoders raise many types
        raise ImageError(f"not a readable image ({type(error).__name__})") from None
    return ProductImage(data=data, mime=mime, width=width, height=height)


async def fetch_image(http: HttpClient, program: ImageProgram, url: str) -> ProductImage:
    """Download and check the official image at ``url``.

    Raises:
        ImageError: when the URL or the answer is not acceptable.
        EgressError: when the gateway refuses the request or the network fails.
    """
    request = HttpRequest(
        url=allowed_image_url(program, url),
        headers={"accept": "image/jpeg, image/png, image/webp"},
        timeout_seconds=TIMEOUT_SECONDS,
        max_body_bytes=MAX_IMAGE_BYTES,
    )
    response = await http.fetch(request)
    # A redirect that left the official hosts gives nothing, whatever it answered.
    for hop in (*response.redirects, response.final_url):
        allowed_image_url(program, hop)
    if not response.ok:
        raise ImageError(f"image request answered {response.status}")
    declared = (response.header("content-type") or "").partition(";")[0].strip().lower()
    image = load_image(response.body)
    if declared != image.mime:
        raise ImageError(f"content type {declared!r} does not match {image.mime}")
    return image
