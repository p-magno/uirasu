"""Property-based tests for CanonicalUrl invariants using Hypothesis."""

from __future__ import annotations

from urllib.parse import parse_qsl, urlencode, urlsplit

import pytest
from hypothesis import given
from hypothesis import strategies as st

from uirasu.domain.url import (
    AFFILIATE_PARAMS,
    TRACKING_PARAM_PREFIXES,
    TRACKING_PARAMS,
    CanonicalUrl,
    canonicalize,
)

_SCHEMES = st.sampled_from(["http", "https", "HTTP", "HTTPS", "Http", "Https"])
_LABEL = st.from_regex(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,8}[a-zA-Z0-9])?", fullmatch=True)
_TLD = st.sampled_from(["com", "net", "org", "br", "de", "uk", "io", "COM", "BR"])
_HOST = st.builds(
    lambda labels, tld: ".".join([*labels, tld]),
    st.lists(_LABEL, min_size=1, max_size=3),
    _TLD,
)
_PORT = st.one_of(st.none(), st.sampled_from([80, 443, 8080, 8443]))
_PATH_SEGMENT = st.from_regex(r"[a-zA-Z0-9._-]{1,12}", fullmatch=True)
_PATH = st.lists(_PATH_SEGMENT, min_size=0, max_size=4).map(
    lambda segs: ("/" + "/".join(segs)) if segs else ""
)

_SAFE_KEY = st.from_regex(r"k_[a-z]{1,6}", fullmatch=True)
_PARAM_VALUE = st.from_regex(r"[a-zA-Z0-9_-]{1,10}", fullmatch=True)
_SAFE_PARAMS = st.lists(st.tuples(_SAFE_KEY, _PARAM_VALUE), min_size=0, max_size=4)

_KNOWN_NOISE_KEYS = st.one_of(
    st.sampled_from(sorted(TRACKING_PARAMS | AFFILIATE_PARAMS)),
    st.builds(
        lambda prefix, suffix: f"{prefix}{suffix}",
        st.sampled_from(sorted(TRACKING_PARAM_PREFIXES)),
        st.from_regex(r"[a-z]{1,6}", fullmatch=True),
    ),
)
_NOISE_PARAMS = st.lists(
    st.tuples(
        _KNOWN_NOISE_KEYS.flatmap(lambda k: st.sampled_from([k, k.upper(), k.title()])),
        _PARAM_VALUE,
    ),
    min_size=0,
    max_size=4,
)
_FRAGMENT = st.one_of(st.none(), st.from_regex(r"[a-zA-Z0-9_-]{1,12}", fullmatch=True))


@st.composite
def valid_urls(draw: st.DrawFn) -> str:
    """Generate syntactically valid HTTP/HTTPS URLs with mixed legitimate and noise params."""
    scheme = draw(_SCHEMES)
    host = draw(_HOST)
    port = draw(_PORT)
    path = draw(_PATH)
    trailing_slash = draw(st.booleans())
    safe_params = draw(_SAFE_PARAMS)
    noise_params = draw(_NOISE_PARAMS)
    all_params = draw(st.permutations(safe_params + noise_params))
    fragment = draw(_FRAGMENT)

    netloc = f"{host}:{port}" if port is not None else host
    full_path = f"{path}/" if trailing_slash and path else ("/" if trailing_slash else path)
    query = urlencode(all_params)
    url = f"{scheme}://{netloc}{full_path}"
    if query:
        url = f"{url}?{query}"
    if fragment is not None:
        url = f"{url}#{fragment}"
    return url


@pytest.mark.property
@given(raw_url=valid_urls())
def test_canonicalize_is_idempotent(raw_url: str) -> None:
    """Canonicalizing an already canonical URL yields the exact same CanonicalUrl."""
    once = canonicalize(raw_url)
    twice_from_obj = canonicalize(once)
    twice_from_str = canonicalize(once.value)

    assert twice_from_obj == once
    assert twice_from_str == once
    assert (
        CanonicalUrl(
            value=once.value,
            retailer=once.retailer,
            native_id=once.native_id,
        )
        == once
    )


@pytest.mark.property
@given(raw_url=valid_urls())
def test_canonical_url_never_retains_tracking_affiliate_or_fragment(raw_url: str) -> None:
    """Canonical URLs never contain fragments or known tracking/affiliate query keys."""
    canonical = canonicalize(raw_url)
    split = urlsplit(canonical.value)

    assert split.scheme in {"http", "https"}
    assert split.fragment == ""
    for key, _ in parse_qsl(split.query, keep_blank_values=True):
        lowered = key.lower()
        assert lowered not in TRACKING_PARAMS
        assert lowered not in AFFILIATE_PARAMS
        assert not any(lowered.startswith(prefix) for prefix in TRACKING_PARAM_PREFIXES)


