# Storefront Worker

Cloudflare Worker with D1 for the Storefront and the Tracked Links (ADR 0045, ADR 0055, ADR 0060).
It starts on `workers.dev` (ADR 0057). Code format, click fields and the redirect allowlist are
decided in ADR 0090, and the signed push of Offers in ADR 0110; what a click keeps is in `docs/privacy.md`.

## Routes

| Route                            | What it does                                                                                                                                                                 | Issue      |
| -------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------- |
| `GET /<store>/<code>`            | Records the click (link, Offer, Destination, time) and redirects with HTTP 302 to the stored Affiliate Link. Unknown codes, and links outside the store's hosts, answer 404. | #140       |
| the same, for an old link        | Opens a page with the original product, the notice that the price may have changed, and up to six current options of the same niche (ADR 0112). Records nothing.             | #141       |
| `GET /<store>/<code>?go=1`       | The button of that page: records the click and redirects, whatever the age of the link.                                                                                      | #141       |
| Storefront and link-in-bio pages | Not yet                                                                                                                                                                      | #141       |
| Daily cron (06:00 UTC)           | Deletes clicks older than 395 days (`CLICK_RETENTION_DAYS`, ADR 0090) and push nonces that can no longer be replayed (ADR 0110)                                              | #140, #142 |
| `POST /api/offers`               | Takes the whole Offer the engine pushes, signed, and keeps its newest revision (ADR 0110). Only the page of an old Tracked Link shows pushed Offers.                         | #142       |

No store goes through Tracked Links yet: `src/tracked-links/stores.ts` lists a store only after its
affiliate program's linking rules are read.

A link is old when `TRACKED_LINK_PERIOD_DAYS` whole days (1 to 365, in `vars` of `wrangler.jsonc`) have
passed since the Worker first stored it; an edit of the Offer does not restart the count. A missing or
invalid value counts as 7 and writes `tracked_link_period_invalid` to the log.

## Push of Offers

The body is `schemas/storefront-push/v1.schema.json`; `schemas/storefront-push/examples/` has valid
and invalid bodies and signature vectors that both halves test against. Three headers sign it:

| Header               | Value                                                                  |
| -------------------- | ---------------------------------------------------------------------- |
| `X-Uirasu-Timestamp` | Unix seconds, at most 300 s away from the Worker's clock               |
| `X-Uirasu-Nonce`     | 32 lowercase hexadecimal digits, used once                             |
| `X-Uirasu-Signature` | `v1=` and the HMAC-SHA256, in lowercase hexadecimal, of the text below |

```text
v1\nPOST\n/api/offers\n<timestamp>\n<nonce>\n<lowercase hex SHA-256 of the raw body>
```

| Status | Body                                               | When                                                                                     |
| ------ | -------------------------------------------------- | ---------------------------------------------------------------------------------------- |
| 200    | `{"status":"applied","revision":n}`                | The revision is newer than the stored one                                                |
| 200    | `{"status":"stale","revision":n}`                  | The stored revision `n` is the same or newer; nothing changes                            |
| 400    | `{"error":"invalid_body"}`                         | Not JSON, or not the contract; the log names the field                                   |
| 401    | `{"error":"unauthorized"}`                         | Any problem with the signature headers; the reason goes only to the log                  |
| 405    | `{"error":"method_not_allowed"}`                   | Anything but `POST`                                                                      |
| 409    | `{"error":"replayed"}` or `{"error":"code_taken"}` | The nonce was already used; or the Tracked Link code belongs to another Offer            |
| 413    | `{"error":"too_large"}`                            | More than 256 KiB                                                                        |
| 415    | `{"error":"unsupported_media_type"}`               | Not `application/json`                                                                   |
| 503    | `{"error":"unavailable"}`                          | The database failed (`Retry-After: 60`), or the secret is missing or under 32 characters |

The body is at most 256 KiB of UTF-8. The sender writes text outside ASCII as it is, not as `\u` escapes
(in Python, `ensure_ascii=False`), which take up to three times as many bytes.

A retry of the same push needs a new timestamp, nonce and signature; the same revision then answers
`stale`, which means that it is already stored.

### Setting the secret (owner, at the first deploy)

The Worker answers 503 to every push until `PUSH_SECRET` exists. Generate at least 32 random
characters, keep the same value in the private deployment of the engine (ADR 0001), and never write
it in this repository:

```sh
npx wrangler d1 migrations apply uirasu --remote   # creates the tables
npx wrangler secret put PUSH_SECRET                # asks for the value; paste it at the prompt
```

After the first deploy, check once that a repeated request is recognised: send the same signed request
twice, with the same timestamp, nonce and signature, within five minutes. Use a real Offer: what
is pushed stays stored. The first must answer 200 and
the second 409 `{"error":"replayed"}`. The Worker tells a repeated nonce from a database failure by the
text of the D1 error, which the tests see only on the local D1. If the second answers 503 instead,
nothing was written and no Offer is at risk, but the Worker does not recognise the remote error text.

The address of the Worker is part of each publication id the engine stores, so after a change of address
the edits of older Offers still go to the old one. Keep the old address answering: Cloudflare serves
`workers.dev` and an own domain at the same time. If it stops, or answers 404 or a redirect, expect those
edits to fail, which stops the engine's runner.

For `npm run dev`, put an invented value in `worker/.dev.vars` (`PUSH_SECRET=...`), which Git ignores.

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
