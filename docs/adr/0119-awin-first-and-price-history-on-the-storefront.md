# 0119. Start with Awin, Price History, and Alerts on the Storefront

- **Date:** 2027-01-01
- **Status:** Accepted
- **Relates to:** ADR 0003, ADR 0007, ADR 0010, ADR 0040, ADR 0062, ADR 0065, ADR 0067, ADR 0103

## Context

On 2027-01-01, the owner evaluated which retailers tracked by PC Build Wizard (14 Brazilian hardware
and tech stores) fit Uirasu under ADR 0003 (permitted sources only; no scraping of blocked
storefronts) and what product direction to follow for hardware price comparison.

At that check:

- Four of the 14 stores — **KaBuM!**, **Gigantec**, **Shop Samsung**, and **Motorola** — operate
  official affiliate programs on **Awin** with official APIs/feeds and barcode (GTIN/EAN) support
  for cross-store product unification (ADR 0007).
- `CanonicalUrl` (`src/uirasu/domain/url.py`) already recognized KaBuM! but did not yet recognize
  Gigantec (`gigantec.com.br`), Shop Samsung (`shop.samsung.com/br/<slug>/p`), or Motorola
  (`motorola.com.br/<slug>/p`), so links to those three stores — including unwrapped
  `awin1.com/cread.php?ued=...` redirects (ADR 0067) — could not resolve to a native product key.
- Uirasu already stores price history (`price_observations`) and personal target-price alerts
  (`SubscriberWatch`), while no PC-compatibility catalog or build wizard exists.

## Decision

The owner decided on 2027-01-01 to adopt **Scenario 1 (Awin first, storefront price history and
alerts)**:

1. **Integrate Awin first** (`#41` for the Awin `Source`, followed by `#46` for the Awin
   `Affiliator`) so KaBuM!, Gigantec, Shop Samsung, and Motorola enter through official channels
   with GS1 barcodes (GTIN/EAN) feeding `ProductKey` (ADR 0007).
2. **Recognize Gigantec, Shop Samsung, and Motorola** in `CanonicalUrl` (`domain/url.py`), coupon
   store aliases (`domain/coupon.py`), and store display names (`formatting/formatter.py`) so both
   Awin links and monitored channel links resolve without visiting blocked storefronts (ADR 0065,
   ADR 0067).
3. **Keep Uirasu focused on price history, personal target-price alerts, and GTIN-based cross-store
   comparison on the Storefront** (`#141`, `#142`, `#203`), without building a PC-part
   compatibility catalog or a PC build wizard and without scraping blocked retailers (ADR 0003).
4. **Configuration follows ADR 0040:** the Awin plugin reads its own validated `awin.toml` pointed to
   by `UIRASU_AWIN`, starts disabled (`enabled = false`), and reads its API token only from
   `AWIN_API_TOKEN` or a mode-`0600` file named by `AWIN_API_TOKEN_FILE`.

**User rationale:** "vamos começar com essa Awin, concordo com o histórico de preço e alerta na
vitrine" ("let us start with Awin; I agree with price history and alerts on the storefront").

## Considered Options

- **Scenario 0 — Telegram channels and chat alerts only (no storefront history or comparison):**
  zero extra storefront work, but visitors cannot see price history or compare stores and the
  storefront gains no organic search presence.
- **Scenario 1 — Awin first + storefront price history, alerts, and GTIN comparison (chosen):**
  reuses Uirasu's existing price history and `SubscriberWatch` engine across all niches while
  bringing four major hardware/tech retailers in through one official integration.
- **Scenario 2 — Curated hardware catalog linking native store IDs manually:** enables cross-store
  comparison even for Telegram-only stores without GTIN, but adds ongoing editorial curation.
- **Scenario 3 — Full PC build wizard with compatibility rules:** turns Uirasu into a separate
  hardware-only product with heavy catalog and compatibility maintenance.

## Open Decisions Left for Follow-Up

Two technical decisions for the Awin `Source` adapter (`#41`) are intentionally left open for the
owner before implementing the HTTP adapter itself:

1. **Which official Awin interface to read first** (verified on 2027-01-01 at `help.awin.com`):
   - Awin Public API — List Products (`GET /public/v1/publishers/{publisherId}/products`,
     <https://help.awin.com/apidocs/search-products>);
   - Retrieve Offers API (`POST /publisher/{publisherId}/promotions`,
     <https://help.awin.com/apidocs/promotions>);
   - Enhanced Product Feed JSONL (`GET /publishers/{publisherId}/awinfeeds/download/...`,
     <https://help.awin.com/apidocs/retail-publisher-productapidocumentation-1>);
   - Legacy Product Data Feed CSV (`productdata.awin.com`,
     <https://help.awin.com/developers/docs/downloading-a-list-of-your-product-feeds>).
2. **How the Awin API meets `EgressHttpGateway`'s `robots.txt` check** (left open by ADR 0062 and
   scoped to the LLM runner in ADR 0103).

## Consequences

- `RawOffer` accepts an optional `gtin` string, passed by `OfferNormalizer` to
  `resolve_product_key`, so any official retail `Source` can unify identical physical products
  across stores while invalid or restricted barcodes safely fall back to `native:` or `title:`.
- `CanonicalUrl` recognizes Gigantec, Shop Samsung, and Motorola product URLs and unwraps Awin
  `cread.php?ued=...` links pointing to them with zero network requests.
- `src/uirasu/config/awin.py` validates `awin.toml` (disabled by default) and enforces strict
  environment/mode-`0600` token loading ahead of the Awin HTTP adapter.
