# 0109. The Public Title Carries Only Product, Brand, and Model

- **Date:** 2026-12-22
- **Status:** Accepted
- **Amends:** ADR 0044 (item 2, what "product" means in a republished Offer)
- **Relates to:** ADR 0001, ADR 0006, ADR 0033, ADR 0070, ADR 0071

## Context

ADR 0044 lets monitored Telegram channels reach `third_party` Destinations with facts only. The
engine writes every phrase of a message except one: the title, which it receives from the Source in
`RawOffer.title`. In a channel, the product name often sits in the same sentence as the author's own
wording, so a Source that hands over the first line of a post would republish that wording.

The engine cannot tell the two apart: a title is one text, and nothing in it says who wrote it.

## Decision

1. **Title policy.** The public title of an Offer is, in this order:
   1. the product name from a verified catalogue, when there is one;
   2. otherwise only the product, brand, and model taken from the text, when that is safe;
   3. when in doubt, none: the Offer is not published on any public Destination (the channels and the
      Storefront). It still reaches the owner's personal Destinations.
2. **What the engine guarantees.** Apart from the facts in item 3, no text or photo of a source post
   is ever shown: not in an alert, a Phase 2 edit, a Coupon, a Perk, or the inputs of an Offer Card.
   Some of it still steers what goes out:
   - a pricing-error phrase in `payment_terms` turns a Promotion into a Possible Price Bug, which
     changes the alert and its route;
   - a known `suggested_niche` picks the Niche, and so the route and the tag, of an Offer that no
     Niche rule decided (ADR 0098); an unknown one is ignored;
   - comments can make an Offer a Great Deal or end a Coupon;
   - `PostText` is read for Coupon facts.
3. **What the Source plugin guarantees.** `title`, `coupon`, and `store` hold facts only. The Source
   applies the title policy before it builds a `RawOffer`. The title of a Perk is not a product
   name, so item 1 does not say how to read it, but ADR 0044 still forbids source wording in it.
4. **Per-Source default (ADR 0044, item 1).** `plugin = "telegram"` in `sources.toml` is eligible
   without the key; `third_party_republication = false` turns one channel off; every other plugin
   stays opt-in (ADR 0006).

Reading the text of a post is the work of the private repository (ADR 0001). No catalogue is wired
in: the only one available today covers 3% of the products of one store, and its use is an open
question.

**User rationale:** The owner chose this option on 2026-12-22; no reason was recorded. On the
same day the owner decided that an Offer with a doubtful title still reaches the owner's personal
Destinations and never the channels or the Storefront; no reason was recorded for that either.

## Decided, Not Built Yet

The owner decided both points on 2026-12-22; nothing of them is implemented here.

- **Personal-only mark:** the Offer itself carries an optional "personal only" mark. A marked Offer
  reaches the personal Destinations and never a public one. It comes in a later pull request.
- **Reading a doubtful title:** an AI reads the post and returns the name or "I do not know"; the code
  accepts a name only when every word and every number of it is in the post, and "I do not know" reaches
  only the owner. Decided, not built; the details go in a later ADR (0111).

## Considered Options

- **Publish the title as the Source sends it:** the most Offers go out, but a channel's own wording
  may go with them, which ADR 0044 forbids.
- **Catalogue names only:** no wording can leak, but almost every Offer would be held back with the
  catalogue available today.
- **Catalogue first, then product, brand, and model from the text, else nothing public (chosen):**
  keeps the Offers whose name can be read safely, and holds the others back from the public.

## Consequences

- Offers whose product cannot be read safely are lost to the public Destinations.
- Until the mark exists, the only way a Source can hold back a doubtful Offer is not to emit it,
  which keeps it from the personal Destinations too.
- With invented posts, `tests/unit/test_facts_only_guard.py` checks that source material is never
  shown, by the engine and by each Formatter method, and that a pricing-error phrase in
  `payment_terms` changes the kind without appearing. `tests/sabotage/test_facts_only_sabotage.py`
  checks that the guard notices a leak on each of those paths. Neither
  can prove item 3: a Source that puts source wording in `title`, `coupon`, or `store` is not detected.
- A `sources.toml` that relied on the old default for a Telegram channel has to say `false` to keep
  that channel off public Destinations.
