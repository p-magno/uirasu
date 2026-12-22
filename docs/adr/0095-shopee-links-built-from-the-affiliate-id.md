# 0095. Shopee Affiliate Links Built from the Affiliate Id Now, the Official API Later

- **Date:** 2026-12-21
- **Status:** Accepted
- **Amends:** ADR 0035 (the port receives the Destination and may answer with no link)
- **Decides:** part of #46 and #136
- **Relates to:** ADR 0006, ADR 0046, ADR 0063, ADR 0065, ADR 0090

## Context

Shopee Offers are a large part of what the engine publishes, and they go out without the owner's
affiliate tag. Shopee documents two ways to tag a link: its affiliate API, which has to be activated
for the account, and a redirect address that needs only the affiliate id
(`s.shopee.com.br/an_redir`, Help Center article 173243, read on 2026-12-21). The same article gives
a `sub_id` of five hyphen-separated parts that the reports can split sales by.

## Decision

1. **Now:** the `shopee` Affiliator builds the link from the affiliate id:
   `https://s.shopee.com.br/an_redir?origin_link=<percent-encoded Canonical URL>&affiliate_id=<id>&sub_id=<tag>----`.
2. **Later:** an Affiliator over Shopee's official affiliate API replaces it behind the same port.
3. **One Attribution Tag per channel:** `attribution_tag` in each destination of `routing.toml`
   (lowercase letters and digits, up to 50, no hyphen, never repeated) is the first part of `sub_id`.
4. It is **off by default**: the id comes from the `SHOPEE_AFFILIATE_ID` environment variable, and
   without it the output is the same as before. A malformed id, or a third-party destination without
   a tag while the id is set, stops the load.
5. Only product pages of `shopee.com.br` are tagged. The link is text: the engine never opens it,
   and adds no shortener or redirect of its own on top of it.

**User rationale:** It starts earning commission right away, with only the affiliate id and no API
activation or secret, shows which channel sells, and leaves the official API to take its place later
without changing the engine.

## Considered Options

- **Wait for the official API:** richer (short links, product data, reports), but every Shopee Offer
  goes out untagged until the activation.
- **One tag for every channel:** nothing to configure per destination, but the reports cannot say
  which channel sold.

## Consequences

- `Affiliator.affiliate(url, destination)` returns `AffiliateLink | None`: the Destination carries
  the tag, and `None` leaves another store's link as it was.
- Deduplication, price history and the Product Key keep using the Canonical URL.
- The runner loads one Affiliator (`--affiliator shopee`); tagging a second program at the same time
  needs a later decision.
- Shopee links must not enter the Tracked Link redirect allowlist (ADR 0090): the program forbids
  altering its links or redirecting a click without the visitor's action.
- Anything that opens a published link by itself, such as a link preview built by a messaging
  service, requests an address that carries the id. A Publisher that builds previews has to weigh
  this against the program's click rules.
- The id format (digits) and a `sub_id` with four empty parts follow the article's examples; the
  article states no rule for either, so the owner checks them in the program's reports.
