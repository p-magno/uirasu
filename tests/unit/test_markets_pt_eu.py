"""European retailer paths and exact regional prices, using synthetic offers."""
from decimal import Decimal

import pytest
from hypothesis import given, strategies as st

from uirasu.domain.money import MARKET_BR, CurrencyMismatchError, parse_price
from uirasu.domain.url import canonicalize
from uirasu.markets import eu, pt

pytestmark = pytest.mark.unit

@pytest.mark.parametrize(("module","path","key"),[
(pt,"worten.pt/produtos/mouse-1234567","worten:1234567"),
(pt,"pcdiga.com/audio/rato-sku-1234567890123","pcdiga:1234567890123"),
(pt,"fnac.pt/rato/a123456","fnac:a123456"),
(pt,"fnac.pt/mp123456/rato","fnac:mp123456"),
(pt,"globaldata.pt/rato/MOU-123.html","globaldata:MOU-123"),
(pt,"radiopopular.pt/produto/rato-azul","radiopopular:rato-azul"),
(eu,"mediamarkt.de/de/product/_maus-1234567.html","mediamarkt:1234567"),
(eu,"pccomponentes.com/raton-azul-1000dpi","pccomponentes:raton-azul-1000dpi"),
(eu,"alternate.de/brand/maus/html/product/1234567","alternate:1234567"),
(eu,"currys.co.uk/products/blue-mouse-12345678.html","currys:12345678"),
(eu,"argos.co.uk/product/1234567/","argos:1234567"),
(eu,"zalando.de/brand-shoe-xx123a123-q11.html","zalando:xx123a123-q11"),
*[(eu,f"amazon.{tld}/dp/B000000001","amazon:B000000001") for tld in ("de","es","fr","co.uk")],
(pt,"amazon.es/dp/B000000001","amazon:B000000001"),
])
def test_retailer_identity(module,path,key):
    url = module.canonicalize(f"https://www.{path}?utm_source=x&tag=y&clickSR=a&oref=b&msockid=c")
    assert url.native_key == key
    assert "?" not in url.value
    assert module.canonicalize(url.value)==module.canonicalize(url)==url

@pytest.mark.parametrize(("module","path"),[(eu,"argos.co.uk.invalid/product/1234567"),(pt,"fnac.pt/list/n12345"),(eu,"pccomponentes.com/ratones/"),(pt,"worten.pt/lista/mouse-1234567"),(eu,"zalando.de/shoes/")])
def test_non_products(module,path):
    raw=canonicalize("https://"+path)
    assert module.canonicalize(raw).native_id is None

@given(st.integers(1000000,9999999))
def test_tracking_does_not_change_identity(number):
    link=f"https://www.argos.co.uk/product/{number}"
    assert eu.canonicalize(link+"?clickSR=ad&color=blue")==eu.canonicalize(link+"?color=blue")
    assert eu.canonicalize(link).native_id==str(number)
    assert eu.canonicalize(link+"?color=blue").value.endswith("?color=blue")

@given(st.integers(1,9999999))
def test_prices(cents):
    amount=Decimal(cents).scaleb(-2)
    for market in (pt.MARKET_PT,eu.MARKET_ES,eu.MARKET_DE,eu.MARKET_EU,eu.MARKET_GB):
        price=f"£{amount:.2f}" if market==eu.MARKET_GB else f"{amount:.2f} €".replace(".",",")
        parsed=parse_price(price,market)
        assert parsed.amount==amount and parsed.currency==market.currency
        for other in (MARKET_BR,pt.MARKET_PT,eu.MARKET_GB):
            if market.currency!=other.currency:
                with pytest.raises(CurrencyMismatchError):
                    parse_price(price,other)
