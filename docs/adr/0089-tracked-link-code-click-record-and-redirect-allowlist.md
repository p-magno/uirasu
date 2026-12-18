# 0089. Tracked Link Code, Click Record and Redirect Allowlist

- **Date:** 2026-12-18
- **Status:** Proposed (awaiting the owner's decision)
- **Decides:** part of #140
- **Relates to:** ADR 0045, ADR 0055, ADR 0057, ADR 0060, ADR 0061, ADR 0064

## Context

ADR 0045 puts Tracked Links (`/<store>/<code>`) on a Cloudflare Worker with D1, ADR 0055 writes the
Worker in TypeScript and ADR 0060 keeps it in `worker/`. Three choices were not settled: how the
code is made, what a click keeps, and what stops the Worker from sending a visitor to an arbitrary
URL. #140 implements the options below; they stay **proposed** until the owner confirms them, and
nothing is deployed before that.

## Proposed Decision

1. **Code:** the engine draws 8 random letters and digits (`[A-Za-z0-9]{8}`, about 2.2 × 10¹⁴
   codes) and pushes the link ready to the Worker. Store slugs are lowercase words joined by
   hyphens, up to 32 characters. Any other path is not a Tracked Link.
2. **Click record:** only what ADR 0045 asks: which link (store and code), Offer, Destination and
   the time. No IP address, user agent or referrer. Tables `tracked_links` (key `store`, `code`)
   and `clicks` in `worker/migrations/0001_tracked_links.sql`. A `HEAD` request redirects without
   counting; a failed click record still redirects.
3. **Redirect allowlist in the Worker code:** a stored Affiliate Link is followed only when it is
   `https`, carries no credentials or port, and its host is one of the store's hosts listed in
   `worker/src/tracked-links/stores.ts`. The list starts empty: a store enters in a pull request
   that cites the reading of its program's linking rules (ADR 0045, FR-003). Anything else answers
   404.

## Considered Options

- **Code:** a sequence number made by the Worker (shorter, but anyone can count links and try the
  neighbours, and the engine must ask the Worker before publishing); a hash of Offer and
  Destination (the same link without storage in the engine, but rare collisions and no way to
  change one Offer's link).
- **Click record:** add country, referrer and device type (more analysis for tangara and the
  dashboard, but browsing data that needs a privacy note); add the IP or its hash to drop repeated
  clicks (more precise, but personal data with a privacy policy and a deletion period).
- **Allowlist:** trust the authenticated push and only require `https` (less code, but a leaked
  secret turns the Worker into an open redirect); a host list in a D1 table changed by the push
  (no pull request per store, but the protection goes with the push secret).

## Consequences

- The engine side (#142) generates the codes and pushes the links; the push endpoint and its
  secret come with #142.
- Link previews that fetch with `GET` (such as Telegram's) count as clicks; telling bots apart
  would need option 2's extra fields.
- Until a store is listed, every Tracked Link answers 404, so no store's links can go through the
  Worker before its rules are read.
