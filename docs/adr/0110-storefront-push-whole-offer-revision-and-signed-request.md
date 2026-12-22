# 0110. Storefront Push: Whole Offer with a Revision, in a Signed Request

- **Date:** 2026-12-22
- **Status:** Accepted
- **Decides:** the Worker half of #142
- **Relates to:** ADR 0001, ADR 0045, ADR 0055, ADR 0072, ADR 0090, ADR 0091, ADR 0099

## Context

ADR 0045 has the engine push Offers to the Storefront Worker through an authenticated endpoint, and
ADR 0090 has it push the Tracked Links ready. How a push looks, and how the Worker knows who sent it,
were left open. The endpoint is public on the internet, a retry can arrive after a newer edit
(Two-Phase Publication, ADR 0036), and a copied request can be sent again. The two halves are written
in two languages, so the contract has to be a published file.

## Decision

1. **The whole Offer, to one address, with a revision number.** Every publication and every edit is
   `POST /api/offers` with the complete Offer. The Worker applies it only when its `revision` is
   greater than the stored one; otherwise it answers `stale` and changes nothing, the Tracked Link
   included. A late message never overwrites a newer one.
2. **A signature with the time and a single-use number.** Each request carries a timestamp, a random
   nonce and an HMAC-SHA256 over the method, the path, both of them and the hash of the raw body,
   with a secret that only the engine and the Worker hold. The Worker accepts a timestamp at most 300
   seconds away from its clock and refuses a nonce it has already seen.
3. **No signal for an ended Offer, for now.** The owner suspended it: there is no endpoint, field,
   column or notice for it, and no removal. The criterion "Ended Offer triggers a removal" of #142 is
   out of this decision, and so is that part of ADR 0045 until the owner takes it up again.
4. **The contract is published** in `schemas/storefront-push/v1.schema.json`, with valid and invalid
   examples and signature vectors that both halves test against. As in ADR 0091, unknown fields are
   accepted so that a 1.x version can add optional ones; a breaking change bumps the major version.

**User rationale:** The owner chose this option on 2026-12-22; no reason was recorded.

## Considered Options

- **What a push carries:**
  - *Whole Offer with a revision (chosen):* one kind of message, safe to repeat and to receive out of
    order; it sends again the parts that did not change.
  - *Separate create, update and remove calls:* smaller messages, but an update that arrives before
    its creation, or twice, needs its own rule.
  - *A full snapshot of the page:* the Storefront always equals what the engine sees, but every edit
    sends everything, and one bad snapshot empties the page.
- **How the Worker knows the sender:**
  - *Plain bearer secret:* the simplest, but the secret travels in every request, and one copied
    request is enough to send anything.
  - *HMAC alone:* the secret never travels and the body cannot be changed, but a copied request can be
    sent again.
  - *HMAC with the time and a single-use number (chosen):* a copied request is also useless; it costs
    a table of used numbers and clocks that agree within five minutes.
  - *Mutual TLS or Cloudflare Access:* the check happens before the Worker, but it needs certificates
    or an Access configuration in the account, and Cloudflare's mutual TLS needs an own domain, which
    ADR 0057 postpones.

## Details settled during implementation

These were not put to the owner as choices. They are cheap to change until the first deploy and are
under the owner's review in the pull request:

- A Tracked Link code that already belongs to another Offer answers 409 `{"error":"code_taken"}` and
  undoes the whole push, so the engine can draw another code. A stale push answers `stale` before
  that.
- Refusals are `{"error":"<word>"}`. Every 401 is identical and both causes of 503 say `unavailable`;
  the cause goes only to the log, without the secret, the signature or the body.
- The body is at most 256 KiB. The longest message of the Publisher port with 20 warnings and 20 details,
  in characters of 4 bytes, takes about 190 KiB. The sender writes text outside ASCII as UTF-8, not as
  `\u` escapes, which take up to three times as many bytes. The number of warnings and details has no
  limit of its own.
- The schema and the Worker accept exactly the same links and times, because the Worker uses the
  patterns of the schema and a test compares them. A link needs a named host and carries no credentials.
  A leap second (`:60`), which RFC 3339 allows, is refused on both sides.
- `kind` accepts `promotion`, `possible_price_bug`, `coupon` and `perk`. A `resale_opportunity` or a
  `watch_match` belongs to a person and answers 400, so a wrong Routing Rule cannot make it public.

## Consequences

- The nonce, the Tracked Link and the Offer go to D1 in one transaction. Two copies of a request that
  arrive together cannot both pass, and a failure leaves nothing half-written.
- A timestamp up to 300 seconds in the future is accepted, so a request can be replayed for up to 600
  seconds after it arrives. Counted from its signed timestamp, a nonce must live 300 seconds; the
  Worker keeps it 600, a margin for requests in flight, and the daily cleanup deletes it after that.
- Checking the signature needs no database, so a request without the secret never writes to D1.
- A retry needs a new nonce. If the first attempt did arrive, the retry answers `stale` with the same
  revision, which the engine reads as delivered.
- A leaked secret lets someone publish Offers until it is changed, but not redirect visitors: the
  allowlist in the Worker code (ADR 0090) is still the only authority for redirects.
- A code of an earlier revision keeps the Affiliate Link it last received, so posts already published
  keep working.
- Without a removal, pushed Offers stay in D1. No route shows them until the pages of #141 exist.
- The engine half of #142 (the `StorefrontPublisher`, the revision numbers and the codes) follows this
  contract in its own pull request.
