"""Canonical URL value object and zero-I/O retailer native ID extraction.

Implements ADR 0006 (URL canonicalization stripping tracking and third-party
affiliate parameters) and ADR 0007 (extracting native retailer product
identifiers without network I/O). Uses standard-library dataclasses only
(ADR 0013).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

__all__ = [
    "AFFILIATE_PARAMS",
    "AFFILIATE_SHORTENER_HOSTS",
    "RETAILER_AFFILIATE_PARAMS",
    "TRACKING_PARAMS",
    "TRACKING_PARAM_PREFIXES",
    "CanonicalUrl",
    "InvalidUrlError",
    "canonicalize",
]

_ALLOWED_SCHEMES: frozenset[str] = frozenset({"http", "https"})
_DEFAULT_PORTS: dict[str, int] = {"http": 80, "https": 443}
_MAX_HOSTNAME_LENGTH = 253
_MIN_PORT = 1
_MAX_PORT = 65535

_CONTROL_OR_WHITESPACE_RE = re.compile(r"[\s\x00-\x1f\x7f]")
_HOST_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_TLD_RE = re.compile(r"^(?:[a-z]{2,63}|xn--[a-z0-9-]{2,59})$")
_MULTI_SLASH_RE = re.compile(r"/{2,}")

# Query parameter prefixes stripped unconditionally (matched case-insensitively).
TRACKING_PARAM_PREFIXES: frozenset[str] = frozenset(
    {
        "utm_",
        "mc_",
        "hsa_",
        "pk_",
        "mtm_",
        "pd_rd_",
        "pf_rd_",
        "aff_",
        "af_",
        "matt_",
        "algo_",
        "asc_",
    }
)

# Exact tracking query parameter names stripped unconditionally (lowercase).
TRACKING_PARAMS: frozenset[str] = frozenset(
    {
        "ref",
        "ref_",
        "referrer",
        "fbclid",
        "gclid",
        "gbraid",
        "wbraid",
        "dclid",
        "msclkid",
        "ttclid",
        "twclid",
        "li_fat_id",
        "yclid",
        "igshid",
        "si",
        "s_cid",
        "icid",
        "zanpid",
        "_ga",
        "_gl",
        "_hsenc",
        "_hsmi",
        "mkt_tok",
        "vero_id",
        "oly_anon_id",
        "oly_enc_id",
        "rb_clickid",
        "sclid",
        "srsltid",
        "sp_atk",
        "xptdk",
        "uls_trackid",
        "smtt",
        "tracking_id",
        "deal_print_id",
        "polycard_client",
        "is_advertising",
        "spm",
        "pdp_npi",
        "pdp_ext_f",
        "utparam-url",
        "terminal_id",
        "gatewayadapt",
        "qid",
        "sr",
        "sprefix",
        "crid",
        "dib",
        "dib_tag",
        "keywords",
        "th",
        "psc",
    }
)

# Exact third-party affiliate query parameter names stripped unconditionally (lowercase).
AFFILIATE_PARAMS: frozenset[str] = frozenset(
    {
        "tag",
        "linkcode",
        "linkid",
        "camp",
        "creative",
        "creativeasin",
        "ascsubtag",
        "promoter_id",
        "partner_id",
        "awinmid",
        "awinaffid",
        "awc",
        "aw_affid",
        "lmdsid",
        "lmddid",
        "affid",
        "affiliate_id",
        "affiliate",
        "subid",
        "sub_id",
        "clickid",
        "click_id",
        "irclickid",
        "irgwc",
        "ranmid",
        "raneaid",
        "ransiteid",
        "admitad_uid",
        "tagtag_uid",
        "cjevent",
        "cjdata",
        "mmp_pid",
    }
)

_STRIPPED_EXACT_PARAMS: frozenset[str] = TRACKING_PARAMS | AFFILIATE_PARAMS

# Parameters that carry another affiliate's id only at one retailer (too generic to strip
# everywhere): Terabyte's partner program identifies the partner by ``p=`` and stamps ``ts=``.
# Affiliate link shorteners, some on a store's own subdomain: an address on one of these hosts is
# never a destination, because the address itself carries another affiliate's id (ADR 0065).
AFFILIATE_SHORTENER_HOSTS: frozenset[str] = frozenset(
    {
        "s.shopee.com.br",
        "shope.ee",
        "s.click.aliexpress.com",
        "a.aliexpress.com",
        "amzn.to",
        "link.amazon",
        "meli.la",
        "tidd.ly",
        "pruuu.me",
    }
)

RETAILER_AFFILIATE_PARAMS: Mapping[str, frozenset[str]] = MappingProxyType(
    {"terabyte": frozenset({"p", "ts"})}
)

# Domain suffixes mapped to canonical retailer identifiers.
_RETAILER_DOMAINS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "amazon",
        (
            "amazon.com",
            "amazon.com.br",
            "amazon.co.uk",
            "amazon.de",
            "amazon.es",
            "amazon.fr",
            "amazon.it",
            "amazon.ca",
            "amazon.co.jp",
            "amazon.com.mx",
            "amazon.com.au",
            "amazon.nl",
            "amazon.se",
            "amazon.pl",
            "amazon.in",
            "amazon.sg",
            "amazon.ae",
            "amazon.sa",
            "amazon.com.tr",
            "amazon.com.be",
            "amazon.eg",
        ),
    ),
    (
        "mercado_livre",
        (
            "mercadolivre.com.br",
            "mercadolibre.com",
            "mercadolibre.com.ar",
            "mercadolibre.com.mx",
            "mercadolibre.cl",
            "mercadolibre.com.co",
            "mercadolibre.com.uy",
            "mercadolibre.com.pe",
            "mercadolibre.com.ec",
            "mercadolibre.com.ve",
            "mercadolibre.com.bo",
            "mercadolibre.com.py",
            "mercadolibre.com.do",
            "mercadolibre.co.cr",
            "mercadolibre.com.pa",
        ),
    ),
    (
        "shopee",
        (
            "shopee.com.br",
            "shopee.com",
            "shopee.sg",
            "shopee.com.my",
            "shopee.co.id",
            "shopee.co.th",
            "shopee.vn",
            "shopee.ph",
            "shopee.tw",
            "shopee.com.mx",
            "shopee.com.co",
            "shopee.cl",
            "shopee.pl",
        ),
    ),
    (
        "aliexpress",
        (
            "aliexpress.com",
            "aliexpress.us",
            "aliexpress.ru",
        ),
    ),
    ("kabum", ("kabum.com.br",)),
    ("magalu", ("magazineluiza.com.br", "magazinevoce.com.br")),
    ("terabyte", ("terabyteshop.com.br",)),
    ("pichau", ("pichau.com.br",)),
)

_AMAZON_ASIN_RE = re.compile(
    r"/(?:dp|gp/product|gp/aw/d|o/asin|exec/obidos/asin)/([A-Za-z0-9]{10})(?:/|$)",
    re.IGNORECASE,
)
_AMAZON_PATH_REF_RE = re.compile(r"/ref=.*$", re.IGNORECASE)
_ML_CATALOG_RE = re.compile(r"/p/(ML[A-Z]U?\d+)(?:/|$)", re.IGNORECASE)
_ML_LISTING_RE = re.compile(r"/(?:up/|item/)?(ML[A-Z]U?)-?(\d+)(?:[-/]|$)", re.IGNORECASE)
_SHOPEE_SLUG_RE = re.compile(r"-i\.(\d+)\.(\d+)(?:/|$)")
_SHOPEE_PRODUCT_RE = re.compile(r"/product/(\d+)/(\d+)(?:/|$)")
_ALIEXPRESS_ITEM_RE = re.compile(r"/(?:item|i)/(\d+)(?:\.html)?(?:/|$)", re.IGNORECASE)
_KABUM_PRODUCT_RE = re.compile(r"/produto/(\d+)(?:/|$)", re.IGNORECASE)
_MAGALU_PRODUCT_RE = re.compile(r"/p/([A-Za-z0-9]+)(?:/|$)", re.IGNORECASE)
_TERABYTE_PRODUCT_RE = re.compile(r"/produto/(\d+)(?:/|$)", re.IGNORECASE)
# Pichau product pages are one long slug on the main site
# ("/controle-gamer-tgt-ac130-pc-ps3-tgt-ac130"): at least four words and a model code (a word with a digit). Campaign, category and policy pages
# ("/promocao-de-black-friday", "/politica-de-trocas-e-devolucoes") have no digit; a product without
# one is refused, which is safe (never a wrong link, only a skipped Offer).
_PICHAU_PRODUCT_RE = re.compile(r"^/([a-z0-9]+(?:-[a-z0-9]+){3,})$", re.IGNORECASE)
_PICHAU_PRODUCT_HOSTS = frozenset({"pichau.com.br", "www.pichau.com.br"})


class InvalidUrlError(ValueError):
    """Raised when a URL is malformed, uses an unsupported scheme, or is not canonical."""


def _is_tracking_or_affiliate_param(key: str) -> bool:
    lowered = key.lower()
    if lowered in _STRIPPED_EXACT_PARAMS:
        return True
    return any(lowered.startswith(prefix) for prefix in TRACKING_PARAM_PREFIXES)


def _validate_hostname(hostname: str | None) -> str:
    if not hostname:
        raise InvalidUrlError("URL must include a valid hostname.")

    host = hostname.lower()
    if len(host) > _MAX_HOSTNAME_LENGTH or host.startswith(".") or host.endswith("."):
        raise InvalidUrlError(f"Malformed hostname: {hostname!r}")

    labels = host.split(".")
    if len(labels) < 2:
        raise InvalidUrlError(f"Hostname must include a top-level domain: {hostname!r}")

    if not all(_HOST_LABEL_RE.match(label) for label in labels):
        raise InvalidUrlError(f"Malformed hostname label in: {hostname!r}")

    if not _TLD_RE.match(labels[-1]):
        raise InvalidUrlError(f"Invalid top-level domain in hostname: {hostname!r}")

    return host


def _detect_retailer(host: str) -> str | None:
    for retailer, domains in _RETAILER_DOMAINS:
        for domain in domains:
            if host == domain or host.endswith(f".{domain}"):
                return retailer
    return None


def _extract_native_id(retailer: str | None, path: str) -> tuple[str | None, str]:
    """Return ``(native_id, canonical_path)`` for a recognized retailer."""
    if retailer is None:
        return None, path

    if retailer == "amazon":
        match = _AMAZON_ASIN_RE.search(path)
        if match:
            asin = match.group(1).upper()
            return asin, f"/dp/{asin}"
        cleaned = _AMAZON_PATH_REF_RE.sub("", path).rstrip("/")
        return None, cleaned

    if retailer == "mercado_livre":
        catalog = _ML_CATALOG_RE.search(path)
        if catalog:
            return catalog.group(1).upper(), path
        listing = _ML_LISTING_RE.search(path)
        if listing:
            return f"{listing.group(1)}{listing.group(2)}".upper(), path
        return None, path

    if retailer == "shopee":
        for pattern in (_SHOPEE_SLUG_RE, _SHOPEE_PRODUCT_RE):
            match = pattern.search(path)
            if match:
                return f"{match.group(1)}.{match.group(2)}", path
        return None, path

    if retailer == "aliexpress":
        match = _ALIEXPRESS_ITEM_RE.search(path)
        return (match.group(1), path) if match else (None, path)

    if retailer == "kabum":
        match = _KABUM_PRODUCT_RE.search(path)
        return (match.group(1), path) if match else (None, path)

    if retailer == "magalu":
        match = _MAGALU_PRODUCT_RE.search(path)
        return (match.group(1).lower(), path) if match else (None, path)

    if retailer == "terabyte":
        match = _TERABYTE_PRODUCT_RE.search(path)
        return (match.group(1), path) if match else (None, path)

    if retailer == "pichau":
        match = _PICHAU_PRODUCT_RE.match(path)
        if match and any(ch.isdigit() for ch in match.group(1)):
            return match.group(1).lower(), path
        return None, path

    return None, path  # pragma: no cover


def _canonicalize_raw(raw_url: str) -> tuple[str, str | None, str | None]:
    if not isinstance(raw_url, str):
        raise InvalidUrlError(f"Expected URL string, got {type(raw_url).__name__}.")

    stripped = raw_url.strip()
    if not stripped:
        raise InvalidUrlError("URL cannot be empty.")

    if _CONTROL_OR_WHITESPACE_RE.search(stripped):
        raise InvalidUrlError("URL must not contain internal whitespace or control characters.")

    parsed = urlsplit(stripped)
    scheme = parsed.scheme.lower()
    if scheme not in _ALLOWED_SCHEMES:
        raise InvalidUrlError(
            f"Unsupported URL scheme {parsed.scheme!r}; only http and https are allowed."
        )

    if parsed.username is not None or parsed.password is not None:
        raise InvalidUrlError("URL must not contain embedded userinfo credentials.")

    host = _validate_hostname(parsed.hostname)

    try:
        port = parsed.port
    except ValueError as exc:
        raise InvalidUrlError(f"Invalid port in URL: {raw_url!r}") from exc

    if port is not None and not (_MIN_PORT <= port <= _MAX_PORT):
        raise InvalidUrlError(f"Port out of range: {port}")

    netloc = host if (port is None or port == _DEFAULT_PORTS[scheme]) else f"{host}:{port}"

    normalized_path = _MULTI_SLASH_RE.sub("/", parsed.path).rstrip("/")
    retailer = _detect_retailer(host)
    native_id, canonical_path = _extract_native_id(retailer, normalized_path)
    if retailer == "pichau" and host not in _PICHAU_PRODUCT_HOSTS:
        native_id = None  # blog.pichau.com.br, lp.pichau.com.br: never a product page

    kept_params = sorted(
        {
            (key, value)
            for key, value in parse_qsl(parsed.query, keep_blank_values=True)
            if not _is_tracking_or_affiliate_param(key)
            and key.lower() not in RETAILER_AFFILIATE_PARAMS.get(retailer or "", frozenset())
        }
    )
    canonical_query = urlencode(kept_params, quote_via=quote)

    canonical_value = urlunsplit((scheme, netloc, canonical_path, canonical_query, ""))
    return canonical_value, retailer, native_id


@dataclass(frozen=True, slots=True)
class CanonicalUrl:
    """Clean, deterministic retailer product URL stripped of tracking and affiliate tags."""

    value: str
    retailer: str | None = None
    native_id: str | None = None

    def __post_init__(self) -> None:
        canonical_value, _, _ = _canonicalize_raw(self.value)
        if canonical_value != self.value:
            raise InvalidUrlError(
                "CanonicalUrl value must already be canonicalized; use CanonicalUrl.parse()."
            )

        if self.retailer is not None and (
            not isinstance(self.retailer, str)
            or not self.retailer
            or self.retailer != self.retailer.strip().lower()
            or _CONTROL_OR_WHITESPACE_RE.search(self.retailer)
        ):
            raise ValueError("retailer must be None or a non-empty lowercase identifier.")

        if self.native_id is not None:
            if self.retailer is None:
                raise ValueError("native_id requires a non-None retailer.")
            if (
                not isinstance(self.native_id, str)
                or not self.native_id
                or _CONTROL_OR_WHITESPACE_RE.search(self.native_id)
            ):
                raise ValueError("native_id must be None or a non-empty string without whitespace.")

    @classmethod
    def parse(cls, raw_url: str) -> CanonicalUrl:
        """Validate, normalize, strip tracking/affiliate params, and extract native ID."""
        canonical_value, retailer, native_id = _canonicalize_raw(raw_url)
        return cls(value=canonical_value, retailer=retailer, native_id=native_id)

    @property
    def scheme(self) -> str:
        """Normalized URL scheme (``http`` or ``https``)."""
        return urlsplit(self.value).scheme

    @property
    def host(self) -> str:
        """Normalized lowercase hostname without port."""
        return urlsplit(self.value).hostname or ""

    @property
    def path(self) -> str:
        """Normalized URL path (empty string for root)."""
        return urlsplit(self.value).path

    @property
    def has_native_id(self) -> bool:
        """Whether a retailer-native product identifier was extracted."""
        return self.retailer is not None and self.native_id is not None

    @property
    def native_key(self) -> str | None:
        """Namespaced retailer native key (e.g. ``amazon:B0BBWH1R8H``), or ``None``."""
        if self.retailer is None or self.native_id is None:
            return None
        return f"{self.retailer}:{self.native_id}"

    def __str__(self) -> str:
        return self.value


def canonicalize(url: str | CanonicalUrl) -> CanonicalUrl:
    """Canonicalize a raw URL string or return an existing ``CanonicalUrl`` idempotently."""
    if isinstance(url, CanonicalUrl):
        return url
    return CanonicalUrl.parse(url)