@pytest.mark.property
@given(
    scheme=_SCHEMES,
    host=_HOST,
    path=_PATH,
    safe_params=_SAFE_PARAMS,
    noise_a=_NOISE_PARAMS,
    noise_b=_NOISE_PARAMS,
    fragment_a=_FRAGMENT,
    fragment_b=_FRAGMENT,
)
def test_tracking_noise_and_param_order_do_not_change_canonical_url(
    scheme: str,
    host: str,
    path: str,
    safe_params: list[tuple[str, str]],
    noise_a: list[tuple[str, str]],
    noise_b: list[tuple[str, str]],
    fragment_a: str | None,
    fragment_b: str | None,
) -> None:
    """Adding different tracking/affiliate noise or reversing param order yields the same URL."""
    query_a = urlencode(safe_params + noise_a)
    query_b = urlencode(list(reversed(safe_params)) + noise_b)

    url_a = f"{scheme}://{host}{path}"
    if query_a:
        url_a = f"{url_a}?{query_a}"
    if fragment_a:
        url_a = f"{url_a}#{fragment_a}"

    url_b = f"{scheme.lower()}://{host.upper()}{path}"
    if query_b:
        url_b = f"{url_b}?{query_b}"
    if fragment_b:
        url_b = f"{url_b}#{fragment_b}"

    assert canonicalize(url_a) == canonicalize(url_b)


@pytest.mark.property
@given(
    domain=st.sampled_from(
        ["www.amazon.com.br", "www.amazon.com", "amazon.de", "www.amazon.co.uk"]
    ),
    asin=st.from_regex(r"[A-Z0-9]{10}", fullmatch=True),
    slug_a=st.from_regex(r"[A-Za-z0-9-]{1,20}", fullmatch=True),
    slug_b=st.from_regex(r"[A-Za-z0-9-]{1,20}", fullmatch=True),
    affiliate_tag=st.from_regex(r"[a-z0-9]{3,10}-20", fullmatch=True),
)
def test_amazon_urls_for_same_asin_always_canonicalize_identically(
    domain: str,
    asin: str,
    slug_a: str,
    slug_b: str,
    affiliate_tag: str,
) -> None:
    """Amazon slugs, ref segments, and affiliate tags collapse to one CanonicalUrl."""
    url_a = f"https://{domain}/{slug_a}/dp/{asin.lower()}/ref=sr_1_1?tag={affiliate_tag}&psc=1"
    url_b = f"https://{domain}/gp/product/{asin}?utm_source=deal&ref_=abc"
    url_c = f"https://{domain}/{slug_b}/dp/{asin}"

    first = canonicalize(url_a)
    second = canonicalize(url_b)
    third = canonicalize(url_c)

    assert first == second == third
    assert first.retailer == "amazon"
    assert first.native_id == asin
    assert first.value == f"https://{domain}/dp/{asin}"


_SHOPEE_ID = st.from_regex(r"[1-9][0-9]{0,11}", fullmatch=True)


@pytest.mark.property
@given(
    domain=st.sampled_from(["shopee.com.br", "SHOPEE.COM.BR", "shopee.sg"]),
    shop=_SHOPEE_ID,
    item=_SHOPEE_ID,
    segment=st.sampled_from(["opaanlp", "OPAANLP", "Opaanlp"]),
    trailing=st.sampled_from(["", "/"]),
    query=st.lists(st.tuples(st.from_regex(r"[a-z_]{1,12}", fullmatch=True), _PARAM_VALUE)),
)
def test_shopee_affiliate_landing_is_always_its_product_link(
    domain: str,
    shop: str,
    item: str,
    segment: str,
    trailing: str,
    query: list[tuple[str, str]],
) -> None:
    """Any /opaanlp/<shop>/<item> landing, whatever its query, is the /product/ link."""
    landing = f"https://{domain}/{segment}/{shop}/{item}{trailing}"
    if query:
        landing += "?" + urlencode(query)

    canonical = canonicalize(landing)

    assert canonical == canonicalize(f"https://{domain}/product/{shop}/{item}")
    assert canonical.native_id == f"{shop}.{item}"
    assert canonical.value == f"https://{domain.lower()}/product/{shop}/{item}"
