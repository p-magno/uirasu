# 0063. Single-Channel Stores Reach One Channel Only

- **Date:** 2026-12-14
- **Status:** Accepted
- **Amends:** ADR 0030 (for the stores listed as single-channel)
- **Decides:** #176

## Context

ADR 0030 sends a Great Deal to its niche channel and to the general channel, whose audiences overlap. The Shopee Affiliate Program terms (Help Center article 76443, updated on 2026-08-17, read on 2026-12-13) forbid "duplicate content for the same audience" (4.4(j)), which covers the same Offer in the general channel and in a niche channel. The rule applies once Shopee links carry the owner's affiliate tag.

## Decision

1. `routing.toml` lists the **Single-Channel Stores** in `single_channel_stores` (today `["shopee"]`).
2. For those stores, an Offer reaches one third-party channel only:
   - a Great Deal goes only to the great-deals-only Destinations (the general channel), or to its niche channel when no great-deals-only rule matches;
   - any other Offer goes only to its niche channel;
   - an Offer already published to a third-party channel is not added to another one when the community signal makes it a Great Deal later.
   - when several channels qualify, the first one in rule order is kept.
3. Personal Destinations are not an audience and are unchanged. Every other store keeps ADR 0030 as it is.

**User rationale:** It meets the Shopee rule without touching the other stores.

## Considered Options

- **One channel per Offer for every store:** a single rule for everything, but it changes ADR 0030 and the niche channels lose the best Offers of every store.
- **The copy in the second channel goes out without the affiliate tag:** both channels stay complete, but that copy earns nothing, and reading it as compliant is an interpretation the terms do not state.
- **Keep both channels and ask Shopee whether different channels count as the same audience:** nothing changes now, but the account risks being refused or cut while waiting.

## Consequences

- Followers of a niche channel only do not see the best Shopee Offers, which go to the general channel.
- The rule lives in the domain Router and in the Engine, with unit, integration and sabotage tests.
