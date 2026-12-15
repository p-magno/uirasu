# 0070. Coupons as Their Own Type, Published Only With Their Facts

- **Date:** 2026-12-15
- **Status:** Accepted
- **Decides:** #192
- **Relates to:** ADR 0006 (self-referral guard), ADR 0036 (Phase 2 edits), ADR 0044 (only facts), ADR 0061 and ADR 0064 (untagged stores)

## Context

About 10% of the posts of the monitored channels are coupon-only posts with no product: 3,822 in the 30 days to
15/12/2026 (Mercado Livre 1,474, Shopee 853, KaBuM 719, Magalu 343, Amazon 287). They carry 1,409 distinct codes (about
47 a day); 88% of the codes appear on one day only, 12% come back on later days. Half of the posts have no code to type:
the coupon is claimed through the post's link (mostly Shopee). Channels almost never say that a coupon ended (2 posts in
30 days).

An Offer needs a product and a price, so a coupon cannot be an Offer without showing the discount as if it were the
price. The channels also post their own announcements (raffles on Discord, VIP group invitations) that must never be
republished, and every link in these posts is another affiliate's link.

## Decision

1. **A Coupon is its own domain type**, recognized by the engine (not by the private collector) from the text a Source
   delivers through a new Source event. Its facts are the store, the code, the discount, the minimum purchase and, when
   the post says it, the validity. A post without a recognized store, a code **and** a discount is not a Coupon and is
   never published: raffles, invitations and channel announcements fall out by construction. Nothing of the channel's
   text is copied; the message is the engine's own, built from the facts (ADR 0044).
2. **The link is the store's own coupon page, without affiliate**, or the owner's affiliate link when there is a
   program for that store. The link in the source post is never used (ADR 0006). A coupon that only works through the
   source's link (no public page and no code) is not published.
3. **When a Coupon ends, its message is edited to "ended"**, reusing the Phase 2 edit of Offers (ADR 0036): when the
   source says so (edited post or comment) and when the validity written in the post has passed, checked by the engine's
   clock.
4. **One publication per validity:** the same code of the same store is published once while it is not ended; without
   a written validity it counts for 24 hours, after which it may be published again. The state lives in the engine's
   SQLite state file.

**User rationale:** the coupon channel must carry real coupons only, never a channel's own announcements (raffles,
Discord, VIP groups) and never another affiliate's link; reading the coupon in the public engine keeps that rule in one
tested place for every Source; a link to the store's coupon page takes people to where the coupon is claimed without
paying anyone's commission; since channels almost never announce an ended coupon, the message also expires by its
written validity; and a coupon that comes back the next day, still valid, should reach whoever missed it without the
same code repeating all day.

## Considered Options

- **Coupon as a store "Offer" (title "Coupon …", niche store campaigns):** almost only the collector changes, but the
  discount shows as the price, the code and the minimum are loose text, and coupons would mix with the price history.
- **Keep coupons out:** no risk, but the coupon channel stays almost empty and 10% of the posts are lost.
- **Read coupons in the private collector:** close to the channels' formats, but the raffle-and-invitation filter would
  stay out of the engine's tests and sabotage cases, and only Telegram would get coupons.
- **Code only, no link:** no link risk, but coupons without a code (half) never go out.
- **Only stores with the owner's affiliate link:** each coupon could pay, but Amazon and Mercado Livre are untagged for
  now, so almost nothing would go out.
- **Delete the message when it ends:** the channel shows live coupons only, but a message that disappears looks like an
  error and cannot be brought back.
- **Never repeat a code / the Offers' 6-hour window:** the first hides codes stores reuse every month (MELIMAIS); the
  second repeats the same coupon several times a day.

## Consequences

- The Source contract gains an event (amends the ports, needs a contract test); the private collector sends coupon
  posts' text through it.
- Real coupon formats of Brazilian channels appear in the public tests, without channel names.
- Shopee coupons claimable only through a link wait for an official API (no public page for each coupon).
- The engine needs a clock task to expire coupons by validity.
