# 0067. Recognize Fashion Retailers and Unwrap Affiliate Redirect Destinations

- **Date:** 2026-12-15
- **Status:** Accepted
- **Amends:** ADR 0065
- **Decides:** #187

## Context

After enabling the public fashion channel, offers for shoes and clothing were still skipped even when posted by monitored deal channels:

1. `CanonicalUrl` (`src/uirasu/domain/url.py`) recognized only eight electronics and general-marketplace retailers (`amazon`, `mercado_livre`, `shopee`, `aliexpress`, `kabum`, `magalu`, `terabyte`, `pichau`). Product links on major Brazilian fashion and footwear stores (`nike.com.br`, `adidas.com.br`, `netshoes.com.br`, `centauro.com.br`, `dafiti.com.br`, `zattini.com.br`) failed `EgressUrlResolver.resolve` with `UnresolvedLinkError`.
2. In real deal posts (for example Nike Air Force 1 offers from Awin `tidd.ly` links and Netshoes offers from Rakuten LinkSynergy links), the first redirect hop returns a `Location` header pointing to an affiliate network redirect endpoint whose own `robots.txt` forbids automated visits (`awin1.com` disallows `/cread.php`; `click.linksynergy.com` disallows `/`), even though the clean store product URL is already carried in the `ued` (Awin) or `murl` (LinkSynergy) query parameter.

## Decision

1. **Recognize six Brazilian fashion and footwear retailers in `CanonicalUrl`:**
   - `nike` (`nike.com.br`): product pages `/<slug>-<6+ digits>.html` -> numeric product ID;
   - `adidas` (`adidas.com.br`): product pages `/<slug>/<6-char article code>.html` (ASCII alphanumeric containing at least one letter and one digit) -> uppercase article code;
   - `netshoes` (`netshoes.com.br`) and `zattini` (`zattini.com.br`): product pages ending in a three-segment SKU `XXX-XXXX-XXX` (ASCII alphanumeric with at least one digit) -> uppercase SKU, stripping `campaign` and `a` affiliate parameters;
   - `centauro` (`centauro.com.br`): product pages `/<slug>-<6+ digits or m-code>.html` -> lowercase product ID;
   - `dafiti` (`dafiti.com.br`): product pages `/<slug>-<6+ digits>.html` -> numeric product ID.
   Category, search, and campaign paths produce `native_id = None` and are refused as product destinations.
2. **Unwrap affiliate redirect query destinations without visiting disallowed hosts (amends ADR 0065):**
   When `EgressUrlResolver` inspects an input URL or a redirect `Location` targeting a known affiliate redirect wrapper (`awin1.com/cread.php` -> `ued`, `click.linksynergy.com/deeplink` -> `murl`), it reads that query parameter and accepts it **only** when the embedded URL is an `http`/`https` product link of a recognized retailer (`native_id is not None`). Neither the affiliate redirect host nor the store page is requested. When the embedded parameter is missing, invalid, or points to a non-product or unrecognized host, the resolver does not unwrap it and normal gateway checks (`robots.txt`, SSRF, `UnresolvedLinkError`) apply.

**User rationale:** Unblock fashion and footwear offers (such as sneakers from Nike, Netshoes, and Centauro) right away while strictly respecting `robots.txt` on affiliate networks and stores instead of waiting for individual affiliate API approvals.

## Considered Options

- **Keep skipping `tidd.ly` / LinkSynergy links until official affiliate APIs (#40, #41) are approved:** avoids redirect-parameter handling, but drops real Nike, Netshoes, and Centauro deals indefinitely while accounts await approval.
- **Recognize only existing general marketplaces (Amazon, Shopee, Mercado Livre):** leaves dedicated footwear stores out of the fashion channel and misses the majority of sneaker deals.
- **Accept arbitrary `ued`/`murl` destinations without requiring a recognized product link:** would allow non-product pages, unknown third-party affiliate links, or unsafe URLs to bypass validation.

## Consequences

- Short links from `tidd.ly` and channel shorteners pointing to Awin or Rakuten LinkSynergy product URLs resolve in a single request to the shortener, with zero requests to `awin1.com`, `click.linksynergy.com`, or the retailer storefront.
- `awin1.com` and `click.linksynergy.com` remain non-destination hosts; `CanonicalUrl.parse` strips store-level affiliate parameters (`campaign`, `a`, `utm_*`, etc.) from the unwrapped product URL.
- If an affiliate network changes its redirect parameter name, affected links safely fall back to being skipped until updated.
