# 0090. Tracked Link Code, Click Record and Redirect Allowlist

- **Date:** 2026-12-18
- **Status:** Accepted
- **Decides:** part of #140
- **Relates to:** ADR 0045, ADR 0055, ADR 0057, ADR 0060, ADR 0061, ADR 0064

## Context

ADR 0045 puts Tracked Links (`/<store>/<code>`) on a Cloudflare Worker with D1, ADR 0055 writes the
Worker in TypeScript and ADR 0060 keeps it in `worker/`. Three choices were left open: how the code
is made, what a click keeps, and what stops the Worker from sending a visitor to an arbitrary URL.
The owner decided them on 2026-12-18.

## Decision

1. **Code:** the engine draws 8 random letters and digits (`[A-Za-z0-9]{8}`) and pushes the link
   ready to the Worker. Store slugs are lowercase words joined by hyphens, up to 32 characters. Any
   other path is not a Tracked Link.
2. **Click record:** which link (store and code), Offer, Destination and the time, plus three
   minimal fields and **never the IP address**:
   - the country as the two-character code Cloudflare already gives;
   - the referrer's host only (such as `instagram.com`), never the full address or its query;
   - a device class (`mobile`, `desktop`, `tablet`, `bot` or `unknown`) read from the User-Agent,
     which is not stored.

   Because this is browsing data, `docs/privacy.md` states what is kept, why and for how long, and
   a daily cleanup deletes clicks past the retention period.
3. **Redirect allowlist in the Worker code:** a stored Affiliate Link is followed only when it is
   `https`, carries no credentials or port, and its host is one of the store's hosts listed in
   `worker/src/tracked-links/stores.ts`. The list starts empty: a store enters in a pull request
   that cites the reading of its program's linking rules (ADR 0045); Amazon stays out (ADR 0064).
   Anything else answers 404.
4. **Click retention:** clicks are kept for 395 days (13 months), then the daily cleanup deletes
   them.

**User rationale:** A random code made by the engine arrives ready with the post and gives nobody a way to
count the links or guess the next one. Country, referring site and device are enough to see which
channel works and to leave bots out, without keeping the IP address. The fixed list of hosts stops the
Worker from sending a visitor anywhere else, even if the push secret leaks. Thirteen months of clicks
allow a comparison with the same month of the year before.

## Considered Options

- **Code:** a sequence number made by the Worker (shorter, but anyone can count the links and try
  the neighbours, and the engine must ask the Worker before publishing); a hash of Offer and
  Destination (the same link without storage in the engine, but rare collisions and no way to
  change one Offer's link).
- **Click record:** only link, Offer, Destination and time (no browsing data, but no way to tell
  bots, countries or referring sites apart); the fields above plus the IP address or its hash to
  drop repeated clicks (more precise, but personal data that needs a privacy policy and more care).
- **Retention:** no other period was put to the owner; 395 days was proposed in #140 and accepted.
- **Allowlist:** trust the authenticated push and only require `https` (less code, but a leaked
  secret turns the Worker into an open redirect); a host list in a D1 table changed by the push
  (no pull request per store, but the protection goes with the push secret).

## Consequences

- The engine side (#142) generates the codes and pushes the links; the push endpoint and its
  secret come with #142.
- Link previews (Telegram, WhatsApp) and crawlers are counted but marked `bot`, so reports can
  leave them out.
- Until a store is listed, every Tracked Link answers 404: no store's links go through the Worker
  before its rules are read.
- A click older than 395 days is gone: reports and the learned Offer Score (ADR 0048) work on at
  most 13 months of clicks.
