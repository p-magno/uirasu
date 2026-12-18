"""Synthetic US retailer product links and price properties."""

from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from uirasu.domain.money import CurrencyMismatchError, parse_price
from uirasu.markets.us import MARKET_US, canonicalize

CASES = (
    ("amazon.com/title/dp/B0ABCD1234/ref=abc?tag=abc", "amazon:B0ABCD1234"),
    ("walmart.com/ip/example/123456?athbdg=L1100", "walmart:123456"),
    ("walmart.com/ip/123456?irgwc=1", "walmart:123456"),
    ("target.com/p/desk/-/A-12345678?afid=test", "target:12345678"),
    ("bestbuy.com/site/example/1234567.p?skuId=1234567", "bestbuy:1234567"),
    ("newegg.com/item/p/N82E16812345678?cm_sp=test", "newegg:N82E16812345678"),
    ("newegg.com/p/1TS-1234-ABCDE?nm_mc=test", "newegg:1TS-1234-ABCDE"),
    ("bhphotovideo.com/c/product/123456-REG/test.html?BI=1", "bhphotovideo:123456"),
    ("costco.com/test.product.100012345.html?COSTID=1", "costco:100012345"),
)


@pytest.mark.parametrize(("path", "key"), CASES)
def test_native_us_products(path, key):
    url = canonicalize("https://www." + path + "#tracking")
    assert url.native_key == key
    assert "?" not in url.value
    assert "#" not in url.value
    assert canonicalize(url.value) == canonicalize(url) == url


@pytest.mark.parametrize(
    "path",
    [
        "walmart.com.evil.invalid/ip/123",
        "bestbuy.com/site/questions/1234567",
        "walmart.com/ip/123oops",
        "target.com/p/-/A-1/reviews",
        "newegg.com/search?q=N82E16812345678",
    ],
)
def test_non_product(path):
    assert canonicalize("https://" + path).native_key is None


@given(st.integers(1, 10**12), st.text(alphabet="abcXYZ0123456789", min_size=1))
def test_tracking_does_not_change_product(number, tag):
    base = f"https://www.walmart.com/ip/item/{number}"
    url = canonicalize(f"{base}?wmlspartner={tag}&utm_source={tag}")
    assert url.value == base
    assert url.native_id == str(number)


@given(st.integers(1, 99_999_999))
def test_us_dollars(cents):
    amount = Decimal(cents) / 100
    parsed = parse_price(f"${amount:,.2f}", MARKET_US)
    assert (parsed.amount, parsed.currency) == (amount, "USD")
    with pytest.raises(CurrencyMismatchError):
        parse_price(f"EUR {amount:.2f}", MARKET_US)
