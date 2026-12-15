# 0071. Coupon Event, Storage, Routing and Clock

- **Date:** 2026-12-15
- **Status:** Accepted
- **Amends:** ADR 0070
- **Decides:** #192

## Context

ADR 0070 makes a Coupon its own type, recognized by the engine from a Source's text and published only with its facts.
It left open how the text reaches the engine, how a source's "it ended" arrives, where the stores' coupon pages live,
how a Coupon is routed and stored, who checks written validities, what to do with a post that lists several coupons,
and whether a capped percentage keeps its cap.

## Decision

1. **Event:** a new Source event `PostText(source, post_id, posted_at, text)` carries **only the text** of every post
   that did not become an Offer. The post's links never reach the engine, so another affiliate's link cannot leak.
2. **Ended by the source:** when a post is edited, the Source sends the same `PostText` again with the same `post_id`;
   the engine reads it again, and an end signal ("esgotado", "expirado") or a code that disappeared ends the Coupon.
   Comments (`NewComments`) are read for the same signals. An end signal ends the codes named on
   its line; an edited post that says it ended without naming a code ends all its Coupons, and a
   comment that names none ends the post's Coupon only when the post has one. A post that already
   says it ended when it first arrives is not published, nor is a Coupon whose written validity has
   passed (a written hour earlier than the post's hour is the next day).
3. **Stores and coupon pages live in the domain code** (`domain/coupon.py`): the store aliases ("Mercado Livre",
   "Magalu") and each store's coupon page. A store **without a coupon page** (iFood) is published **with the code only,
   without a link**. The owner approves the list of pages before it ships.
4. **Routing:** a new `AlertKind.COUPON`; a `routing.toml` rule with `classification = "coupon"` sends it to the coupon
   channel, through the same Router (single-channel stores and personal Destinations keep their rules).
5. **Storage:** tables of their own, `coupons` (store, code, discount, minimum, cap, validity, first seen, ended) and
   `coupon_publications` (where each Coupon was published), in migration `0004`. "Once per validity" and "which ones
   expired" are queries on `(store, code)`.
6. **Clock:** the runner starts a task that every **10 minutes** (fixed in code) asks the engine to end the Coupons whose
   validity passed (24 hours after first seen when the post wrote none).
7. **One message per Coupon**, so "once per code" and "ended" work coupon by coupon.
8. **A capped percentage keeps its cap** ("15% OFF acima de R$ 150, limite R$ 50"): an optional field of the discount.

**User rationale:** the post's links must never reach the engine, because another affiliate's link must never be
published; the end of a coupon is recognized in the public engine, tested and sabotaged, for the same reason the coupon
itself is; the store table is tested with the code and works for anyone running Uirasu, and a coupon of a store without
a page is still useful with its code alone; the coupon channel stays a configuration choice on the router everyone
already uses; one row per coupon turns "once per validity" and "expired" into simple queries, even when five channels
post the same code; an expired coupon must not look valid for long, even at night when channels are quiet; each coupon
must be findable and endable on its own; and "15% OFF" without its cap promises more than the store gives.

## Considered Options

- Event with the post's links, or an optional text in `SourcePost` (rejected: leaks links / changes a working event).
- A `PostEnded` event from the collector, or comments only (rejected: end detection out of the public tests / misses
  edited posts).
- An optional `coupons.toml`, or names in code and pages in a file (rejected: a loader for a few stores, two places to
  keep); coupons without a page not published (rejected: loses useful codes).
- A `[coupons]` section outside the Router, or Promotion with the store campaigns niche (rejected: a second routing path /
  coupons mixed with promotions).
- Publications in the current post-bound table, or JSON in a column (rejected: a post needs an Offer; no query on
  validity).
- Configurable interval, or checking on every event (rejected: one more key / expired coupons stay hours at night).
- One message with the list (rejected: ending one coupon edits the whole list).
- Dropping the cap (rejected: misleading).

## Consequences

- The link is the store's coupon page without affiliate for now: no store with a coupon page has an
  affiliate program in use (Mercado Livre is untagged, ADR 0061), so the owner's affiliate link on
  coupon pages comes with the first such program.
- A Coupon is saved after its first delivery, so a publication that fails never blocks it.

- The Source contract gains `PostText`; Sources that never send it keep working.
- The runner gets its first periodic task, cancelled with the Source.
- A coupon whose message is edited to "ended" by the clock may still work at the store if the post's validity was
  conservative; the message says when it was seen.
