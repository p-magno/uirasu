# Privacy: Tracked Link clicks

The Storefront Worker counts clicks on Tracked Links (ADR 0045, ADR 0090). This note says what it
keeps, why and for how long.

## What a click keeps

| Field | Example | Why |
| --- | --- | --- |
| Store and code of the link | `shopee`, `k3T9xQ2a` | Which link was clicked |
| Offer and Destination | an Offer id, `telegram-general` | Which channel and which deal brought the visit (ADR 0046) |
| Time | `2026-12-18T12:34:56Z` | Clicks per day; joining with commissions that arrive later |
| Country | `BR` (two-character code from Cloudflare) | Whether visits come from the audience in Brazil |
| Referrer host | `instagram.com` (host only) | Which network sent the visit when there is no Destination tag |
| Device class | `mobile`, `desktop`, `tablet`, `bot`, `unknown` | Leaving link previews and crawlers out of the counts |

## What it never keeps

- The IP address, in any form (not even a hash).
- The User-Agent: only the device class read from it.
- The full referrer address, its path or its query string: only the host.
- Cookies, accounts or any identifier that follows a visitor from one click to the next.

## How long

Clicks are deleted by a daily cleanup once they are older than the retention period.
**Proposed: 395 days (13 months)**, long enough to compare a month with the same month of the year
before and to join clicks with commissions that arrive 30 to 60 days after the sale (ADR 0046).
This period waits for the owner's decision before the Worker is deployed.

The Tracked Links themselves (store, code, Affiliate Link, Offer, Destination) hold no visitor data.
