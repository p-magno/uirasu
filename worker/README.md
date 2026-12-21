# Storefront Worker

Cloudflare Worker with D1 for the Storefront and the Tracked Links (ADR 0045, ADR 0055, ADR 0060).
It starts on `workers.dev` (ADR 0057). Code format, click fields and the redirect allowlist are
decided in ADR 0090; what a click keeps is in `docs/privacy.md`.

## Routes

| Route                                            | What it does                                                                                                                                                                 | Issue |
| ------------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----- |
| `GET /<store>/<code>`                            | Records the click (link, Offer, Destination, time) and redirects with HTTP 302 to the stored Affiliate Link. Unknown codes, and links outside the store's hosts, answer 404. | #140  |
| Storefront and link-in-bio pages                 | Not yet                                                                                                                                                                      | #141  |
| Daily cron (06:00 UTC)                           | Deletes clicks older than 395 days (`CLICK_RETENTION_DAYS`, ADR 0090)                                                                                                        | #140  |
| Authenticated push of Offers, links and removals | Not yet                                                                                                                                                                      | #142  |

No store goes through Tracked Links yet: `src/tracked-links/stores.ts` lists a store only after its
affiliate program's linking rules are read.

## Local work

Everything runs locally on Miniflare; nothing here logs in to Cloudflare or deploys.

```sh
npm ci
npm test            # unit tests (Node) and Worker tests (local Workers runtime, local D1)
npm run coverage    # same, with LCOV coverage in coverage/
npm run mutation    # StrykerJS on src/ except the entry point (floor 70%)
npm run lint && npm run format:check && npm run typecheck
npm run dev         # wrangler dev --local
```

The D1 schema lives in `migrations/`; tests apply it to an empty local database before each test.
