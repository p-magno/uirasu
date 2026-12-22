# Privacy: Tracked Link clicks

The Storefront Worker counts clicks on Tracked Links (ADR 0045, ADR 0090). This note says what it
keeps, why and for how long.

## What a click keeps

| Field | Example | Why |
| --- | --- | --- |
| Store and code of the link | `shopee`, `k3T9xQ2a` | Which link was clicked |
| Offer and Destination | an Offer id, `telegram-general` | Which channel and which deal brought the visit (ADR 0046) |
| Time | `2026-12-18T12:34:56Z` | Clicks per day; joining with commissions that arrive later |
| Country | `BR` (two-letter code from Cloudflare) | Whether visits come from the audience in Brazil |
| Referrer host | `instagram.com` (host only, at most 253 characters) | Which network sent the visit when there is no Destination tag |
| Device class | `mobile`, `desktop`, `tablet`, `bot`, `unknown` | Leaving link previews and crawlers out of the counts |

Cloudflare's special country codes are kept as unknown: `XX` (country not known) and `T1` (Tor),
like any code that is not two letters.

An old Tracked Link opens a page of the Worker before the store (ADR 0112). Opening that page records
nothing; only its button is a click. The page sends no referrer, so the referrer host of that click is
unknown.

## What it never keeps

- The IP address, in any form (not even a hash). Cloudflare handles the visitor's IP at its edge to
  deliver the response, as for any website it serves; the uirasu Worker code never reads it and
  never stores it.
- The User-Agent: only the device class read from it.
- The full referrer address, its path or its query string: only the host.
- Cookies, accounts or any identifier that follows a visitor from one click to the next.

## How long

Clicks are kept for **395 days (13 months)** (ADR 0090). A daily cleanup deletes every click older
than that.

The Tracked Links themselves (store, code, Affiliate Link, Offer, Destination) hold no visitor data.
